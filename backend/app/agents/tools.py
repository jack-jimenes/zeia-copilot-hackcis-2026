"""Herramientas del copiloto. Reciben exclusivamente el dashboard autorizado por FastAPI."""

from __future__ import annotations

import math
import time

from app.services.simulator import run_simulation

AREA_LABELS = {
    "climatizacion": "Climatización", "iluminacion": "Iluminación", "ventilacion": "Ventilación",
    "servicios": "Servicios generales", "no_medido": "Otras cargas",
}
SIMULATION_LIMITS = {
    "peak_shaving_kw": (45.0, 200), "night_reduction_pct": (75.0, 100),
    "reactive_fix_pct": (100.0, 100), "num_sites": (1.0, 300),
}
FORENSIC_FIELDS = (
    "total_bill_pen", "base_bill_pen", "efecto_mercado_pen", "desperdicio_total_pen", "medidor_kwh",
    "desperdicio_nocturno_pen", "desperdicio_nocturno_usd", "desperdicio_picos_hp_pen",
    "desperdicio_reactiva_pen", "evitable_night_kwh", "kw_hp_pen", "recoverable_peak_kw",
)

TOOL_DECLARATIONS = [
    {"type": "function", "name": name, "description": description,
     "parameters": {"type": "object", "properties": properties}}
    for name, description, properties in (
        ("get_monthly_forensic", "Importes, consumo agregado, ahorro nocturno en S/ y US$, alertas +30 % y pico en Hora Punta.", {}),
        ("query_circuit_metrics", "Estimaciones por área operativa y alertas de consumo de la sede activa.",
         {"area": {"type": "string", "enum": list(AREA_LABELS)}}),
        ("get_peak_and_night_incidents",
         "Reglas de negocio: anomalías +30 % por circuito/equipo, consumo fantasma nocturno (23:00 a 07:00 en S/ y US$ en Iluminación y Aire Acondicionado) y pico máximo simultáneo en Hora Punta (18:00 a 23:00).", {}),
        ("simulate_executive_savings", "Proyecta ahorros para la sede activa.",
         {key: {"type": "number", "minimum": 0, "maximum": limit} for key, (_, limit) in SIMULATION_LIMITS.items()}),
    )
]


def _bounded(value: object, default: float, upper: int) -> float:
    if isinstance(value, (int, float)) and math.isfinite(value):
        return min(max(value, 0), upper)
    return default


