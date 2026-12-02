"""Siembra una cuenta Demo local en `.zeia-storage/` para probar "Probar Demo en 1 clic" en localhost:3000.

Usa los insumos locales en `output/` (ignorados por Git):
  - `output/demo_invoices.json` (si existe; si no, parsea `samples/recibo_ejemplo.pdf`)
  - `output/curated_salaverry_cad.json` (si existe)
  - `output/demo_slices/corte_a_historico.csv` (si existe; si no, `samples/historico_ejemplo.csv`)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import secrets
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.services.history_ingest import ingest_history_csv  # noqa: E402
from app.services import auth, historical_replay  # noqa: E402
from app.services.pdf_ingest import parse_invoice, save_invoice  # noqa: E402
from app.services.storage import storage  # noqa: E402
from app.services.unifilar import CAD_ANALYSIS_VERSION, asset_key  # noqa: E402

DEMO_OWNER_ID = "00000000-0000-4000-8000-00000000d301"
DEMO_SITE_ID = "00000000-0000-4000-8000-000000005a1a"
DEMO_EMAIL = "demo@zeia.fisiops.pe"
ADMIN_ID = "00000000-0000-4000-8000-00000000ad01"
ADMIN_EMAIL = "admin-local@zeia.fisiops.pe"


def _random_hash() -> str:
    salt = secrets.token_bytes(16)
    pwd = secrets.token_bytes(24)
    return f"{salt.hex()}:{hashlib.pbkdf2_hmac('sha256', pwd, salt, 600_000).hex()}"


def seed_local(history: Path | None = None, invoice_pdfs: list[Path] | None = None) -> dict:
    if storage.client is not None:
        raise RuntimeError("seed_local_demo.py solo corre contra almacenamiento local (.zeia-storage/).")

    state = storage._read()
    state["users"] = [u for u in state["users"] if u.get("email") != DEMO_EMAIL and u.get("id") != DEMO_OWNER_ID]
    state["users"].append({
        "id": DEMO_OWNER_ID,
        "name": "ZEIA Copilot Gerencia Demo",
        "company": "ZEIA Copilot",
        "email": DEMO_EMAIL,
        "password_hash": _random_hash(),
        "is_demo": True,
    })
    admin_password = os.environ.get("ZEIA_LOCAL_ADMIN_PASSWORD")
    if admin_password:
        salt = secrets.token_bytes(16)
        state["users"] = [row for row in state["users"] if row.get("id") != ADMIN_ID]
        state["users"].append({"id": ADMIN_ID, "name": "Administración local", "company": "ZEIA Copilot",
                               "email": ADMIN_EMAIL, "password_hash": f"{salt.hex()}:{auth._hash(admin_password, salt).hex()}",
                               "is_demo": False})

    for table in ("sites", "invoices", "site_floors", "circuit_catalog", "approved_actions", "iot_live_state"):
        state[table] = [row for row in state[table] if not (row.get("owner_id") == DEMO_OWNER_ID and row.get("site_id") == DEMO_SITE_ID)]

    state["sites"].append({
        "owner_id": DEMO_OWNER_ID,
        "site_id": DEMO_SITE_ID,
        "name": "Sede Salaverry Demo",
        "archetype": "mediano",
        "plan_key": None,
        "plan_type": "application/dxf",
        "deleting": False,
        "silver_parquet_path": None,
        "data_status": "PROYECCIÓN · POR VALIDAR",
        "history_summary": {},
        "cad_review_assignments": {},
    })

    # Invoices
    inv_file = ROOT_DIR / "output" / "demo_invoices.json"
    if inv_file.is_file():
        invoices = json.loads(inv_file.read_text(encoding="utf-8"))
        for row in invoices:
            if not "2026-04" <= row["ym"] <= "2026-08":
                continue
            state["invoices"].append({
                "owner_id": DEMO_OWNER_ID,
                "site_id": DEMO_SITE_ID,
                "ym": row["ym"],
                "payload": row["payload"],
                "asset_key": f"{DEMO_OWNER_ID}/{DEMO_SITE_ID}/bill-{row['ym']}.pdf",
            })
    elif not history and not invoice_pdfs:
        sample_pdf = ROOT_DIR / "samples" / "recibo_ejemplo.pdf"
        payload, _, _ = parse_invoice(sample_pdf.read_bytes(), sample_pdf.name)
        state["invoices"].append({
            "owner_id": DEMO_OWNER_ID,
            "site_id": DEMO_SITE_ID,
            "ym": payload["ym"],
            "payload": payload,
            "asset_key": f"{DEMO_OWNER_ID}/{DEMO_SITE_ID}/bill-{payload['ym']}.pdf",
        })

    # Base floors + circuits
    floors = [
        ("1", 1, "Piso 1"),
        ("2", 2, "Piso 2"),
        ("3", 3, "Piso 3"),
        ("4", 4, "Azotea · Climatización"),
    ]
    for fid, fnum, label in floors:
        state["site_floors"].append({
            "owner_id": DEMO_OWNER_ID,
            "site_id": DEMO_SITE_ID,
            "floor_id": fid,
            "floor_number": fnum,
            "label": label,
            "asset_key": None,
            "image_storage_path": None,
            "metrics": {},
        })

    circuits = [
        ("tgtr1", 1, "TG-TR1", "Tablero General Alumbrado", "iluminacion", "iluminacion"),
        ("tgtr2", 4, "TG-TR2", "Tablero General Climatización y Fuerza", "climatizacion", "climatizacion"),
        ("tgetr1", 1, "TGE-TR1", "Tablero General Estabilizado", "servicios", "servicios"),
        ("tda1", 1, "TD-A1", "Alumbrado Piso 1", "iluminacion", "iluminacion"),
        ("tda2", 2, "TD-A2", "Alumbrado Piso 2", "iluminacion", "iluminacion"),
        ("tda3", 3, "TD-A3", "Alumbrado Piso 3", "iluminacion", "iluminacion"),
        ("chiller1", 4, "Chiller 1", "Chiller 1", "climatizacion", "climatizacion"),
        ("chiller2", 4, "Chiller 2", "Chiller 2", "climatizacion", "climatizacion"),
        ("tfvm", 4, "TF-VM", "Ventilación Mecánica", "ventilacion", "ventilacion"),
        ("tdfe", 1, "TD-FE", "Escaleras y Elevación", "servicios", "servicios"),
    ]
    for norm, fnum, raw, label, area, eq_type in circuits:
        state["circuit_catalog"].append({
            "owner_id": DEMO_OWNER_ID,
            "site_id": DEMO_SITE_ID,
            "circuit_id": norm,
            "floor_id": str(fnum),
            "floor_number": fnum,
            "raw_code": raw,
            "normalized_code": norm,
            "friendly_name": label,
            "label": label,
            "area": area,
            "area_id": area,
            "equipment_type": eq_type,
        })

    storage._write(state)

    for pdf in invoice_pdfs or []:
        content = pdf.read_bytes()
        payload, ext, mime = parse_invoice(content, pdf.name, kallpa_only=True)
        if not "2026-04" <= payload["ym"] <= "2026-08":
            raise ValueError(f"{pdf.name} está fuera de los meses facturados para esta demo.")
        save_invoice(DEMO_OWNER_ID, DEMO_SITE_ID, payload, ext, mime, content)

    # Curated CAD JSON
    cad_file = ROOT_DIR / "output" / "curated_salaverry_cad.json"
    cad_loaded = False
    if cad_file.is_file():
        curated = json.loads(cad_file.read_text(encoding="utf-8"))
        topology = {
            "format": "dxf",
            "analysis_version": CAD_ANALYSIS_VERSION,
            "curated": True,
            "boards": curated.get("boards", []),
            "outlets": curated.get("outlets", []),
            "executive": {k: v for k, v in curated.items() if k not in {"boards", "outlets"}},
        }
        storage.put_asset(
            asset_key(DEMO_OWNER_ID, DEMO_SITE_ID),
            json.dumps(topology, ensure_ascii=False).encode("utf-8"),
            "application/json",
            overwrite=True,
        )
        cad_loaded = True

    # Historical CSV
    hist_file = history or ROOT_DIR / "output" / "demo_slices" / "corte_a_historico.csv"
    if not hist_file.is_file():
        if history:
            raise FileNotFoundError(history)
        hist_file = ROOT_DIR / "samples" / "historico_ejemplo.csv"
    with hist_file.open("rb") as source:
        history_summary = ingest_history_csv(DEMO_OWNER_ID, DEMO_SITE_ID, source)
    if history and historical_replay.MONTH in history_summary["months"]:
        if historical_replay.configured(DEMO_OWNER_ID, DEMO_SITE_ID):
            historical_replay.control(DEMO_OWNER_ID, DEMO_SITE_ID, "reset")
        else:
            historical_replay.start(DEMO_OWNER_ID, DEMO_SITE_ID, paused=True)

    return {
        "storage_dir": str(storage.root),
        "demo_email": DEMO_EMAIL,
        "demo_site_id": DEMO_SITE_ID,
        "invoices": len([i for i in storage._read()["invoices"] if i["site_id"] == DEMO_SITE_ID]),
        "cad_loaded": cad_loaded,
        "history_months": sorted(history_summary["months"]),
        "events": len(history_summary.get("events", [])),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Prepara una sede demo en almacenamiento local.")
    parser.add_argument("--history", type=Path, help="CSV histórico local de abril a septiembre")
    parser.add_argument("--invoice-pdf", type=Path, action="append", default=[])
    args = parser.parse_args()
    print(json.dumps(seed_local(args.history, args.invoice_pdf), ensure_ascii=False, indent=2))
