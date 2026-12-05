"""Herramientas del copiloto. Reciben exclusivamente el dashboard autorizado por FastAPI.

Conserva intactas las 4 herramientas originales del panel y añade herramientas desacopladas
respaldadas por los contratos de Persona 1 y Persona 2 (`app.agents.contracts`), incluyendo
soporte para `USE_MOCK_ANALYTICS=true` y lectura del plano indexado / Excel pegados (`red_electrica.plano`).
"""

from __future__ import annotations

import math
import re
import time
import unicodedata
from typing import Any

from app.agents.contracts import (
    get_anomaly_report,
    get_measurement_contract,
    get_month_forecast,
    get_period_comparison,
    get_plan_index_contract,
    get_topology_contract,
    resolve_topology_entities,
    use_mock_analytics,
)
from app.services.simulator import run_simulation

AREA_LABELS = {
    "climatizacion": "Climatización",
    "iluminacion": "Iluminación",
    "ventilacion": "Ventilación",
    "servicios": "Servicios generales",
    "no_medido": "Otras cargas",
}
EQUIPMENT_SYNONYMS: dict[str, str] = {
    "enfriador 1": "chiller_1",
    "enfriador_1": "chiller_1",
    "enfriador central 1": "chiller_1",
    "enfriador 2": "chiller_2",
    "enfriador_2": "chiller_2",
    "enfriador central 2": "chiller_2",
}
SIMULATION_LIMITS = {
    "peak_shaving_kw": (45.0, 200),
    "night_reduction_pct": (75.0, 100),
    "reactive_fix_pct": (100.0, 100),
    "num_sites": (1.0, 300),
}
FORENSIC_FIELDS = (
    "total_bill_pen",
    "base_bill_pen",
    "efecto_mercado_pen",
    "desperdicio_total_pen",
    "medidor_kwh",
    "desperdicio_nocturno_pen",
    "desperdicio_nocturno_usd",
    "desperdicio_picos_hp_pen",
    "desperdicio_reactiva_pen",
    "evitable_night_kwh",
    "kw_hp_pen",
    "recoverable_peak_kw",
)

TOOL_DECLARATIONS = [
    {
        "type": "function",
        "name": name,
        "description": description,
        "parameters": {"type": "object", "properties": properties},
    }
    for name, description, properties in (
        (
            "get_monthly_forensic",
            "Importes, consumo agregado, ahorro nocturno en S/ y US$, alertas +30 % y pico en Hora Punta.",
            {},
        ),
        (
            "query_circuit_metrics",
            "Estimaciones por área operativa y alertas de consumo de la sede activa.",
            {"area": {"type": "string", "enum": list(AREA_LABELS)}},
        ),
        (
            "get_peak_and_night_incidents",
            "Reglas de negocio: anomalías +30 % por circuito/equipo, consumo fantasma nocturno (23:00 a 07:00 en S/ y US$ en Iluminación y Aire Acondicionado) y pico máximo simultáneo en Hora Punta (18:00 a 23:00).",
            {},
        ),
        (
            "simulate_executive_savings",
            "Proyecta ahorros para la sede activa.",
            {
                key: {"type": "number", "minimum": 0, "maximum": limit}
                for key, (_, limit) in SIMULATION_LIMITS.items()
            },
        ),
        (
            "compare_periods",
            "Compara dos períodos mensuales (AAAA-MM) en factura, consumo kWh, demanda kW, descomposición causal (tarifa, consumo, potencia, reactiva), equipos responsables y qué queda por confirmar.",
            {
                "base_ym": {"type": "string", "description": "Mes base en formato AAAA-MM, ej. 2026-05."},
                "target_ym": {"type": "string", "description": "Mes objetivo en formato AAAA-MM, ej. 2026-06."},
            },
        ),
        (
            "explain_period_variation",
            "Explica las causas de variación entre dos meses separando tarifa, consumo, operación/demanda, reactiva y puntos pendientes de confirmación.",
            {
                "base_ym": {"type": "string", "description": "Mes base en formato AAAA-MM."},
                "target_ym": {"type": "string", "description": "Mes objetivo en formato AAAA-MM."},
            },
        ),
        (
            "get_equipment_variation",
            "Identifica en qué equipos, circuitos o tableros se concentra la variación entre dos períodos, con estado de validación del unifilar.",
            {
                "base_ym": {"type": "string", "description": "Mes base en formato AAAA-MM."},
                "target_ym": {"type": "string", "description": "Mes objetivo en formato AAAA-MM."},
                "equipment": {"type": "string", "description": "Código o nombre opcional de equipo/tablero para filtrar."},
            },
        ),
        (
            "detect_anomalies",
            "Detecta comportamientos atípicos e indica cuándo ocurrieron, dónde (equipo/tablero), su impacto estimado y qué queda por confirmar.",
            {
                "ym": {"type": "string", "description": "Mes objetivo en formato AAAA-MM."},
                "equipment": {"type": "string", "description": "Código opcional de circuito/equipo."},
                "area": {"type": "string", "enum": list(AREA_LABELS)},
            },
        ),
        (
            "forecast_month",
            "Proyecta el consumo (kWh), factura (S/) y demanda (kW) de un mes objetivo usando solo datos previos al corte, y contrasta contra lo observado si existe.",
            {
                "target_ym": {"type": "string", "description": "Mes a proyectar en formato AAAA-MM, ej. 2026-09."},
                "cutoff_ym": {"type": "string", "description": "Último mes usado para entrenar, ej. 2026-08."},
            },
        ),
        (
            "lookup_topology_entity",
            "Ubica un equipo, tablero o medidor en el mapa validado de topología (Persona 1) usando sinónimos, código DWG o lenguaje natural, incluyendo discrepancias con Excel pegado si existen.",
            {
                "query": {"type": "string", "description": "Nombre, código o sinónimo del equipo/tablero."},
            },
        ),
        (
            "inspect_plan_documents",
            "Consulta las secciones indexadas del plano DWG/DXF, objetos pegados y la comparación de la memoria de cálculo en Excel contra el dibujo (donde manda el dibujo).",
            {},
        ),
    )
]


