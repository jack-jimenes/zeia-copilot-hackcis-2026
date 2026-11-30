"""Servicio de ingesta automática en vivo de recibos PDF con trazabilidad por etapas."""

from __future__ import annotations

import json
import shutil
import sys
import threading
from pathlib import Path
from typing import Any

from app.core.config import settings
from app.services.analytics import get_dashboard_payload, load_active_invoices
from app.services.custom_sites import reset_custom_state

if str(settings.root_dir) not in sys.path:
    sys.path.insert(0, str(settings.root_dir))

from pipelines.parse_kallpa_pdf import parse_kallpa_pdf  # noqa: E402

_INVOICE_LOCK = threading.Lock()


def _save_active_invoices(invoices: list[dict[str, Any]]) -> None:
    invoices.sort(key=lambda x: x["ym"])
    out_path = settings.data_gold / "invoices_active.json"
    tmp_path = out_path.with_suffix(".tmp")
    tmp_path.write_text(json.dumps(invoices, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp_path.replace(out_path)


def ingest_invoice_pdf(file_bytes: bytes, filename: str, tc: float | None = None) -> dict[str, Any]:
    """Procesa un recibo PDF mensual y actualiza el panel ejecutivo."""
    tc_val = round(tc if tc and tc > 0 else settings.DEFAULT_EXCHANGE_RATE_PEN, 4)

    # 1. Lectura estructurada del recibo
    try:
        parsed = parse_kallpa_pdf(file_bytes, filename=filename)
    except Exception as exc:
        raise ValueError(
            "El documento no corresponde a un recibo válido o no contiene los datos de facturación requeridos."
        ) from exc

    # 2. Guardado atómico sin duplicar mes
    with _INVOICE_LOCK:
        active = load_active_invoices()
        if active and parsed["suministro"] != active[0]["suministro"]:
            raise ValueError("Este recibo pertenece a otro suministro. Usa Incorporar sede.")
        invoices = [inv for inv in active if inv["ym"] != parsed["ym"]]
        invoices.append(parsed)
        _save_active_invoices(invoices)

    dashboard = get_dashboard_payload(tc=tc_val, month=parsed["ym"])
    k = dashboard["current_kpis"]

    # 3. Síntesis ejecutiva sin jerga técnica
    agent_insight = (
        f"Recibo de {parsed['label']} procesado: factura total de S/ {k['total_bill_pen']:,.2f}. "
        f"El alza externa de tarifa explica S/ {k['efecto_mercado_pen']:,.2f} frente a abril pese a menor volumen consumido, "
        f"y se detectaron S/ {k['desperdicio_total_pen']:,.2f}/mes en desperdicio recuperable dentro de la tienda."
    )

    pipeline_steps = [
        {
            "stage": "Lectura de recibo",
            "status": "done",
            "detail": f"Archivo '{filename}' validado: {parsed['mes']} · Suministro {parsed['suministro']}.",
        },
        {
            "stage": "Cruce por zonas",
            "status": "done",
            "detail": f"Consumo desagregado: {k['covered_pct']}% medido por área + {k['unmetered_pct']}% resto de sede.",
        },
        {
            "stage": "Cálculo de ahorro",
            "status": "done",
            "detail": f"Impacto financiero y proyección a 30 días actualizados (multa por ventilación: S/ {parsed['reactiva_pen_con_igv']:,.2f}).",
        },
        {
            "stage": "Diagnóstico listo",
            "status": "done",
            "detail": agent_insight,
        },
    ]

    return {
        "ingested_invoice": parsed,
        "pipeline_steps": pipeline_steps,
        "agent_insight": agent_insight,
        "dashboard": dashboard,
    }


def load_september_sample(tc: float | None = None) -> dict[str, Any]:
    """Carga el recibo oficial de Setiembre para demostración ejecutiva en vivo."""
    sep_path = settings.data_raw / "recibos" / "SET 2026 - Kallpa (Salaverry) (1).pdf"
    if not sep_path.exists():
        raise FileNotFoundError("No se encontró el recibo de muestra de Setiembre 2026.")
    return ingest_invoice_pdf(sep_path.read_bytes(), filename=sep_path.name, tc=tc)


def reset_demo_invoices(tc: float | None = None) -> dict[str, Any]:
    """Restaura la vista inicial de 5 meses (Abril-Agosto 2026) y limpia sedes/aprobaciones de prueba."""
    seed_path = settings.data_bronze / "invoices_seed_5m.json"
    active_path = settings.data_gold / "invoices_active.json"
    with _INVOICE_LOCK:
        tmp_path = active_path.with_suffix(".tmp")
        shutil.copyfile(seed_path, tmp_path)
        Path(tmp_path).replace(active_path)
    reset_custom_state()
    return get_dashboard_payload(tc=tc, month="2026-08")
