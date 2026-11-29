"""Herramientas verificables para el Copiloto Ejecutivo."""

from __future__ import annotations

import time
from typing import Any

import duckdb

from app.core.config import settings
from app.services.analytics import (
    _month_telemetry,
    get_dashboard_payload,
    load_active_invoices,
)
from app.services.simulator import run_simulation

TOOL_DECLARATIONS: list[dict[str, Any]] = [
    {
        "type": "function",
        "name": "get_monthly_forensic",
        "description": "Obtiene la factura en soles, el alza externa de tarifa, el ahorro 100% recuperable y la cobertura por áreas de una sede y mes.",
        "parameters": {
            "type": "object",
            "properties": {
                "month": {"type": "string", "description": "Mes en formato YYYY-MM (ej. 2026-08, 2026-09, 2026-07)"},
                "tc": {"type": "number", "description": "Tipo de cambio referencial S/ por US$ (default 3.75)"},
                "site_id": {"type": "string", "description": "Identificador de la sede activa (ej. salaverry, sim_jockey)"},
            },
            "required": ["month"],
        },
    },
    {
        "type": "function",
        "name": "query_circuit_metrics",
        "description": "Consulta el consumo, costo en soles y gasto nocturno de una zona o equipo de tienda (ej. 'chiller', 'td-a2', 'tf-vm', 'td-fe', 'alumbrado').",
        "parameters": {
            "type": "object",
            "properties": {
                "circuit_query": {"type": "string", "description": "Área o equipo a consultar"},
                "month": {"type": "string", "description": "Mes YYYY-MM opcional"},
                "site_id": {"type": "string", "description": "Identificador de la sede activa"},
            },
            "required": ["circuit_query"],
        },
    },
    {
        "type": "function",
        "name": "get_peak_and_night_incidents",
        "description": "Consulta incidencias diferenciando patrones mensuales recurrentes (SISTEMICO) de eventos puntuales diarios (PUNTUAL).",
        "parameters": {
            "type": "object",
            "properties": {
                "category": {"type": "string", "description": "Filtrar por 'SISTEMICO', 'PUNTUAL' o 'ALL'"},
                "month": {"type": "string", "description": "Mes YYYY-MM activo"},
                "site_id": {"type": "string", "description": "Identificador de la sede activa"},
            },
        },
    },
    {
        "type": "function",
        "name": "simulate_executive_savings",
        "description": "Calcula ahorros mensuales, anuales por arquetipos y despliegue multi-sede (1-300 locales) al simular medidas de control.",
        "parameters": {
            "type": "object",
            "properties": {
                "peak_shaving_kw": {"type": "number", "description": "kW de recorte de picos en horario crítico (0-120)"},
                "night_reduction_pct": {"type": "number", "description": "% reducción de luces y cargas nocturnas (0-100)"},
                "reactive_fix_pct": {"type": "number", "description": "% corrección de multa por ventilación descalibrada (0-100)"},
                "num_sites": {"type": "integer", "description": "Cantidad de locales (1-300)"},
                "month": {"type": "string", "description": "Mes YYYY-MM base"},
                "tc": {"type": "number", "description": "Tipo de cambio S/ por US$"},
                "site_id": {"type": "string", "description": "Identificador de la sede base"},
            },
            "required": ["peak_shaving_kw", "night_reduction_pct", "reactive_fix_pct"],
        },
    },
]