def _bounded(value: object, default: float, upper: int) -> float:
    if isinstance(value, (int, float)) and math.isfinite(value):
        return min(max(value, 0), upper)
    return default


def _prev_ym(ym: str) -> str:
    if not ym or len(ym) != 7 or ym[4] != "-":
        return "2026-05"
    year, month = int(ym[:4]), int(ym[5:7])
    return f"{year - 1}-12" if month == 1 else f"{year}-{month - 1:02d}"


def _resolve_pair(args: dict[str, Any], dashboard: dict[str, Any]) -> tuple[str, str]:
    target_ym = str(args.get("target_ym") or dashboard.get("selected_month") or "2026-06")
    base_ym = str(args.get("base_ym") or _prev_ym(target_ym))
    if base_ym > target_ym:
        base_ym, target_ym = target_ym, base_ym
    return base_ym, target_ym


def _normalize_equipment_query(text: str) -> str:
    """Normaliza sinónimos conocidos (ej. enfriador 1/2) a su código canónico de circuito."""
    cleaned = "".join(
        ch for ch in unicodedata.normalize("NFD", text.lower()) if not unicodedata.combining(ch)
    )
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if cleaned in EQUIPMENT_SYNONYMS:
        return EQUIPMENT_SYNONYMS[cleaned]
    for alias, canonical in sorted(EQUIPMENT_SYNONYMS.items(), key=lambda item: -len(item[0])):
        if re.search(rf"(?<![a-z0-9]){re.escape(alias)}(?![a-z0-9])", cleaned):
            return canonical
    return text.strip()


def _attach_measurement_contract(result: dict[str, Any], dashboard: dict[str, Any]) -> None:
    mc = get_measurement_contract(dashboard)
    if mc is None:
        return
    result["contrato_medicion"] = mc.model_dump()
    alerts = list(
        dict.fromkeys([*(mc.warnings or []), *([mc.missing_data_notice] if mc.missing_data_notice else [])])
    )
    if alerts:
        result["advertencias_medicion"] = alerts
        if isinstance(result.get("pending_confirmation"), list):
            result["pending_confirmation"] = list(dict.fromkeys([*result["pending_confirmation"], *alerts]))


