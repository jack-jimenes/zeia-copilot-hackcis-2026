"""Alta de sedes y acceso al histórico de referencia local."""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from uuid import uuid4

from postgrest.exceptions import APIError

from app.core.config import settings
from app.services.floorplan_generator import generate_and_store_floor_plans
from app.services.pdf_ingest import invoice_record, parse_invoice, validate_document
from app.services.plan_extractor import extract_plan_structure
from app.services.storage import storage
from app.services.unifilar import CAD_TYPES, asset_key, evidence_key, import_unifilar

_STATE_LOCK = threading.Lock()
CUSTOM_SITES_PATH = settings.data_gold / "custom_sites.json"
APPROVED_ACTIONS_PATH = settings.data_gold / "approved_actions.json"
SITE_PLANS_DIR = settings.data_gold / "site_plans"

ARCHETYPE_BENCHMARKS = {
    "grande": {"label": "Formato Grande", "multiplier": 1.24},
    "mediano": {"label": "Formato Estándar", "multiplier": 1.00},
    "compacto": {"label": "Formato Compacto", "multiplier": 0.76},
}

def _read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def load_custom_sites() -> list[dict[str, Any]]:
    with _STATE_LOCK:
        rows = _read_json(CUSTOM_SITES_PATH, [])
        return rows if isinstance(rows, list) else []


def get_custom_site(site_id: str) -> dict[str, Any] | None:
    for site in load_custom_sites():
        if site.get("site_id") == site_id:
            return site
    return None


def get_custom_plan_path(site_id: str) -> Path | None:
    site = get_custom_site(site_id)
    if not site:
        return None
    rel_name = site.get("plan_filename_saved")
    if not rel_name:
        return None
    candidate = (SITE_PLANS_DIR / rel_name).resolve()
    if SITE_PLANS_DIR.resolve() not in candidate.parents:
        return None
    return candidate if candidate.exists() else None


def load_approved_actions() -> dict[str, dict[str, bool]]:
    with _STATE_LOCK:
        data = _read_json(APPROVED_ACTIONS_PATH, {})
        return data if isinstance(data, dict) else {}


def onboard_site_events(
    owner: str,
    site_name: str,
    archetype: str,
    bill_bytes: bytes,
    bill_filename: str,
    plan_bytes: bytes | None = None,
    plan_filename: str | None = None,
    tc: float = 3.75,
) -> Iterator[dict]:
    name = site_name.strip()
    if len(name) < 2:
        raise ValueError("Ingresa un nombre válido para la sede.")
    archetype = archetype if archetype in ARCHETYPE_BENCHMARKS else "mediano"
    yield {"type": "progress", "progress": 20, "message": "Leyendo recibo eléctrico..."}
    payload, bill_ext, bill_type = parse_invoice(bill_bytes, bill_filename)
    site_id = str(uuid4())
    plan_key = plan_type = topology_key = None
    extension = Path(plan_filename or "").suffix.lower()
    topology = None
    cad_archives = []
    if extension in CAD_TYPES:
        yield {"type": "progress", "progress": 45, "message": "Leyendo tableros y salidas del unifilar…"}
        topology, circuits = import_unifilar(plan_bytes or b"", extension, save_evidence=cad_archives.append)
        plan_type = CAD_TYPES[extension]
        plan_key = f"{owner}/{site_id}/plan{extension}"
        topology_key = asset_key(owner, site_id)
        floors = [{"floor_number": 1, "label": "Unifilar de la sede", "image_storage_path": None}]
    else:
        yield {"type": "progress", "progress": 45, "message": "Identificando pisos y zonas del plano..."}
        if plan_filename is not None:
            plan_ext, plan_type = validate_document(plan_filename, plan_bytes or b"")
            plan_key = f"{owner}/{site_id}/plan{plan_ext}"
        floors, circuits = extract_plan_structure(plan_bytes, plan_filename)

    site = {
        "owner_id": owner, "site_id": site_id, "name": name, "archetype": archetype,
        "plan_key": plan_key, "plan_type": plan_type, "deleting": False,
    }
    invoice = invoice_record(owner, site_id, payload, bill_ext)
    bill_key = invoice["asset_key"]
    keys = [bill_key, plan_key, topology_key]
    archive_key = evidence_key(owner, site_id) if cad_archives else None
    keys.append(archive_key)
    saved_floors = []
    cleanup = True
    try:
        if topology_key and topology is not None:
            yield {"type": "progress", "progress": 80, "message": "Guardando el mapa de infraestructura…"}
            saved_floors = floors
            storage.put_asset(topology_key, json.dumps(topology, ensure_ascii=False).encode("utf-8"), "application/json")
            if archive_key:
                storage.put_asset(archive_key, cad_archives[0], "application/gzip")
        else:
            plans = generate_and_store_floor_plans(owner, site_id, floors, circuits)
            for i in range(len(floors)):
                yield {"type": "progress", "progress": 65 + (27 * i // max(len(floors) - 1, 1)),
                       "message": f"Generando planos 2D por cada piso (Piso {i + 1} de {len(floors)})..."}
                floor = next(plans)
                keys.append(floor["image_storage_path"])
                saved_floors.append(floor)
            if len(floors) == 1:
                yield {"type": "progress", "progress": 92, "message": "Generando planos 2D por cada piso (Piso 1 de 1)..."}
        storage.put_asset(bill_key, bill_bytes, bill_type)
        if plan_key and plan_bytes and plan_type:
            storage.put_asset(plan_key, plan_bytes, plan_type)
        # Tras enviar el cambio a la base, un corte de red puede ocultar un alta exitosa.
        cleanup = False
        storage.create_site(site, invoice, saved_floors, circuits)
    except (APIError, OSError):
        cleanup = True
        raise
    finally:
        if cleanup:
            for key in keys:
                if key:
                    storage.discard_replaced_asset(key)

    total = round(payload["total_pen"] + payload["total_usd"] * tc, 2)
    result = {
        "ok": True,
        "site": {
            "site_id": site_id, "name": name, "archetype": archetype,
            "archetype_label": ARCHETYPE_BENCHMARKS[archetype]["label"],
            "source_badge": "RECIBO + PLANO" if plan_key else "RECIBO",
            "has_plan": bool(plan_key), "month_label": payload["label"], "total_pen": total,
        },
        "message": f"Sede {name} incorporada con un recibo de S/ {total:,.2f}.",
    }
    yield {"type": "done", "progress": 100, "message": "Sede lista", "result": result}


def onboard_new_site(*args, **kwargs) -> dict:
    for event in onboard_site_events(*args, **kwargs):
        if event["type"] == "done":
            return event["result"]
    raise RuntimeError("El alta de la sede no terminó.")