def execute_tool(name: str, args: dict, dashboard: dict) -> tuple[dict, dict]:
    start = time.perf_counter()
    safe_args: dict = {}
    if name == "get_monthly_forensic":
        selected = dashboard["current_kpis"]
        result = {field: selected.get(field, 0) for field in FORENSIC_FIELDS}
        result["mes_base_del_efecto_mercado"] = selected.get("base_ym")
        result["comparacion_con_mes_anterior"] = dashboard.get("monthly_change")
        tc = float(dashboard.get("exchange_rate") or 3.75)
        if not result.get("desperdicio_nocturno_usd") and result.get("desperdicio_nocturno_pen"):
            result["desperdicio_nocturno_usd"] = round(result["desperdicio_nocturno_pen"] / tc, 2)
        closed = dashboard.get("closed_doors_analysis") or {}
        peak_hp = dashboard.get("peak_demand_hp") or {}
        result["tipo_cambio"] = tc
        result["anomalias_30_pct_count"] = len(dashboard.get("circuit_anomalies_30pct") or [])
        result["consumo_nocturno_23_07"] = {
            "horario": closed.get("window", "23:00 a 07:00"),
            "costo_pen": closed.get("cost_pen", result["desperdicio_nocturno_pen"]),
            "costo_usd": closed.get("cost_usd", result["desperdicio_nocturno_usd"]),
            "iluminacion_alta": bool(closed.get("lighting_high_night")),
            "aire_acondicionado_alto": bool(closed.get("hvac_high_night")),
        }
        result["pico_hora_punta_18_23"] = {
            "horario": peak_hp.get("window", "18:00 a 23:00"),
            "peak_kw": peak_hp.get("peak_kw", 0),
            "peak_timestamp": peak_hp.get("peak_timestamp"),
            "dispositivos": [
                {"nombre": d["friendly_name"], "codigo": d["circuit_code"], "kw": d["kw"], "share_pct": d["share_pct"]}
                for d in (peak_hp.get("devices") or [])[:5]
            ],
        }
        source = "Importes, consumo del recibo y reglas de auditoría energética"
    elif name == "query_circuit_metrics":
        area_id = args.get("area")
        if isinstance(area_id, str) and area_id in AREA_LABELS:
            safe_args = {"area": area_id}
        anomalies_30 = dashboard.get("circuit_anomalies_30pct") or []
        closed = dashboard.get("closed_doors_analysis") or {}
        night_circuits = closed.get("high_consumption_circuits") or []
        result = {"areas": [
            {
                "area": AREA_LABELS[row["area_id"]],
                "area_id": row["area_id"],
                "cost_pen": row["cost_pen"],
                "share_pct": row["share_pct"],
                "monthly_savings_pen": row["monthly_savings_pen"],
                "anomalias_30_pct": [
                    {
                        "circuito": a["friendly_name"],
                        "codigo": a["circuit_code"],
                        "variacion_pct": a["variacion_pct"],
                        "consumo_actual": a["consumo_actual"],
                        "promedio_mes_anterior": a["promedio_mes_anterior"],
                        "unit": a["unit"],
                    }
                    for a in anomalies_30 if a.get("area_id") == row["area_id"]
                ],
                "consumo_alto_madrugada_23_07": [
                    {
                        "circuito": c["friendly_name"],
                        "codigo": c["circuit_code"],
                        "night_avg_kw": c["night_avg_kw"],
                        "night_kwh": c["night_kwh"],
                        "costo_pen": c["est_night_pen"],
                        "costo_usd": c["est_night_usd"],
                    }
                    for c in night_circuits if c.get("area_id") == row["area_id"]
                ],
            }
            for row in dashboard["business_areas"] if row["area_id"] in AREA_LABELS
            and (not safe_args or row["area_id"] == safe_args["area"])
        ], "area_solicitada": AREA_LABELS.get(safe_args.get("area", ""), ""),
            "total_bill_pen": dashboard["current_kpis"]["total_bill_pen"]}
        source = "Reparto del recibo proporcional a la energía medida por área"
    elif name == "get_peak_and_night_incidents":
        closed = dashboard.get("closed_doors_analysis") or {}
        peak_hp = dashboard.get("peak_demand_hp") or {}
        anomalies_30 = dashboard.get("circuit_anomalies_30pct") or []
        result = {
            "oportunidades": [
                {"area": AREA_LABELS[row["area_id"]], "ahorro_mensual_pen": row["monthly_savings_pen"]}
                for row in dashboard["savings_ledger"] if row["area_id"] in AREA_LABELS
            ],
            "anomalias_30_pct": [
                {
                    "circuit_id": a["circuit_id"],
                    "codigo": a["circuit_code"],
                    "circuito": a["friendly_name"],
                    "consumo_actual": a["consumo_actual"],
                    "promedio_mes_anterior": a["promedio_mes_anterior"],
                    "umbral_30_pct": a["umbral_30_pct"],
                    "variacion_pct": a["variacion_pct"],
                    "unit": a["unit"],
                    "severity": a["severity"],
                }
                for a in anomalies_30
            ],
            "consumo_nocturno_23_07": {
                "horario": closed.get("window", "23:00 a 07:00"),
                "night_kwh": closed.get("night_kwh", 0),
                "costo_pen": closed.get("cost_pen", 0),
                "costo_usd": closed.get("cost_usd", 0),
                "total_night_energy_pen": closed.get("total_night_energy_pen", 0),
                "total_night_energy_usd": closed.get("total_night_energy_usd", 0),
                "iluminacion_consumo_alto": bool(closed.get("lighting_high_night")),
                "aire_acondicionado_consumo_alto": bool(closed.get("hvac_high_night")),
                "circuitos_altos": [
                    {
                        "codigo": c["circuit_code"],
                        "circuito": c["friendly_name"],
                        "area": c["area_label"],
                        "night_kwh": c["night_kwh"],
                        "night_avg_kw": c["night_avg_kw"],
                        "costo_pen": c["est_night_pen"],
                        "costo_usd": c["est_night_usd"],
                    }
                    for c in (closed.get("high_consumption_circuits") or [])
                ],
            },
            "pico_hora_punta_18_23": {
                "horario": peak_hp.get("window", "18:00 a 23:00"),
                "peak_kw": peak_hp.get("peak_kw", 0),
                "peak_timestamp": peak_hp.get("peak_timestamp"),
                "kw_hp_pen": peak_hp.get("kw_hp_pen", 0),
                "kw_hp_usd": peak_hp.get("kw_hp_usd", 0),
                "est_peak_billing_pen": peak_hp.get("est_peak_billing_pen", 0),
                "est_peak_billing_usd": peak_hp.get("est_peak_billing_usd", 0),
                "recoverable_peak_kw": peak_hp.get("recoverable_peak_kw", 0),
                "recoverable_peak_pen": peak_hp.get("recoverable_peak_pen", 0),
                "recoverable_peak_usd": peak_hp.get("recoverable_peak_usd", 0),
                "dispositivos_responsables": [
                    {
                        "codigo": d["circuit_code"],
                        "nombre": d["friendly_name"],
                        "area_id": d["area_id"],
                        "kw": d["kw"],
                        "share_pct": d["share_pct"],
                    }
                    for d in (peak_hp.get("devices") or [])
                ],
                "impacto_recibo": peak_hp.get("impact_explanation", ""),
                "evidencia_demanda_coincidente": peak_hp.get("basis", ""),
            },
        }
        source = "Auditoría de anomalías +30 %, consumo nocturno (23:00–07:00) y Hora Punta (18:00–23:00)"
    elif name == "simulate_executive_savings":
        safe_args = {
            key: _bounded(args.get(key), default, upper) for key, (default, upper) in SIMULATION_LIMITS.items()
        }
        safe_args["num_sites"] = max(1, int(safe_args["num_sites"]))
        simulation = run_simulation(dashboard=dashboard, **safe_args)
        result = {
            "sede": simulation["breakdown_1_site"],
            "proyeccion_anual_pen": simulation["multi_site"]["annual_savings_pen"],
            "locales_proyectados": safe_args["num_sites"],
        }
        source = "Simulador sobre el recibo de la sede"
    else:
        raise ValueError("Herramienta desconocida.")
    result["periodo"] = dashboard["selected_month"]
    result["estado"] = "PROYECCIÓN · POR VALIDAR"
    return result, {"agent": "Analista de energía", "tool": name, "args": safe_args, "source": source,
                    "duration_ms": round((time.perf_counter() - start) * 1000, 1)}
