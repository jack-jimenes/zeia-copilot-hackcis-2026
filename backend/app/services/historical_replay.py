"""Reloj de reproducción con inicio persistente y cortes parciales derivados del Parquet."""

from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import RLock
from uuid import uuid4
import hashlib
import json

import duckdb

from app.services.history_ingest import _gold
from app.services.iot_stream import LIMA, _status
from app.services.storage import storage

MONTH = "2026-09"
MONTH_START = datetime(2026, 9, 1)
START = MONTH_START
LEGACY_START = datetime(2026, 9, 16)
END = datetime(2026, 10, 1)
QUARTER = timedelta(minutes=15)
BLOCKS = (END - START) // QUARTER
SECONDS_PER_BLOCK = int(QUARTER.total_seconds())
_lock = RLock()


def _prefix(owner: str, site: str) -> str:
    return f"sites/{owner}/{site}/silver"


def _config(owner: str, site: str) -> dict | None:
    config = json.loads(storage.get_asset(f"{_prefix(owner, site)}/replay.json", fresh=True) or "null")
    if config and "speed" not in config:
        config["position"] = config.get("position", 0) + (LEGACY_START - START) // QUARTER
        config["speed"] = 1
    return config


def configured(owner: str, site: str) -> bool:
    return _config(owner, site) is not None


def visible_invoices(invoices: list[dict], closed: bool) -> list[dict]:
    return [row for row in invoices if row["ym"] < MONTH or (closed and row["ym"] == MONTH)]


def _clock() -> datetime:
    return datetime.now(timezone.utc)


def _persist(owner: str, site: str, config: dict, *, overwrite: bool) -> None:
    storage.put_asset(f"{_prefix(owner, site)}/replay.json", json.dumps(config).encode(), "application/json", overwrite=overwrite)


def _prepare(owner: str, site: str, *, paused: bool, previous: dict | None = None) -> dict:
    record = storage.get_site(owner, site)
    source = record.get("silver_parquet_path")
    parquet = storage.get_asset(source, fresh=True) if source else None
    if not parquet:
        raise ValueError("Carga el histórico del local antes de iniciar la reproducción.")
    digest = hashlib.sha256(parquet).hexdigest()
    if previous and previous.get("digest") == digest:
        key = previous["parquet_key"]
    else:
        with TemporaryDirectory() as folder, duckdb.connect() as con:
            file = Path(folder) / "silver.parquet"
            file.write_bytes(parquet)
            first_day, last_day = con.execute("""
                SELECT CAST(min(ts15) AS DATE), CAST(max(ts15) AS DATE)
                FROM read_parquet(?) WHERE ts15 >= ? AND ts15 < ?
            """, [str(file), START, END]).fetchone()
            if first_day != START.date() or last_day != (END - QUARTER).date():
                raise ValueError("El histórico debe incluir lecturas del 1 y del 30 de septiembre.")
        key = f"{_prefix(owner, site)}/replay-{uuid4().hex}.parquet"
        storage.put_asset(key, parquet, "application/octet-stream")
    now = _clock().isoformat()
    return {"started_at": now, "anchor_at": None if paused else now, "position": 0,
            "updated_at": now, "digest": digest, "parquet_key": key, "speed": 1}


def start(owner: str, site: str, *, paused: bool = False) -> dict:
    with _lock:
        storage.get_site(owner, site)
        if _config(owner, site):
            raise ValueError("Este local ya tiene una reproducción programada.")
        config = _prepare(owner, site, paused=paused)
        _persist(owner, site, config, overwrite=False)
        return {"started_at": config["started_at"]}