def execute_tool(
    name: str,
    args: dict[str, Any],
    dashboard: dict[str, Any],
    *,
    load_month=None,
    owner_id: str | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    start = time.perf_counter()
    safe_args: dict[str, Any] = {}
    status_label = "PROYECCIÓN · POR VALIDAR"

    if name == "get_monthly_forensic":
        selected = dashboard["current_kpis"]
        result: dict[str, Any] = {field: selected.get(field, 0) for field in FORENSIC_FIELDS}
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
                {
                    "nombre": d["friendly_name"],
                    "codigo": d["circuit_code"],
                    "kw": d["kw"],
                    "share_pct": d["share_pct"],
                }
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
        result = {
            "areas": [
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
                        for a in anomalies_30
                        if a.get("area_id") == row["area_id"]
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
                        for c in night_circuits
                        if c.get("area_id") == row["area_id"]
                    ],
                }
                for row in dashboard["business_areas"]
                if row["area_id"] in AREA_LABELS
                and (not safe_args or row["area_id"] == safe_args["area"])
            ],
            "area_solicitada": AREA_LABELS.get(safe_args.get("area", ""), ""),
            "total_bill_pen": dashboard["current_kpis"]["total_bill_pen"],
        }
        source = "Reparto del recibo proporcional a la energía medida por área"

    elif name == "get_peak_and_night_incidents":
        closed = dashboard.get("closed_doors_analysis") or {}
        peak_hp = dashboard.get("peak_demand_hp") or {}
        anomalies_30 = dashboard.get("circuit_anomalies_30pct") or []
        result = {
            "oportunidades": [
                {"area": AREA_LABELS[row["area_id"]], "ahorro_mensual_pen": row["monthly_savings_pen"]}
                for row in dashboard["savings_ledger"]
                if row["area_id"] in AREA_LABELS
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
            key: _bounded(args.get(key), default, upper)
            for key, (default, upper) in SIMULATION_LIMITS.items()
        }
        safe_args["num_sites"] = max(1, int(safe_args["num_sites"]))
        simulation = run_simulation(dashboard=dashboard, **safe_args)
        result = {
            "sede": simulation["breakdown_1_site"],
            "proyeccion_anual_pen": simulation["multi_site"]["annual_savings_pen"],
            "locales_proyectados": safe_args["num_sites"],
        }
        source = "Simulador sobre el recibo de la sede"

    elif name in {"compare_periods", "explain_period_variation"}:
        base_ym, target_ym = _resolve_pair(args, dashboard)
        safe_args = {"base_ym": base_ym, "target_ym": target_ym}
        comparison = get_period_comparison(
            base_ym, target_ym, dashboard, load_month=load_month, owner_id=owner_id
        )
        result = comparison.model_dump()
        source = comparison.source
        if not comparison.data_available:
            status_label = "DATOS INSUFICIENTES · SIN FALLBACK SIMULADO"
        else:
            status_label = (
                "MOCK CONTRATO" if comparison.data_origin == "mock_contract" else "VERIFICADO · MOTOR ANALÍTICO"
            )

    elif name == "get_equipment_variation":
        base_ym, target_ym = _resolve_pair(args, dashboard)
        safe_args = {"base_ym": base_ym, "target_ym": target_ym}
        comparison = get_period_comparison(
            base_ym, target_ym, dashboard, load_month=load_month, owner_id=owner_id
        )
        raw_eq = str(args.get("equipment") or "").strip()
        eq_query = _normalize_equipment_query(raw_eq) if raw_eq else ""
        deltas = list(comparison.equipment_deltas)
        if eq_query:
            safe_args["equipment"] = eq_query
            matched_nodes = resolve_topology_entities(eq_query, dashboard=dashboard)
            matched_ids = {node.id for node in matched_nodes} | {eq_query}
            filtered = [
                d
                for d in deltas
                if d.circuit_id in matched_ids
                or eq_query.lower() in d.circuit_id.lower()
                or eq_query.lower() in d.dwg_code.lower()
                or eq_query.lower() in d.friendly_name.lower()
            ]
            if filtered:
                deltas = filtered
        result = {
            "site_id": comparison.site_id,
            "base_ym": comparison.base_ym,
            "target_ym": comparison.target_ym,
            "base_label": comparison.base_label,
            "target_label": comparison.target_label,
            "delta_bill_pen": comparison.delta_bill_pen,
            "delta_kwh": comparison.delta_kwh,
            "unmetered_pct": comparison.target.unmetered_pct,
            "equipment_deltas": [d.model_dump() for d in deltas],
            "pending_confirmation": list(comparison.pending_confirmation),
            "data_available": comparison.data_available,
            "missing_data_notice": comparison.missing_data_notice,
            "data_origin": comparison.data_origin,
        }
        source = comparison.source
        if not comparison.data_available:
            status_label = "DATOS INSUFICIENTES · SIN FALLBACK SIMULADO"
        else:
            status_label = (
                "MOCK CONTRATO" if comparison.data_origin == "mock_contract" else "VERIFICADO · TELEMETRÍA POR EQUIPO"
            )

    elif name == "detect_anomalies":
        ym = str(args.get("ym") or dashboard.get("selected_month") or "")
        raw_equipment = str(args.get("equipment") or "").strip() or None
        equipment = _normalize_equipment_query(raw_equipment) if raw_equipment else None
        area = args.get("area") if args.get("area") in AREA_LABELS else None
        if equipment:
            matched = resolve_topology_entities(equipment, dashboard=dashboard)
            if matched:
                equipment = matched[0].id
        safe_args = {k: v for k, v in (("ym", ym), ("equipment", equipment), ("area", area)) if v}
        report = get_anomaly_report(ym or None, dashboard, equipment=equipment, area_id=area, owner_id=owner_id)
        result = report.model_dump()
        source = report.source
        if not report.data_available:
            status_label = "DATOS INSUFICIENTES · SIN FALLBACK SIMULADO"
        else:
            status_label = "MOCK CONTRATO" if report.data_origin == "mock_contract" else "AUDITORÍA DE ANOMALÍAS"

    elif name == "forecast_month":
        target_ym = str(args.get("target_ym") or "2026-09")
        cutoff_ym = str(args.get("cutoff_ym") or _prev_ym(target_ym))
        safe_args = {"target_ym": target_ym, "cutoff_ym": cutoff_ym}
        forecast = get_month_forecast(target_ym, dashboard, cutoff_ym=cutoff_ym, owner_id=owner_id)
        result = forecast.model_dump()
        source = forecast.source
        if not forecast.data_available:
            status_label = "DATOS INSUFICIENTES · SIN FALLBACK SIMULADO"
        else:
            status_label = (
                "PROYECCIÓN · CONTRASTE CON OBSERVADO"
                if forecast.observed_contrast.available
                else "PROYECCIÓN · POR CONFIRMAR"
            )

    elif name == "lookup_topology_entity":
        raw_query = str(args.get("query") or "").strip()
        query_text = _normalize_equipment_query(raw_query) if raw_query else ""
        safe_args = {"query": query_text}
        topo = get_topology_contract(dashboard)
        matched = resolve_topology_entities(query_text, topo) if query_text else topo.nodes[:8]
        result = {
            "site": topo.site,
            "matched_nodes": [node.model_dump() for node in matched[:6]],
            "validation_summary": topo.validation_summary.model_dump(),
            "unmetered_loads": [u.model_dump() for u in topo.unmetered_loads],
            "plan_index": topo.plan_index.model_dump() if topo.plan_index else None,
            "data_origin": topo.data_origin,
        }
        source = "Mapa validado de topología, plano indexado y puntos de medición (Persona 1)"
        status_label = "TOPOLOGÍA VALIDADA"

    elif name == "inspect_plan_documents":
        plan_index = get_plan_index_contract(dashboard)
        if plan_index is None:
            result = {
                "available": False,
                "message": "El plano actual no tiene secciones indexadas ni memoria de cálculo en Excel pegada.",
            }
        else:
            result = {
                "available": True,
                "plan_index": plan_index.model_dump(),
            }
        source = "Diagrama unifilar indexado (DWG/DXF) y objetos Excel pegados"
        status_label = "PLANO INDEXADO"

    else:
        raise ValueError("Herramienta desconocida.")

    _attach_measurement_contract(result, dashboard)
    result.setdefault("periodo", dashboard.get("selected_month"))
    result["estado"] = status_label
    result["mock_mode"] = use_mock_analytics()
    trace = {
        "agent": "Analista de energía",
        "tool": name,
        "args": safe_args,
        "source": source,
        "duration_ms": round((time.perf_counter() - start) * 1000, 1),
    }
    return result, trace