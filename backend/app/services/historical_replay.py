"""Reloj de reproducción con inicio persistente y cortes parciales derivados del Parquet."""

from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import RLock
import json

import duckdb

from app.services.history_ingest import _gold
from app.services.iot_stream import LIMA, _alerts, _status
from app.services.storage import storage

MONTH = "2026-09"
MONTH_START = datetime(2026, 9, 1)
START = datetime(2026, 9, 16)
END = datetime(2026, 10, 1)
QUARTER = timedelta(minutes=15)
BLOCKS = (END - START) // QUARTER
SECONDS_PER_BLOCK = 3
_lock = RLock()


def _prefix(owner: str, site: str) -> str:
    return f"sites/{owner}/{site}/silver"


def _config(owner: str, site: str) -> dict | None:
    return json.loads(storage.get_asset(f"{_prefix(owner, site)}/replay.json") or "null")


def configured(owner: str, site: str) -> bool:
    return _config(owner, site) is not None


def visible_invoices(invoices: list[dict], closed: bool) -> list[dict]:
    return [row for row in invoices if row["ym"] < MONTH or (closed and row["ym"] == MONTH)]


def start(owner: str, site: str) -> dict:
    with _lock:
        record = storage.get_site(owner, site)
        if _config(owner, site):
            raise ValueError("Este local ya tiene una reproducción programada.")
        source = record.get("silver_parquet_path")
        parquet = storage.get_asset(source) if source else None
        if not parquet:
            raise ValueError("Carga el histórico del local antes de iniciar la reproducción.")
        with TemporaryDirectory() as folder, duckdb.connect() as con:
            file = Path(folder) / "silver.parquet"
            file.write_bytes(parquet)
            before, after = con.execute("""
                SELECT count_if(ts15 < ?), count_if(ts15 >= ?)
                FROM read_parquet(?) WHERE ts15 >= ? AND ts15 < ?
            """, [START, START, str(file), MONTH_START, END]).fetchone()
            if not before or not after:
                raise ValueError("El histórico debe tener cortes de septiembre antes y después del día 15.")
        prefix = _prefix(owner, site)
        storage.put_asset(f"{prefix}/replay.parquet", parquet, "application/octet-stream", overwrite=True)
        config = {"started_at": datetime.now(timezone.utc).isoformat()}
        storage.put_asset(f"{prefix}/replay.json", json.dumps(config).encode(), "application/json")
        return config


@lru_cache(maxsize=6)
def _data(owner: str, site: str, started_at: str):
    with TemporaryDirectory() as folder:
        file = Path(folder) / "replay.parquet"
        file.write_bytes(storage.get_asset(f"{_prefix(owner, site)}/replay.parquet") or b"")
        con = duckdb.connect(config={"threads": "1"})
        con.execute("CREATE TABLE readings AS SELECT * FROM read_parquet(?) WHERE ts15 >= ? AND ts15 < ?",
                    [str(file), MONTH_START, END])
    return con, {row["normalized_code"]: row for row in storage.circuits(owner, site)}


@lru_cache(maxsize=16)
def _frame(owner: str, site: str, started_at: str, published: int) -> tuple[dict, list, float | None, int]:
    con, catalogue = _data(owner, site, started_at)
    cutoff = START + QUARTER * published
    virtual = cutoff - QUARTER
    con.execute("CREATE OR REPLACE TEMP TABLE silver AS SELECT * FROM readings WHERE ts15 < ?", [cutoff])
    summary = _gold(con, power_quality=False)
    rows = con.execute("""
        SELECT circuit_code, floor_number, avg_kw, avg_kvar, included_in_total, included_in_floor
        FROM readings WHERE ts15 = ? ORDER BY circuit_code
    """, [virtual]).fetchall() if published else []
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
    return summary, list(floors.values()), round(demand, 4) if rows else None, len(rows)


def view(owner: str, site: str, *, now: datetime | None = None) -> dict | None:
    config = _config(owner, site)
    if not config:
        return None
    started = datetime.fromisoformat(config["started_at"])
    elapsed = (now or datetime.now(timezone.utc)) - started
    published = max(0, min(BLOCKS, int(elapsed.total_seconds() // SECONDS_PER_BLOCK)))
    with _lock:
        summary, floors, demand, records = _frame(owner, site, config["started_at"], published)
    closed = published == BLOCKS
    cutoff = START + QUARTER * published
    snapshot = _status(site, None)
    snapshot.update({
        "source": "historical_replay", "replay_finished": closed, "replay_as_of": cutoff.replace(tzinfo=LIMA).isoformat(),
        "is_live": published > 0 and not closed,
        "last_virtual_ts": (cutoff - QUARTER).replace(tzinfo=LIMA).isoformat() if published else None,
        "received_at": (started + timedelta(seconds=published * SECONDS_PER_BLOCK)).isoformat() if published else None,
        "blocks_received": published, "records_processed": records, "matched_circuits": records,
        "demand_kw": demand, "latest_readings": floors,
        "active_alerts": _alerts({"history_summary": summary}, cutoff - QUARTER, demand, 0)
                        if demand is not None and not closed else [],
    })
    return {"summary": summary, "status": snapshot, "closed": closed}