def execute_tool(
    name: str,
    args: dict[str, Any],
    default_tc: float,
    default_month: str,
    default_site_id: str = "salaverry",
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Ejecuta una herramienta verificable contra registros auditados de la sede activa."""
    t0 = time.perf_counter()
    tc = float(args.get("tc") or default_tc)
    month = str(args.get("month") or default_month)
    site_id = str(args.get("site_id") or default_site_id)

    if name == "get_monthly_forensic":
        dash = get_dashboard_payload(tc=tc, month=month, site_id=site_id)
        res = {
            "site_id": dash["site_id"],
            "site_name": dash["site"]["branch"],
            "data_status": dash["data_status"],
            **dash["current_kpis"],
        }
        source = "Facturación y balance por áreas"
        agent = "Auditor Financiero"

    elif name == "query_circuit_metrics":
        q = str(args.get("circuit_query") or "").strip().lower()
        invoices = load_active_invoices()
        inv = next((i for i in invoices if i["ym"] == month), invoices[-1])
        tele_ym = _month_telemetry(inv["ym"])["ym"]
        pareto_p = str(settings.data_gold / "pareto_circuits.parquet").replace("'", "''")
        con = duckdb.connect(database=":memory:")
        rows = con.execute(
            f"""
            SELECT circuit_id, friendly_name, dwg_code, area_negocio, level,
                   total_kwh, night_avg_kw, night_kwh, peak_hp_kw, avg_pf
            FROM read_parquet('{pareto_p}')
            WHERE ym = ? AND level != 'overlap'
              AND (LOWER(friendly_name) LIKE ? OR LOWER(dwg_code) LIKE ? OR LOWER(circuit_id) LIKE ? OR LOWER(area_negocio) LIKE ?)
            ORDER BY total_kwh DESC
            LIMIT 6
            """,
            [tele_ym, f"%{q}%", f"%{q}%", f"%{q}%", f"%{q}%"],
        ).fetchall()
        res = {
            "site_id": site_id,
            "ym": tele_ym,
            "query": q,
            "matches": [
                {
                    "circuit_id": r[0],
                    "friendly_name": r[1],
                    "area_negocio": r[3],
                    "total_kwh": float(r[5]),
                    "night_avg_kw": float(r[6] or 0.0),
                    "night_kwh": float(r[7]),
                    "peak_hp_kw": float(r[8]),
                }
                for r in rows
            ],
        }
        source = "Mapeo por zonas de tienda"
        agent = "Mapeo de Áreas"

    elif name == "get_peak_and_night_incidents":
        cat = str(args.get("category") or "ALL").upper()
        dash = get_dashboard_payload(tc=tc, month=month, site_id=site_id)
        anoms = dash["anomalies"]
        if cat in ("SISTEMICO", "PUNTUAL"):
            anoms = [a for a in anoms if a["category"] == cat]
        res = {
            "site_id": dash["site_id"],
            "month": dash["selected_month"],
            "has_september": dash["has_september"],
            "incidents": [
                {
                    "id": a["anomaly_id"],
                    "category": a["category"],
                    "billing_scope": a["billing_scope"],
                    "event_date": a["event_date"],
                    "est_impact_pen": a["est_impact_pen"],
                    "title": a["title"],
                }
                for a in anoms[:6]
            ],
        }
        source = "Registro de hallazgos operativos"
        agent = "Detector de Anomalías"

    elif name == "simulate_executive_savings":
        sim = run_simulation(
            tc=tc,
            month=month,
            peak_shaving_kw=float(args.get("peak_shaving_kw", 45.0)),
            night_reduction_pct=float(args.get("night_reduction_pct", 80.0)),
            reactive_fix_pct=float(args.get("reactive_fix_pct", 100.0)),
            num_sites=int(args.get("num_sites", 10)),
            site_id=site_id,
        )
        res = {
            "site_id": sim["site_id"],
            "breakdown_1_site": sim["breakdown_1_site"],
            "multi_site": sim["multi_site"],
            "assumptions": sim["assumptions"],
        }
        source = "Modelo tarifario y arquetipos"
        agent = "Simulador Financiero"

    else:
        res = {"error": f"Herramienta no reconocida: {name}"}
        source = "none"
        agent = "Sistema"

    dur_ms = round((time.perf_counter() - t0) * 1000, 1)
    trace = {
        "agent": agent,
        "tool": name,
        "args": args,
        "duration_ms": dur_ms,
        "source": source,
    }
    return res, trace
