"""Publica cortes de históricos autorizados en la cuadrícula real de 15 minutos."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from datetime import datetime, timedelta, timezone
from uuid import UUID

from starlette.concurrency import run_in_threadpool

from app.core.config import settings
from app.services import gateways, historical_replay
from app.services.iot_stream import LIMA, _alerts
from app.services.storage import OlderIotBlock, SiteNotFound, storage

SECONDS_PER_BLOCK = 900
INTERVAL = timedelta(seconds=SECONDS_PER_BLOCK)
logger = logging.getLogger(__name__)


def configured_sites() -> frozenset[str]:
    ids = set()
    for value in settings.IOT_HISTORICAL_SITE_IDS.split(","):
        if value.strip():
            ids.add(str(UUID(value.strip())))
    return frozenset(ids)


def boundary(now: datetime) -> datetime:
    stamp = int(now.timestamp())
    return datetime.fromtimestamp(stamp - stamp % SECONDS_PER_BLOCK, tz=timezone.utc)


def source_cut(stamp: datetime) -> datetime:
    local = stamp.astimezone(LIMA).replace(tzinfo=None)
    offset = (local - historical_replay.START) // INTERVAL
    return historical_replay.START + (offset % historical_replay.BLOCKS) * INTERVAL


def _publish(site: dict, stamp: datetime) -> None:
    owner, site_id = site["owner_id"], site["site_id"]
    source = site.get("silver_parquet_path")
    if not source or gateways.get_gateway(owner, site_id).get("mode") == "gateway":
        return
    last = storage.iot_snapshot(owner, site_id)
    if last and datetime.fromisoformat(last["last_virtual_ts"]) >= stamp:
        return
    digest = hashlib.sha256(json.dumps(site.get("history_summary", {}), sort_keys=True).encode()).hexdigest()
    floors, demand, count = historical_replay.history_cut(owner, site_id, source, digest, source_cut(stamp))
    allowed = {row["normalized_code"] for row in storage.circuits(owner, site_id)}
    anchor = next((reading["normalized_code"] for floor in floors for reading in floor["readings"]
                   if reading["normalized_code"] in allowed), None)
    if anchor is None or demand is None:
        return
    local = stamp.astimezone(LIMA)
    snapshot = {
        "source": "historical_gateway", "last_virtual_ts": local.isoformat(),
        "matched_circuits": count, "demand_kw": demand, "latest_readings": floors,
        "active_alerts": _alerts(site, local, demand, 0),
    }
    try:
        storage.accept_iot_block(owner, site_id, anchor, local, count, snapshot)
    except OlderIotBlock:
        pass


def publish_tick(site_ids: frozenset[str], now: datetime) -> None:
    stamp = boundary(now) - INTERVAL
    for site in storage.telemetry_sites(site_ids):
        try:
            _publish(site, stamp)
        except SiteNotFound:
            continue
        except Exception:
            logger.exception("Falló la publicación automática de un corte IoT.")


async def run(site_ids: frozenset[str]) -> None:
    while True:
        try:
            await run_in_threadpool(publish_tick, site_ids, datetime.now(timezone.utc))
        except Exception:
            logger.exception("No se pudo consultar la lista de sedes para la telemetría.")
        now = datetime.now(timezone.utc)
        await asyncio.sleep((boundary(now) + INTERVAL - now).total_seconds())
