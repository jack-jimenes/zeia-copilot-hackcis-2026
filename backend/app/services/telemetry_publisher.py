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
BASE_PARQUET_KEY = "datasets/telemetry-base.parquet"
_SIZE_FACTORS = {"compacto": .60, "mediano": .80, "grande": 1.20}
SOURCE_START = historical_replay.LEGACY_START
SOURCE_BLOCKS = (historical_replay.END - SOURCE_START) // INTERVAL
BASELINE_BLOCKS = (SOURCE_START - historical_replay.START) // INTERVAL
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
    offset = (local - SOURCE_START) // INTERVAL
    return SOURCE_START + (offset % SOURCE_BLOCKS) * INTERVAL


def _is_salaverry(site: dict) -> bool:
    base_id = settings.IOT_BASE_SITE_ID.strip()
    return site["site_id"] == base_id if base_id else "salaverry" in site["name"].casefold()


def uses_dataset(site: dict) -> bool:
    return bool(site.get("telemetry_linked") or (
        _is_salaverry(site) and not historical_replay.configured(site["owner_id"], site["site_id"])
    ))


def _base_asset(base: dict | None) -> tuple[str, str, str, str]:
    if base and (key := base.get("silver_parquet_path")):
        digest = hashlib.sha256(json.dumps(base.get("history_summary", {}), sort_keys=True).encode()).hexdigest()
        return base["owner_id"], base["site_id"], key, digest
    return "", "", BASE_PARQUET_KEY, ""


def site_history(site: dict) -> dict | None:
    if not (_is_salaverry(site) and site.get("silver_parquet_path")):
        return None
    progress = max(BASELINE_BLOCKS, (site.get("telemetry_snapshot") or {}).get("dataset_published", 0))
    return historical_replay.published_history(*_base_asset(site), progress)


def _rate(owner: str, site_id: str, *, before: str | None = None) -> float | None:
    """Costo promedio por kWh del último recibo; sin recibo no hay tarifa que aplicar."""
    invoice = next((row["payload"] for row in reversed(storage.invoices(owner, site_id))
                    if before is None or row["ym"] < before), {})
    energy = invoice.get("medidor_kwh", 0) or 0
    total = (invoice.get("total_pen", 0) or 0) + (invoice.get("total_usd", 0) or 0) * settings.DEFAULT_EXCHANGE_RATE_PEN
    if energy > 0 and total > 0:
        return total / energy
    return None


def _scaled_points(floors: list, factor: float, demand: float, numbers: dict[str, int]) -> list[dict]:
    readings = []
    for floor in floors:
        for reading in floor["readings"]:
            number = numbers[reading["normalized_code"]]
            readings.append({
                "circuit_code": f"Punto {number:02d}", "normalized_code": f"basepunto{number:02d}",
                "friendly_name": f"Punto del flujo {number:02d}", "active_kw": round(reading["active_kw"] * factor, 4),
                "reactive_kvar": None, "included_in_total": reading["included_in_total"],
            })
    readings.sort(key=lambda point: point["normalized_code"])
    return [{"floor_number": 0, "demand_kw": demand, "readings": readings}]


def publish_datasets(now: datetime, *, selected: dict | None = None) -> None:
    stamp = boundary(now) - INTERVAL
    candidates = storage.dataset_sites()
    if settings.IOT_BASE_SITE_ID.strip():
        known = storage.telemetry_sites(frozenset({settings.IOT_BASE_SITE_ID.strip()}))
        candidates = [*candidates, *(row for row in known if row["site_id"] not in {s["site_id"] for s in candidates})]
    destinations = [row for row in ([selected] if selected else candidates) if uses_dataset(row)]
    waiting = [row for row in destinations if not row.get("telemetry_observed_at")
               or datetime.fromisoformat(row["telemetry_observed_at"]) < stamp]
    if not waiting:
        return
    bases = [row for row in candidates if _is_salaverry(row)]
    base = bases[0] if len(bases) == 1 else None
    source = _base_asset(base)
    progress = {}
    if base and base.get("silver_parquet_path"):
        previous = base.get("telemetry_snapshot") or {}
        if previous.get("dataset_start_offset") == BASELINE_BLOCKS:
            anchor = datetime.fromisoformat(previous["dataset_anchor_at"])
        else:
            # Continue older streams from the last published cut after the baseline.
            advanced = max(0, previous.get("dataset_published", 0) - BASELINE_BLOCKS)
            anchor = stamp - advanced * INTERVAL
        elapsed = max(0, (stamp - anchor) // INTERVAL)
        cut = SOURCE_START + (elapsed % SOURCE_BLOCKS) * INTERVAL
        progress = {
            "dataset_anchor_at": anchor.isoformat(),
            "dataset_start_offset": BASELINE_BLOCKS,
            "dataset_published": min(BASELINE_BLOCKS + elapsed + 1, historical_replay.BLOCKS),
        }
    else:
        cut = source_cut(stamp)
    try:
        floors, demand, count, numbers = historical_replay.dataset_cut(*source, cut)
    except FileNotFoundError:
        logger.warning("No se encontró el histórico privado del flujo automático de telemetría.")
        return
    if demand is None:
        logger.warning("El histórico del flujo automático no tiene lecturas para el corte %s.", cut)
        return
    local = stamp.astimezone(LIMA)
    for site in waiting:
        try:
            owner, site_id = site["owner_id"], site["site_id"]
            is_base = base is not None and site_id == base["site_id"]
            factor = 1 if is_base else _SIZE_FACTORS.get(site["archetype"], .80)
            power = round(demand * factor, 4)
            previous = site.get("telemetry_snapshot") or {}
            before = historical_replay.MONTH if is_base and progress and progress["dataset_published"] < historical_replay.BLOCKS else None
            snapshot = {
                "source": "historical_gateway" if is_base else "base_gateway",
                "last_virtual_ts": local.isoformat(), "matched_circuits": count, "demand_kw": power,
                "blocks_received": previous.get("blocks_received", 0) + 1,
                "records_processed": previous.get("records_processed", 0) + count,
                "latest_readings": floors if is_base else _scaled_points(floors, factor, power, numbers),
                "estimated_hourly_pen": (round(power * rate, 2) if (rate := _rate(owner, site_id, before=before)) else None),
                "active_alerts": [],
            }
            if is_base:
                snapshot.update(progress)
            storage.publish_dataset(owner, site_id, local, snapshot)
        except SiteNotFound:
            continue
        except Exception:
            logger.exception("No se pudo publicar el corte del flujo base para una sede.")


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
        if uses_dataset(site):
            continue
        try:
            _publish(site, stamp)
        except SiteNotFound:
            continue
        except Exception:
            logger.exception("Falló la publicación automática de un corte IoT.")


async def run(site_ids: frozenset[str]) -> None:
    while True:
        try:
            now = datetime.now(timezone.utc)
            if site_ids:
                await run_in_threadpool(publish_tick, site_ids, now)
            await run_in_threadpool(publish_datasets, now)
        except Exception:
            logger.exception("No se pudo consultar la lista de sedes para la telemetría.")
        now = datetime.now(timezone.utc)
        await asyncio.sleep((boundary(now) + INTERVAL - now).total_seconds())
