"""Normalización y almacenamiento del último corte de medidores de cada sede."""

from __future__ import annotations

import math
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from statistics import mean
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.services.history_ingest import catalogue_measurements
from app.services.plan_extractor import normalize_code
from app.services.storage import SiteNotFound, storage

LIMA = timezone(timedelta(hours=-5))
LIVE_STATUS = "AUDITADO · EN VIVO"
_RECENT_FOR = timedelta(seconds=30)
_UNIT_FACTOR = {"kW": 1.0, "MW": 1000.0, "W": 0.001}


class Reading(BaseModel):
    circuit_code: str = Field(min_length=1, max_length=160)
    active_kw_or_mw: float | None
    unit: Literal["kW", "MW", "W"]
    reactive_kvar: float | None = None


class IotBlock(BaseModel):
    site_id: UUID
    virtual_timestamp: datetime
    interval_minutes: Literal[15]
    readings: list[Reading] = Field(min_length=1, max_length=2000)


def _status(site_id: str, snapshot: dict | None) -> dict:
    if snapshot is None:
        return {"site_id": site_id, "is_live": False, "last_virtual_ts": None, "received_at": None,
                "blocks_received": 0, "records_processed": 0, "matched_circuits": 0, "demand_kw": None,
                "latest_readings": [], "active_alerts": []}
    age = datetime.now(timezone.utc) - datetime.fromisoformat(snapshot["received_at"])
    expires = timedelta(minutes=20) if snapshot.get("source") in {"gateway", "historical_gateway", "base_gateway"} else _RECENT_FOR
    is_live = timedelta(0) <= age <= expires
    return {"site_id": site_id, **snapshot, "is_live": is_live,
            "active_alerts": snapshot["active_alerts"] if is_live else []}


def iot_status(owner: str, site_id: str, *, verify_owner: bool = True) -> dict:
    from app.services.telemetry_publisher import uses_dataset

    try:
        record = storage.get_site(owner, site_id)
    except SiteNotFound:
        if verify_owner:
            raise
        return _status(site_id, None)
    if uses_dataset(record):
        return {**_status(site_id, record.get("telemetry_snapshot")), "dataset_linked": True}
    return _status(site_id, storage.iot_snapshot(owner, site_id))


def _alerts(site: dict, timestamp: datetime, demand: float, contracted_kw: float) -> list[dict]:
    history = site.get("history_summary", {}).get("months", {})
    profiles = history.get(timestamp.strftime("%Y-%m")) or (history[max(history)] if history else {})
    hours = [item["total_kw"] for item in profiles.get("hours", []) if item["hr"] >= 23 or item["hr"] < 7]
    if 18 <= timestamp.hour < 23:
        historical_peak = profiles.get("site", {}).get("peak_kw", 0)
        reference = max(30, historical_peak * 1.20) if historical_peak else 100
        limit = contracted_kw if contracted_kw > 0 else reference
        title, kind = "Demanda inusual en hora punta", "peak"
        message = "Revisa si varios equipos de alto consumo se encendieron al mismo tiempo."
    elif timestamp.hour >= 23 or timestamp.hour < 7:
        limit = max(10, mean(hours) * 1.50) if hours else 30
        title, kind = "Consumo inusual de madrugada", "night"
        message = "Revisa qué equipos permanecieron encendidos con la sede cerrada."
    else:
        return []
    return [{"kind": kind, "title": title, "message": message, "observed_kw": demand,
             "threshold_kw": round(limit, 2)}] if demand > limit else []


def ingest_iot_block(owner: str, block: IotBlock, *, source: str | None = None) -> dict:
    site_id = str(block.site_id)
    site = storage.get_site(owner, site_id)
    stamp = block.virtual_timestamp
    stamp = stamp.astimezone(LIMA) if stamp.tzinfo is not None else stamp.replace(tzinfo=LIMA)
    if not 2000 <= stamp.year < 2100 or stamp.minute % 15 or stamp.second or stamp.microsecond:
        raise ValueError("La hora del corte debe coincidir con el inicio de un intervalo de 15 minutos.")

    circuits = storage.circuits(owner, site_id)
    mapped, aliases = catalogue_measurements(circuits)
    parents = {code: parent for code, _, _, parent in mapped}
    catalogue = {aliases[record["normalized_code"]]: record for record in circuits}
    samples: dict[str, list[tuple[float, float | None]]] = defaultdict(list)
    for row in block.readings:
        circuit = aliases.get(normalize_code(row.circuit_code))
        if not circuit or row.active_kw_or_mw is None:
            continue
        active = row.active_kw_or_mw * _UNIT_FACTOR[row.unit]
        if not math.isfinite(active) or not 0 <= active <= 10_000_000:
            continue
        reactive = row.reactive_kvar
        if reactive is not None and (not math.isfinite(reactive) or abs(reactive) > 10_000_000):
            reactive = None
        samples[circuit].append((active, reactive))
    if not samples:
        raise ValueError("El corte no contiene lecturas válidas para los equipos de esta sede.")

    active_by_code = {code: mean(value[0] for value in rows) for code, rows in samples.items()}
    covered_parents = {parents[code] for code in samples if parents[code] in samples}
    demand = round(sum(value for code, value in active_by_code.items() if parents[code] not in samples), 4)
    floors: dict[int, dict] = {}
    for code in sorted(samples):
        entry = catalogue[code]
        floor_number = entry["floor_number"]
        floor = floors.setdefault(floor_number, {"floor_number": floor_number, "demand_kw": 0.0, "readings": []})
        kvar = [value[1] for value in samples[code] if value[1] is not None]
        counted_on_floor = code not in covered_parents
        if counted_on_floor:
            floor["demand_kw"] += active_by_code[code]
        floor["readings"].append({
            "circuit_code": entry["raw_code"], "normalized_code": entry["normalized_code"],
            "friendly_name": entry["friendly_name"], "active_kw": round(active_by_code[code], 4),
            "reactive_kvar": round(mean(kvar), 4) if kvar else None,
            "included_in_total": parents[code] not in samples,
        })
    for floor in floors.values():
        floor["demand_kw"] = round(floor["demand_kw"], 4)
    contracted = 0.0
    if 18 <= stamp.hour < 23:
        invoices = storage.invoices(owner, site_id)
        if invoices:
            selected = next((invoice for invoice in invoices if invoice["ym"] == stamp.strftime("%Y-%m")), invoices[-1])
            contracted = float(selected["payload"].get("potencia_contratada_kw") or 0)
    snapshot = {
        "last_virtual_ts": stamp.isoformat(), "matched_circuits": len(samples), "demand_kw": demand,
        "latest_readings": [floors[number] for number in sorted(floors)],
        "active_alerts": _alerts(site, stamp, demand, contracted),
    }
    if source:
        snapshot["source"] = source
    anchor = catalogue[next(iter(samples))]["normalized_code"]
    accepted, saved = storage.accept_iot_block(owner, site_id, anchor, stamp, sum(map(len, samples.values())), snapshot)
    return {"ok": True, "accepted": accepted, **_status(site_id, saved)}
