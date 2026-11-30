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
    "desperdicio_nocturno_pen", "desperdicio_picos_hp_pen", "desperdicio_reactiva_pen", "evitable_night_kwh",
)

TOOL_DECLARATIONS = [
    {"type": "function", "name": name, "description": description,
     "parameters": {"type": "object", "properties": properties}}
    for name, description, properties in (
        ("get_monthly_forensic", "Importes y consumo agregados del período de la sede activa.", {}),
        ("query_circuit_metrics", "Estimaciones por área operativa de la sede activa.",
         {"area": {"type": "string", "enum": list(AREA_LABELS)}}),
        ("get_peak_and_night_incidents", "Oportunidades estimadas por categoría de la sede activa.", {}),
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
        result = {field: selected[field] for field in FORENSIC_FIELDS}
        source = "Importes y consumo del recibo con estimaciones"
    elif name == "query_circuit_metrics":
        area_id = args.get("area")
        if isinstance(area_id, str) and area_id in AREA_LABELS:
            safe_args = {"area": area_id}
        result = {"areas": [
            {"area": AREA_LABELS[row["area_id"]], "cost_pen": row["cost_pen"], "share_pct": row["share_pct"],
             "monthly_savings_pen": row["monthly_savings_pen"]}
            for row in dashboard["business_areas"] if row["area_id"] in AREA_LABELS
            and (not safe_args or row["area_id"] == safe_args["area"])
        ]}
        source = "Reparto estimado por áreas operativas"
    elif name == "get_peak_and_night_incidents":
        result = {"oportunidades": [
            {"area": AREA_LABELS[row["area_id"]], "ahorro_mensual_pen": row["monthly_savings_pen"]}
            for row in dashboard["savings_ledger"] if row["area_id"] in AREA_LABELS
        ]}
        source = "Estimación mensual de oportunidades"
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