def _progress(config: dict, now: datetime) -> tuple[int, bool, str | None]:
    anchor = config.get("anchor_at", config["started_at"])
    position = config.get("position", 0)
    if anchor is None:
        return position, True, config.get("updated_at") if position else None
    uptime = now - datetime.fromisoformat(anchor)
    interval = SECONDS_PER_BLOCK / config["speed"]
    advanced = min(BLOCKS - position, max(0, int(uptime.total_seconds() // interval)))
    received = (datetime.fromisoformat(anchor) + timedelta(seconds=advanced * interval)).isoformat() if advanced else config.get("updated_at")
    return position + advanced, False, received if position + advanced else None


def control(owner: str, site: str, action: str, speed: int | None = None) -> None:
    with _lock:
        storage.get_site(owner, site)
        config = _config(owner, site)
        if not config:
            raise ValueError("Inicia la reproducción del local primero.")
        now = _clock()
        position, paused, _ = _progress(config, now)
        if action == "reset":
            next_config = _prepare(owner, site, paused=True, previous=config)
            _persist(owner, site, next_config, overwrite=True)
            return
        if position >= BLOCKS:
            raise ValueError("Septiembre ya cerró. Usa Reiniciar septiembre para empezar de nuevo.")
        if action == "speed":
            if speed not in (1, 300, 3600):
                raise ValueError("Selecciona una velocidad de reproducción.")
            config.update(speed=speed, position=position, updated_at=now.isoformat(),
                          anchor_at=None if paused else now.isoformat())
            _persist(owner, site, config, overwrite=True)
            return
        if (action == "pause" and paused) or (action == "resume" and not paused):
            return
        config.update(position=position + int(action == "step"), updated_at=now.isoformat(),
                      anchor_at=now.isoformat() if action == "resume" else None)
        _persist(owner, site, config, overwrite=True)


def state(owner: str, site: str) -> dict | None:
    config = _config(owner, site)
    if not config:
        return None
    return {**_status_for(site, *_progress(config, _clock())), "replay_speed": config["speed"]}


def _status_for(site: str, published: int, paused: bool, received: str | None) -> dict:
    closed = published == BLOCKS
    cutoff = START + QUARTER * published
    return {
        **_status(site, None), "source": "historical_replay", "replay_finished": closed, "replay_paused": paused and not closed,
        "replay_as_of": cutoff.replace(tzinfo=LIMA).isoformat(), "is_live": published > 0 and not paused and not closed,
        "last_virtual_ts": (cutoff - QUARTER).replace(tzinfo=LIMA).isoformat() if published else None,
        "received_at": received, "blocks_received": published,
    }


@lru_cache(maxsize=6)
def _data(owner: str, site: str, parquet_key: str, revision: str = ""):
    with TemporaryDirectory() as folder:
        file = Path(folder) / "replay.parquet"
        content = storage.get_asset(parquet_key)
        if not content:
            raise FileNotFoundError(parquet_key)
        file.write_bytes(content)
        con = duckdb.connect(config={"threads": "1"})
        con.execute("CREATE TABLE readings AS SELECT * FROM read_parquet(?) WHERE ts15 >= ? AND ts15 < ?",
                    [str(file), MONTH_START, END])
    catalogue = {row["normalized_code"]: row for row in storage.circuits(owner, site)} if owner else {}
    return con, catalogue


@lru_cache(maxsize=16)
def _frame(owner: str, site: str, parquet_key: str, published: int, revision: str = "") -> tuple[dict, list, float | None, int]:
    con, catalogue = _data(owner, site, parquet_key, revision)
    cutoff = START + QUARTER * published
    virtual = cutoff - QUARTER
    con.execute("CREATE OR REPLACE TEMP TABLE silver AS SELECT * FROM readings WHERE ts15 < ?", [cutoff])
    summary = _gold(con, power_quality=False)
    floors, demand, count = _block(con, catalogue, virtual) if published else ([], None, 0)
    return summary, floors, demand, count


def published_history(owner: str, site: str, parquet_key: str, revision: str, published: int) -> dict:
    with _lock:
        try:
            summary, _, _, _ = _frame(owner, site, parquet_key, published, revision)
        except FileNotFoundError:
            return {"summary": {"months": {}, "floors": {}}, "closed": False}
    return {"summary": summary, "closed": published == BLOCKS,
            "source": {"key": parquet_key, "revision": revision, "cutoff": START + QUARTER * published}}


def history_cut(owner: str, site: str, parquet_key: str, revision: str, timestamp: datetime):
    with _lock:
        con, catalogue = _data(owner, site, parquet_key, revision)
        return _block(con, catalogue, timestamp)


def dataset_cut(owner: str, site: str, parquet_key: str, revision: str, timestamp: datetime):
    with _lock:
        con, catalogue = _data(owner, site, parquet_key, revision)
        floors, demand, count = _block(con, catalogue, timestamp)
        codes = con.execute("SELECT DISTINCT circuit_code FROM readings ORDER BY circuit_code").fetchall()
        return floors, demand, count, {code: number for number, (code,) in enumerate(codes, start=1)}


def _block(con, catalogue, virtual: datetime) -> tuple[list, float | None, int]:
    rows = con.execute("""
        SELECT circuit_code, floor_number, avg_kw, avg_kvar, included_in_total, included_in_floor
        FROM readings WHERE ts15 = ? ORDER BY circuit_code
    """, [virtual]).fetchall()
    floors, demand = {}, 0.0
    for code, floor, kw, kvar, total, floor_total in rows:
        board = catalogue.get(code, {})
        group = floors.setdefault(floor, {"floor_number": floor, "demand_kw": 0.0, "readings": []})
        if floor_total:
            group["demand_kw"] += kw
        if total:
            demand += kw
        group["readings"].append({
            "circuit_code": board.get("raw_code", code), "normalized_code": code,
            "friendly_name": board.get("friendly_name", code), "active_kw": round(kw, 4),
            "reactive_kvar": round(kvar, 4), "included_in_total": total,
        })
    return list(floors.values()), round(demand, 4) if rows else None, len(rows)


def view(owner: str, site: str, *, now: datetime | None = None) -> dict | None:
    with _lock:
        config = _config(owner, site)
        if not config:
            return None
        published, paused, received = _progress(config, now or _clock())
        parquet_key = config.get("parquet_key", f"{_prefix(owner, site)}/replay.parquet")
        summary, floors, demand, records = _frame(owner, site, parquet_key, published)
    cutoff = START + QUARTER * published
    snapshot = _status_for(site, published, paused, received)
    snapshot.update({
        "records_processed": records, "matched_circuits": records,
        "demand_kw": demand, "latest_readings": floors,
        # Las alertas en vivo salen del detector de anomalías del panel (ver analytics._owned_dashboard).
        "active_alerts": [],
    })
    return {"summary": summary, "status": snapshot, "closed": snapshot["replay_finished"],
            "source": {"key": parquet_key, "revision": config.get("digest", ""), "cutoff": cutoff}}
