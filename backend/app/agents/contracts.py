"""Contratos congelados (Persona 1 y Persona 2) + capa adaptadora con fallback mock.

Permite que Persona 3 (Agente IA y conversación) avance de forma independiente con
`USE_MOCK_ANALYTICS=true` y se conecte sin cambios de lógica cuando Persona 1
actualice `docs/topology_map.json` y Persona 2 publique las funciones analíticas en
`app/services/analytics.py`.

Soporta además el bloque `red_electrica.plano` (secciones indexadas y memoria de
cálculo en Excel pegada en el DWG/DXF) introducido en main.
"""

from __future__ import annotations

import json
import logging
import os
import re
import unicodedata
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.core.config import settings

logger = logging.getLogger(__name__)

MappingStatus = Literal["confirmed", "doubtful", "unconfirmed", "unmetered"]
AreaId = Literal["climatizacion", "iluminacion", "ventilacion", "servicios", "no_medido"]
DriverCategory = Literal[
    "tariff", "consumption", "demand", "reactive", "operation", "exchange_rate", "other"
]
DataOrigin = Literal["real_analytics", "derived_dashboard", "mock_contract", "insufficient_data"]

_SHORT_MONTHS = (
    "Ene", "Feb", "Mar", "Abr", "May", "Jun",
    "Jul", "Ago", "Sep", "Oct", "Nov", "Dic",
)

_DEFAULT_ALIASES: dict[str, tuple[str, ...]] = {
    "tg_tr2_hvac": ("tg-tr2", "tg tr2", "tf-aa", "hvac", "tablero hvac", "aire acondicionado central", "climatizacion central"),
    "chiller_1": (
        "chiller 1",
        "chiller_1",
        "chill1",
        "chill 1",
        "enfriador 1",
        "enfriador_1",
        "enfriador central 1",
        "equipo 1",
        "planta de frio 1",
    ),
    "chiller_2": (
        "chiller 2",
        "chiller_2",
        "chill2",
        "chill 2",
        "enfriador 2",
        "enfriador_2",
        "enfriador central 2",
        "equipo 2",
        "planta de frio 2",
    ),
    "tf_umas_1": ("umas 1", "uma 1", "tf-umas 1", "tf-umas1", "manejadora 1", "aire frio zona 1"),
    "tf_umas_2": ("umas 2", "uma 2", "tf-umas 2", "tf-umas2", "manejadora 2", "aire frio zona 2"),
    "tf_bahs": ("tf-bahs", "bahs", "bombas secundarias", "agua helada secundarias"),
    "tf_bahp": ("tf-bahp", "bahp", "bombas primarias", "agua helada primarias"),
    "subtd_tf_aa1": ("subtd", "tf-aa1", "subtd-tg-tr2", "auxiliares aire", "auxiliares hvac"),
    "tf_vm": ("tf-vm", "tf vm", "extractores", "ventilacion mecanica", "ventilacion 24/7", "extraccion"),
    "tg_tr1_alum": ("tg-tr1", "tg tr1", "iluminacion general", "alumbrado general", "llave general tg-tr1"),
    "td_a1": ("td-a1", "td a1", "piso 1", "primer piso", "iluminacion piso 1", "alumbrado piso 1"),
    "td_a2": ("td-a2", "td a2", "piso 2", "segundo piso", "iluminacion piso 2", "alumbrado piso 2"),
    "td_a3": ("td-a3", "td a3", "piso 3", "tercer piso", "iluminacion piso 3", "alumbrado piso 3"),
    "td_a4": ("td-a4", "td a4", "piso 4", "cuarto piso", "iluminacion piso 4", "alumbrado piso 4"),
    "tge_tr1": ("tge-tr1", "tge tr1", "servicios criticos", "servicios generales", "llave general tge-tr1"),
    "td_fe": ("td-fe", "td fe", "fuerza especial", "fuerza estabilizada", "cajas y ti"),
    "tta_red_normal": ("tta-tr1", "tta", "red normal", "transferencia normal"),
    "tta_red_emergencia": ("emergen", "red de emergencia", "grupo electrogeno", "generador", "planta de emergencia"),
}

_FALLBACK_SALAVERRY_NODES: tuple[dict[str, Any], ...] = (
    {
        "id": "tg_tr2_hvac",
        "tablero": "TG-TR2 (TF-AA) - HVAC",
        "punto_csv": "TG-TR2 (TF-AA)",
        "friendly_name": "Aire Acondicionado y Ventilación Central",
        "area_negocio": "Climatización completa de la tienda",
        "parent_id": None,
        "level": "feeder",
        "dwg_code": "TG-TR2(TF-AA)",
        "voltage_nominal": 460,
        "area_id": "climatizacion",
    },
    {
        "id": "chiller_1",
        "tablero": "TG-TR2 (TF-AA) - HVAC",
        "punto_csv": "Chiller 1",
        "friendly_name": "Aire Acondicionado Central — Equipo 1",
        "area_negocio": "Planta de frío principal de la tienda",
        "parent_id": "tg_tr2_hvac",
        "level": "subcircuit",
        "dwg_code": "CHILL1",
        "voltage_nominal": 460,
        "area_id": "climatizacion",
    },
    {
        "id": "chiller_2",
        "tablero": "TG-TR2 (TF-AA) - HVAC",
        "punto_csv": "Chiller 2",
        "friendly_name": "Aire Acondicionado Central — Equipo 2",
        "area_negocio": "Planta de frío de apoyo",
        "parent_id": "tg_tr2_hvac",
        "level": "subcircuit",
        "dwg_code": "CHILL2",
        "voltage_nominal": 460,
        "area_id": "climatizacion",
    },
    {
        "id": "tf_vm",
        "tablero": "TG-TR2 (TF-AA) - HVAC",
        "punto_csv": "TF-VM",
        "friendly_name": "Extractores y Ventilación Mecánica 24/7",
        "area_negocio": "Extracción continua de aire",
        "parent_id": "tg_tr2_hvac",
        "level": "subcircuit",
        "dwg_code": "TF-VM",
        "voltage_nominal": 460,
        "area_id": "ventilacion",
    },
    {
        "id": "tg_tr1_alum",
        "tablero": "Tableros TG-TR1 Iluminación",
        "punto_csv": "Llave general TG-TR1",
        "friendly_name": "Iluminación General de Tienda",
        "area_negocio": "Alumbrado comercial de Pisos 1 al 4",
        "parent_id": None,
        "level": "feeder",
        "dwg_code": "TG-TR1",
        "voltage_nominal": 380,
        "area_id": "iluminacion",
    },
    {
        "id": "td_a1",
        "tablero": "Tableros TG-TR1 Iluminación",
        "punto_csv": "Tablero TD-A1 (Alumbrado Primer Piso)",
        "friendly_name": "Iluminación — Piso 1",
        "area_negocio": "Piso 1 — Salón de Ventas Principal",
        "parent_id": "tg_tr1_alum",
        "level": "subcircuit",
        "dwg_code": "TD-A1",
        "voltage_nominal": 380,
        "area_id": "iluminacion",
        "floor_number": 1,
    },
    {
        "id": "td_a2",
        "tablero": "Tableros TG-TR1 Iluminación",
        "punto_csv": "Tablero TD-A2 (Alumbrado Segundo Piso)",
        "friendly_name": "Iluminación — Piso 2",
        "area_negocio": "Piso 2 — Salón de Ventas",
        "parent_id": "tg_tr1_alum",
        "level": "subcircuit",
        "dwg_code": "TD-A2",
        "voltage_nominal": 380,
        "area_id": "iluminacion",
        "floor_number": 2,
    },
    {
        "id": "td_a3",
        "tablero": "Tableros TG-TR1 Iluminación",
        "punto_csv": "Tablero TD-A3 (Alumbrado Tercer Piso)",
        "friendly_name": "Iluminación — Piso 3",
        "area_negocio": "Piso 3 — Salón de Ventas",
        "parent_id": "tg_tr1_alum",
        "level": "subcircuit",
        "dwg_code": "TD-A3",
        "voltage_nominal": 380,
        "area_id": "iluminacion",
        "floor_number": 3,
    },
    {
        "id": "td_a4",
        "tablero": "Tableros TG-TR1 Iluminación",
        "punto_csv": "Tablero TD-A4 (Alumbrado Cuarto Piso)",
        "friendly_name": "Iluminación — Piso 4",
        "area_negocio": "Piso 4 — Salón de Ventas y Almacén",
        "parent_id": "tg_tr1_alum",
        "level": "subcircuit",
        "dwg_code": "TD-A4",
        "voltage_nominal": 380,
        "area_id": "iluminacion",
        "floor_number": 4,
    },
    {
        "id": "tge_tr1",
        "tablero": "Tableros TGE-TR1",
        "punto_csv": "Llave General TGE-TR1",
        "friendly_name": "Servicios Críticos y Equipos de Tienda",
        "area_negocio": "Cajas, servidores, escaleras e iluminación de emergencia",
        "parent_id": None,
        "level": "feeder",
        "dwg_code": "TGE-TR1",
        "voltage_nominal": 380,
        "area_id": "servicios",
    },
    {
        "id": "td_fe",
        "tablero": "Tableros TGE-TR1",
        "punto_csv": "Tablero TD-FE",
        "friendly_name": "Equipos de Fuerza Especial",
        "area_negocio": "Motores y equipos auxiliares de fuerza",
        "parent_id": "tge_tr1",
        "level": "subcircuit",
        "dwg_code": "TD-FE",
        "voltage_nominal": 380,
        "area_id": "servicios",
    },
)


def use_mock_analytics() -> bool:
    """Devuelve True cuando se activa explícitamente el modo mock por entorno."""
    return os.getenv("USE_MOCK_ANALYTICS", "false").strip().lower() in {"1", "true", "yes", "on"}


def _norm(text: str) -> str:
    cleaned = "".join(
        ch for ch in unicodedata.normalize("NFD", text.lower()) if not unicodedata.combining(ch)
    )
    cleaned = cleaned.replace("setiembre", "septiembre")
    return re.sub(r"\s+", " ", cleaned).strip()


def _compact_code(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", _norm(re.sub(r"\(.*", "", text)))


def _month_label(ym: str) -> str:
    if ym and re.fullmatch(r"20\d{2}-(?:0[1-9]|1[0-2])", ym):
        return f"{_SHORT_MONTHS[int(ym[5:7]) - 1]} {ym[:4]}"
    return ym


def _prev_ym(ym: str) -> str:
    year, month = int(ym[:4]), int(ym[5:7])
    if month == 1:
        return f"{year - 1}-12"
    return f"{year}-{month - 1:02d}"


def _infer_area_id(node_id: str, area_negocio: str = "", tablero: str = "") -> AreaId:
    text = _norm(f"{node_id} {area_negocio} {tablero}")
    if any(tok in text for tok in ("tf_vm", "tf-vm", "ventilacion mecanica", "extractor")):
        return "ventilacion"
    if any(tok in text for tok in ("ilumin", "alumbrado", "td_a", "td-a", "tg_tr1", "tg-tr1")):
        return "iluminacion"
    if any(tok in text for tok in ("climat", "hvac", "chiller", "enfriador", "umas", "bahs", "bahp", "tf-aa", "tg_tr2", "tg-tr2")):
        return "climatizacion"
    if any(tok in text for tok in ("tge", "td_fe", "td-fe", "servicio", "fuerza", "cajas", "tta", "emergen")):
        return "servicios"
    return "no_medido"


def _infer_floor(node_id: str, friendly_name: str = "") -> int | None:
    match = re.search(r"(?:td_a|piso\s*)([1-4])\b", _norm(f"{node_id} {friendly_name}"))
    return int(match.group(1)) if match else None


# ---------------------------------------------------------------------------
# Contratos de Plano Indexado y Excel Pegados (red_electrica.plano en main)
# ---------------------------------------------------------------------------


class PlanSectionContract(BaseModel):
    titulo: str = ""
    relevancia: str = "media"
    lectura: str = ""


class ExcelComparisonRowContract(BaseModel):
    tablero_origen: str | None = None
    destino: str = ""
    salida_plano: str | None = None
    kw_plano: float | None = None
    kw_memoria: float | None = None
    diferencia_pct: float | None = None
    estado: str = ""
    nota: str | None = None


class CalculationMemoryContract(BaseModel):
    guardado: str | None = None
    hojas: int = 0
    encabezado: Any = None
    advertencias: list[str] = Field(default_factory=list)
    resumen: dict[str, int] = Field(default_factory=dict)
    comparacion: list[ExcelComparisonRowContract] = Field(default_factory=list)
    tableros_con_detalle_de_circuitos: list[str] = Field(default_factory=list)


class PlanIndexContract(BaseModel):
    secciones: list[PlanSectionContract] = Field(default_factory=list)
    resumen_secciones: dict[str, int] = Field(default_factory=dict)
    resumen_objetos: dict[str, int] = Field(default_factory=dict)
    memoria_calculo: CalculationMemoryContract | None = None
    drawing_wins_rule: str = "Cuando la memoria de cálculo en Excel difiere del dibujo del plano, manda el dibujo."


# ---------------------------------------------------------------------------
# Contratos Persona 1 · Unifilar y puntos de medición
# ---------------------------------------------------------------------------


class TopologyMeterContract(BaseModel):
    meter_id: str
    name: str
    role: Literal["main_utility", "main_feeder", "submeter", "transfer", "generator"] = "submeter"
    dwg_code: str = ""
    tablero: str = ""
    csv_point: str | None = None
    node_id: str | None = None
    included_in_total: bool = False
    mapping_status: MappingStatus = "confirmed"
    ct_ratio: str | None = None
    voltage_nominal: int | None = None
    verification_note: str = ""


class UnmeteredLoadContract(BaseModel):
    name: str
    estimated_share_pct: float = 0.0
    mapping_status: MappingStatus = "unmetered"
    verification_note: str = ""


class TopologyValidationSummary(BaseModel):
    validated_at: str | None = None
    confirmed_count: int = 0
    doubtful_count: int = 0
    unconfirmed_count: int = 0
    unmetered_share_pct: float = 16.2


class TopologyNodeContract(BaseModel):
    # Campos existentes en docs/topology_map.json (conservados intactos)
    id: str
    tablero: str = ""
    punto_csv: str = ""
    friendly_name: str = ""
    area_negocio: str = ""
    parent_id: str | None = None
    level: str = "subcircuit"
    dwg_code: str = ""
    voltage_nominal: int | None = None
    device_class: str = ""
    electrician_check: str = ""

    # Extensiones congeladas de Persona 1 (opcionales con defaults seguros)
    area_id: AreaId = "no_medido"
    floor_number: int | None = None
    aliases: list[str] = Field(default_factory=list)
    meter_id: str | None = None
    included_in_total: bool = False
    mapping_status: MappingStatus = "confirmed"
    verification_note: str = ""
    dwg_evidence: str | None = None


class TopologyMapContract(BaseModel):
    site: dict[str, Any] = Field(default_factory=dict)
    nodes: list[TopologyNodeContract] = Field(default_factory=list)
    meters: list[TopologyMeterContract] = Field(default_factory=list)
    unmetered_loads: list[UnmeteredLoadContract] = Field(default_factory=list)
    validation_summary: TopologyValidationSummary = Field(default_factory=TopologyValidationSummary)
    plan_index: PlanIndexContract | None = None
    data_origin: DataOrigin = "real_analytics"


# ---------------------------------------------------------------------------
# Contratos Persona 2 · Comparativas, Causas, Anomalías y Proyecciones
# ---------------------------------------------------------------------------


class PeriodSnapshot(BaseModel):
    ym: str
    label: str
    total_bill_pen: float = 0.0
    total_usd: float = 0.0
    total_pen_raw: float = 0.0
    medidor_kwh: float = 0.0
    sum3_kwh: float = 0.0
    covered_pct: float = 0.0
    unmetered_pct: float = 0.0
    demanda_coincidente_kw: float = 0.0
    demanda_max_hp_kw: float = 0.0
    reactive_pen: float = 0.0
    pu_efectivo_hp_usd_mwh: float = 0.0
    pu_efectivo_hfp_usd_mwh: float = 0.0
    kwh_hfp_pen: float = 0.0
    kw_hp_pen: float = 0.0
    has_invoice: bool = True
    has_telemetry: bool = True


class CausalDriver(BaseModel):
    category: DriverCategory
    label: str
    impact_pen: float
    impact_pct_of_delta: float = 0.0
    direction: Literal["increase", "decrease", "neutral"] = "neutral"
    explanation: str
    evidence: str = ""
    confirmed: bool = True


class EquipmentDelta(BaseModel):
    circuit_id: str
    dwg_code: str = ""
    friendly_name: str
    tablero: str = ""
    area_id: AreaId = "no_medido"
    base_kwh: float = 0.0
    target_kwh: float = 0.0
    delta_kwh: float = 0.0
    delta_pct: float = 0.0
    delta_cost_pen: float = 0.0
    base_peak_kw: float = 0.0
    target_peak_kw: float = 0.0
    delta_peak_kw: float = 0.0
    base_night_kwh: float = 0.0
    target_night_kwh: float = 0.0
    night_delta_kwh: float = 0.0
    share_of_total_delta_pct: float = 0.0
    mapping_status: MappingStatus = "confirmed"
    explanation: str = ""
    electrician_check: str = ""


class PeriodComparisonContract(BaseModel):
    site_id: str
    base_ym: str
    target_ym: str
    base_label: str
    target_label: str
    exchange_rate: float = 3.75
    base: PeriodSnapshot
    target: PeriodSnapshot
    delta_bill_pen: float = 0.0
    delta_bill_pct: float = 0.0
    delta_kwh: float = 0.0
    delta_kwh_pct: float = 0.0
    delta_peak_kw: float = 0.0
    delta_reactive_pen: float = 0.0
    tariff_effect_pen: float = 0.0
    consumption_effect_pen: float = 0.0
    demand_effect_pen: float = 0.0
    reactive_effect_pen: float = 0.0
    residual_pen: float = 0.0
    primary_cause: str = ""
    drivers: list[CausalDriver] = Field(default_factory=list)
    equipment_deltas: list[EquipmentDelta] = Field(default_factory=list)
    confirmed_findings: list[str] = Field(default_factory=list)
    pending_confirmation: list[str] = Field(default_factory=list)
    data_available: bool = True
    missing_data_notice: str = ""
    data_origin: DataOrigin = "real_analytics"
    source: str = "Comparativa de recibos y telemetría"


class AnomalyRecordContract(BaseModel):
    anomaly_id: str
    ym: str
    occurred_at: str
    time_window: str = ""
    category: str
    severity: str = "ALTA"
    circuit_id: str = ""
    dwg_code: str = ""
    friendly_name: str
    tablero: str = ""
    area_id: AreaId = "no_medido"
    metric_value: float = 0.0
    metric_unit: str = "kW"
    baseline_value: float | None = None
    variation_pct: float | None = None
    est_impact_pen: float = 0.0
    wasted_kwh: float = 0.0
    title: str
    explanation: str
    recommended_action: str = ""
    mapping_status: MappingStatus = "confirmed"
    pending_confirmation: str = ""


class AnomalyReportContract(BaseModel):
    site_id: str
    ym: str
    total_count: int = 0
    anomalies: list[AnomalyRecordContract] = Field(default_factory=list)
    confirmed_summary: str = ""
    pending_confirmation: list[str] = Field(default_factory=list)
    peak_demand_hp: dict[str, Any] | None = None
    data_available: bool = True
    missing_data_notice: str = ""
    data_origin: DataOrigin = "real_analytics"
    source: str = "Auditoría de anomalías energéticas"


class ForecastObservedContrast(BaseModel):
    available: bool = False
    actual_ym: str | None = None
    actual_kwh: float | None = None
    actual_bill_pen: float | None = None
    error_kwh: float | None = None
    error_kwh_pct: float | None = None
    error_bill_pen: float | None = None
    error_bill_pct: float | None = None
    status: Literal["on_track", "above_forecast", "below_forecast", "pending"] = "pending"
    explanation: str = ""


class MonthForecastContract(BaseModel):
    site_id: str
    target_ym: str
    target_label: str
    cutoff_ym: str
    cutoff_label: str
    method: str
    projected_kwh: float
    projected_kwh_low: float
    projected_kwh_high: float
    projected_bill_pen: float
    projected_bill_low_pen: float
    projected_bill_high_pen: float
    projected_peak_kw: float = 0.0
    projected_savings_pen: float = 0.0
    optimized_bill_pen: float = 0.0
    assumptions: list[str] = Field(default_factory=list)
    risk_drivers: list[str] = Field(default_factory=list)
    observed_contrast: ForecastObservedContrast = Field(default_factory=ForecastObservedContrast)
    pending_confirmation: list[str] = Field(default_factory=list)
    data_available: bool = True
    missing_data_notice: str = ""
    data_origin: DataOrigin = "real_analytics"
    source: str = "Proyección mensual de demanda y facturación"


class MeasurementContractNodeSummary(BaseModel):
    id: str | None = None
    meter_id: str | None = None
    punto_csv: str | None = None
    friendly_name: str | None = None
    tablero: str | None = None
    role: str | None = None
    path: list[str] = Field(default_factory=list)
    aliases: list[str] = Field(default_factory=list)
    mapping_status: str = "unconfirmed"
    verification_note: str = ""


class MeasurementContractMeterSummary(BaseModel):
    meter_id: str | None = None
    element: str | None = None
    model: str | None = None
    ct: str | None = None
    main_breaker: str | None = None
    in_plan: bool = False
    has_telemetry: bool = False


class MeasurementContractBoardSummary(BaseModel):
    board: str
    energy_kwh: float = 0.0
    measured_outputs_kwh: float = 0.0
    unmetered_kwh: float = 0.0
    unmetered_pct: float | None = None
    outputs_without_meter: list[str] = Field(default_factory=list)
    status: str = "parcial"


class MeasurementContractSummary(BaseModel):
    present: bool = False
    version: int | None = None
    source: str = ""
    period: str | None = None
    site_total_kwh: float | None = None
    measured_points: list[str] = Field(default_factory=list)
    missing_points: list[str] = Field(default_factory=list)
    confirmed_points: list[str] = Field(default_factory=list)
    doubtful_points: list[str] = Field(default_factory=list)
    unconfirmed_points: list[str] = Field(default_factory=list)
    point_statuses: dict[str, str] = Field(default_factory=dict)
    aliases_by_point: dict[str, list[str]] = Field(default_factory=dict)
    nodes: list[MeasurementContractNodeSummary] = Field(default_factory=list)
    meters: list[MeasurementContractMeterSummary] = Field(default_factory=list)
    unmetered_boards: list[MeasurementContractBoardSummary] = Field(default_factory=list)
    outputs_without_meter: list[str] = Field(default_factory=list)
    inconsistent_boards: list[str] = Field(default_factory=list)
    validation_summary: dict[str, Any] = Field(default_factory=dict)
    covered_pct: float | None = None
    unmetered_pct: float | None = None
    unmetered_kwh: float | None = None
    has_energy_readings: bool = False
    has_gaps: bool = False
    missing_data_notice: str = ""
    warnings: list[str] = Field(default_factory=list)


def _point_label(item: Any) -> str:
    if isinstance(item, str):
        return item.strip()
    if isinstance(item, dict):
        return str(
            item.get("name")
            or item.get("nombre")
            or item.get("friendly_name")
            or item.get("punto_csv")
            or item.get("punto")
            or item.get("point")
            or item.get("element")
            or item.get("codigo")
            or item.get("code")
            or item.get("meter_id")
            or item.get("id")
            or ""
        ).strip()
    return str(item or "").strip()


def _first_float(raw: dict[str, Any], *keys: str) -> float | None:
    for key in keys:
        val = raw.get(key)
        if isinstance(val, (int, float)):
            return float(val)
    return None


def get_measurement_contract(dashboard: dict[str, Any] | None) -> MeasurementContractSummary | None:
    """Lee `dashboard['agent_data']['contrato_medicion']` (alias, estado de puntos y energía sin medir)."""
    if not isinstance(dashboard, dict):
        return None
    raw = (dashboard.get("agent_data") or {}).get("contrato_medicion")
    if not isinstance(raw, dict) or not raw:
        return None

    nodes: list[MeasurementContractNodeSummary] = []
    confirmed_points: list[str] = []
    doubtful_points: list[str] = []
    unconfirmed_points: list[str] = []
    point_statuses: dict[str, str] = {}
    aliases_by_point: dict[str, list[str]] = {}
    doubtful_notes: list[str] = []

    for item in raw.get("nodes") or []:
        if not isinstance(item, dict):
            continue
        node = MeasurementContractNodeSummary(
            id=str(item["id"]) if item.get("id") is not None else None,
            meter_id=str(item["meter_id"]) if item.get("meter_id") is not None else None,
            punto_csv=str(item["punto_csv"]) if item.get("punto_csv") is not None else None,
            friendly_name=str(item["friendly_name"]) if item.get("friendly_name") is not None else None,
            tablero=str(item["tablero"]) if item.get("tablero") is not None else None,
            role=str(item["role"]) if item.get("role") is not None else None,
            path=[str(p) for p in (item.get("path") or []) if p],
            aliases=[str(a).strip() for a in (item.get("aliases") or []) if str(a).strip()],
            mapping_status=str(item.get("mapping_status") or "unconfirmed"),
            verification_note=str(item.get("verification_note") or ""),
        )
        nodes.append(node)
        lbl = node.friendly_name or node.punto_csv or node.meter_id or node.id or ""
        key = node.meter_id or lbl or node.id or ""
        if key:
            point_statuses[key] = node.mapping_status
            if node.aliases:
                aliases_by_point[key] = list(node.aliases)
        if lbl:
            if node.mapping_status == "confirmed":
                confirmed_points.append(lbl)
            elif node.mapping_status == "doubtful":
                doubtful_points.append(lbl)
                if node.verification_note:
                    doubtful_notes.append(f"{lbl}: {node.verification_note}")
            else:
                unconfirmed_points.append(lbl)

    meters: list[MeasurementContractMeterSummary] = []
    meters_without_telemetry: list[str] = []
    for item in raw.get("meters") or []:
        if not isinstance(item, dict):
            continue
        if "in_plan" in item or "has_telemetry" in item or "element" in item:
            meter = MeasurementContractMeterSummary(
                meter_id=str(item["meter_id"]) if item.get("meter_id") is not None else None,
                element=str(item["element"]) if item.get("element") is not None else None,
                model=str(item["model"]) if item.get("model") is not None else None,
                ct=str(item["ct"]) if item.get("ct") is not None else None,
                main_breaker=str(item["main_breaker"]) if item.get("main_breaker") is not None else None,
                in_plan=bool(item.get("in_plan")),
                has_telemetry=bool(item.get("has_telemetry")),
            )
            meters.append(meter)
            if meter.in_plan and not meter.has_telemetry:
                m_lbl = meter.element or meter.meter_id or ""
                if m_lbl:
                    meters_without_telemetry.append(m_lbl)

    measured_raw = (
        raw.get("puntos_medidos")
        or raw.get("measured_points")
        or raw.get("puntos")
        or ([] if (nodes or meters) else raw.get("meters"))
        or []
    )
    missing_raw = (
        raw.get("puntos_faltantes")
        or raw.get("missing_points")
        or raw.get("sin_medicion")
        or raw.get("unmetered_points")
        or raw.get("faltantes")
        or []
    )
    measured = [lbl for lbl in (_point_label(x) for x in measured_raw) if lbl]
    if not measured and nodes:
        measured = list(
            dict.fromkeys(
                lbl
                for lbl in (n.friendly_name or n.punto_csv or n.meter_id or n.id or "" for n in nodes)
                if lbl
            )
        )
    elif not measured and meters:
        measured = list(
            dict.fromkeys(
                lbl
                for lbl in ((m.element or m.meter_id or "") for m in meters if m.has_telemetry)
                if lbl
            )
        )

    missing = list(
        dict.fromkeys(
            [lbl for lbl in (_point_label(x) for x in missing_raw) if lbl] + meters_without_telemetry
        )
    )

    val_sum = raw.get("validation_summary") if isinstance(raw.get("validation_summary"), dict) else {}
    raw_ul = raw.get("unmetered_loads")
    unmetered_boards: list[MeasurementContractBoardSummary] = []
    outputs_without_meter: list[str] = []
    inconsistent_boards: list[str] = []
    period: str | None = str(val_sum["period"]) if val_sum.get("period") else None
    site_total_kwh: float | None = None
    ul_pct: float | None = None
    ul_kwh: float | None = None

    if isinstance(raw_ul, dict):
        if raw_ul.get("period"):
            period = str(raw_ul["period"])
        site_total_kwh = _first_float(raw_ul, "site_total_kwh")
        ul_pct = _first_float(raw_ul, "unmetered_pct")
        ul_kwh = _first_float(raw_ul, "unmetered_kwh")
        for b in raw_ul.get("boards") or []:
            if not isinstance(b, dict):
                continue
            board_name = str(b.get("board") or "").strip()
            if not board_name:
                continue
            outs = [str(o).strip() for o in (b.get("outputs_without_meter") or []) if str(o).strip()]
            status = str(b.get("status") or "parcial")
            board_item = MeasurementContractBoardSummary(
                board=board_name,
                energy_kwh=float(b.get("energy_kwh") or 0.0),
                measured_outputs_kwh=float(b.get("measured_outputs_kwh") or 0.0),
                unmetered_kwh=float(b.get("unmetered_kwh") or 0.0),
                unmetered_pct=_first_float(b, "unmetered_pct"),
                outputs_without_meter=outs,
                status=status,
            )
            unmetered_boards.append(board_item)
            outputs_without_meter.extend(outs)
            if status == "inconsistente":
                inconsistent_boards.append(board_name)

    outputs_without_meter = list(dict.fromkeys(outputs_without_meter))
    inconsistent_boards = list(dict.fromkeys(inconsistent_boards))

    covered_pct = _first_float(raw, "cobertura_pct", "covered_pct", "coverage_pct")
    unmetered_pct = _first_float(raw, "energia_sin_medir_pct", "unmetered_pct", "sin_medir_pct", "unmetered_share_pct")
    if unmetered_pct is None:
        unmetered_pct = ul_pct if ul_pct is not None else _first_float(val_sum, "unmetered_pct")
    unmetered_kwh = _first_float(raw, "energia_sin_medir_kwh", "unmetered_kwh", "sin_medir_kwh")
    if unmetered_kwh is None:
        unmetered_kwh = ul_kwh

    has_energy_readings = (
        any(v is not None for v in (covered_pct, unmetered_pct, unmetered_kwh, site_total_kwh))
        or bool(unmetered_boards)
    )

    if unmetered_pct is None and covered_pct is not None:
        unmetered_pct = round(max(0.0, 100.0 - covered_pct), 1)
    if covered_pct is None and unmetered_pct is not None:
        covered_pct = round(max(0.0, 100.0 - unmetered_pct), 1)

    warnings: list[str] = []
    for key in ("advertencias", "warnings", "notas", "observaciones"):
        val = raw.get(key)
        if isinstance(val, list):
            warnings.extend(str(w).strip() for w in val if str(w).strip())
        elif isinstance(val, str) and val.strip():
            warnings.append(val.strip())

    missing_notices: list[str] = []
    if not nodes and not measured and not meters and not missing:
        msg = "No hay puntos de medición ni medidores registrados en el contrato de medición."
        missing_notices.append(msg)
        warnings.append(msg)

    if doubtful_points:
        detail = f" ({doubtful_notes[0]})" if doubtful_notes else ""
        warnings.append(
            f"Puntos con mapeo dudoso en el unifilar ({len(doubtful_points)}): {', '.join(doubtful_points[:5])}{detail}."
        )
    if unconfirmed_points:
        warnings.append(
            f"Puntos sin confirmar en el unifilar ({len(unconfirmed_points)}): {', '.join(unconfirmed_points[:5])}."
        )
    if inconsistent_boards:
        warnings.append(
            f"Balance inconsistente en tablero(s) {', '.join(inconsistent_boards)}: sus salidas medidas superan al medidor del tablero."
        )
    if outputs_without_meter:
        warnings.append(
            f"Salidas sin medición propia en el unifilar ({len(outputs_without_meter)}): {', '.join(outputs_without_meter[:6])}."
        )
    if missing:
        warnings.append(
            f"Faltan puntos medidos en el contrato de medición ({len(missing)}): {', '.join(missing[:6])}."
        )
    if (unmetered_pct is not None and unmetered_pct > 0) or (unmetered_kwh is not None and unmetered_kwh > 0):
        parts = []
        if unmetered_kwh is not None and unmetered_kwh > 0:
            parts.append(f"{unmetered_kwh:,.1f} kWh")
        if unmetered_pct is not None and unmetered_pct > 0:
            parts.append(f"{unmetered_pct:.1f}%")
        warnings.append(
            f"Existe energía sin medir respecto al medidor principal ({' / '.join(parts)})."
        )
    if not has_energy_readings:
        msg = "Faltan lecturas de energía disponibles para calcular el balance y la energía sin medir."
        missing_notices.append(msg)
        warnings.append(msg)

    dedup_warnings = list(dict.fromkeys(warnings))
    missing_data_notice = " ".join(dict.fromkeys(missing_notices))
    has_gaps = bool(
        missing
        or doubtful_points
        or unconfirmed_points
        or inconsistent_boards
        or outputs_without_meter
        or not has_energy_readings
        or (unmetered_pct is not None and unmetered_pct > 0)
        or (unmetered_kwh is not None and unmetered_kwh > 0)
        or raw.get("has_gaps")
        or raw.get("incompleto")
    )
    return MeasurementContractSummary(
        present=True,
        version=int(raw["version"]) if isinstance(raw.get("version"), int) else None,
        source=str(raw.get("source") or ""),
        period=period,
        site_total_kwh=site_total_kwh,
        measured_points=measured,
        missing_points=missing,
        confirmed_points=list(dict.fromkeys(confirmed_points)),
        doubtful_points=list(dict.fromkeys(doubtful_points)),
        unconfirmed_points=list(dict.fromkeys(unconfirmed_points)),
        point_statuses=point_statuses,
        aliases_by_point=aliases_by_point,
        nodes=nodes,
        meters=meters,
        unmetered_boards=unmetered_boards,
        outputs_without_meter=outputs_without_meter,
        inconsistent_boards=inconsistent_boards,
        validation_summary=dict(val_sum),
        covered_pct=covered_pct,
        unmetered_pct=unmetered_pct,
        unmetered_kwh=unmetered_kwh,
        has_energy_readings=has_energy_readings,
        has_gaps=has_gaps,
        missing_data_notice=missing_data_notice,
        warnings=dedup_warnings,
    )


# ---------------------------------------------------------------------------
# Carga y resolución de Plano Indexado y Topología (Persona 1)
# ---------------------------------------------------------------------------


def get_plan_index_contract(dashboard: dict[str, Any] | None) -> PlanIndexContract | None:
    """Extrae de forma segura el bloque `red_electrica.plano` (secciones + Excel pegados)."""
    if not isinstance(dashboard, dict):
        return None
    network = (dashboard.get("agent_data") or {}).get("red_electrica")
    if not isinstance(network, dict):
        return None
    raw_plan = network.get("plano")
    if not isinstance(raw_plan, dict):
        return None

    sections = [
        PlanSectionContract(
            titulo=str(item.get("titulo") or ""),
            relevancia=str(item.get("relevancia") or "media"),
            lectura=str(item.get("lectura") or ""),
        )
        for item in (raw_plan.get("secciones") or [])
        if isinstance(item, dict)
    ]
    raw_mem = raw_plan.get("memoria_calculo")
    memory_contract: CalculationMemoryContract | None = None
    if isinstance(raw_mem, dict):
        comp_rows = [
            ExcelComparisonRowContract(
                tablero_origen=item.get("tablero_origen"),
                destino=str(item.get("destino") or ""),
                salida_plano=item.get("salida_plano"),
                kw_plano=item.get("kw_plano"),
                kw_memoria=item.get("kw_memoria"),
                diferencia_pct=item.get("diferencia_pct"),
                estado=str(item.get("estado") or ""),
                nota=item.get("nota"),
            )
            for item in (raw_mem.get("comparacion") or [])
            if isinstance(item, dict)
        ]
        memory_contract = CalculationMemoryContract(
            guardado=str(raw_mem.get("guardado")) if raw_mem.get("guardado") is not None else None,
            hojas=int(raw_mem.get("hojas") or 0),
            encabezado=raw_mem.get("encabezado"),
            advertencias=[str(w) for w in (raw_mem.get("advertencias") or []) if w],
            resumen={str(k): int(v) for k, v in (raw_mem.get("resumen") or {}).items()},
            comparacion=comp_rows,
            tableros_con_detalle_de_circuitos=[
                str(t) for t in (raw_mem.get("tableros_con_detalle_de_circuitos") or []) if t
            ],
        )

    return PlanIndexContract(
        secciones=sections,
        resumen_secciones={str(k): int(v) for k, v in (raw_plan.get("resumen_secciones") or {}).items()},
        resumen_objetos={str(k): int(v) for k, v in (raw_plan.get("resumen_objetos") or {}).items()},
        memoria_calculo=memory_contract,
    )


def _read_topology_json() -> dict[str, Any]:
    candidates = [
        settings.docs_dir / "topology_map.json",
        Path(__file__).resolve().parents[3] / "docs" / "topology_map.json",
    ]
    for path in candidates:
        if path.is_file():
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except Exception as exc:
                logger.warning("No se pudo leer %s: %s", path, exc)
    return {}


def _build_default_meters(nodes: list[TopologyNodeContract], site: dict[str, Any]) -> list[TopologyMeterContract]:
    meters = [
        TopologyMeterContract(
            meter_id="MTR_UTILITY_MAIN",
            name=f"Medidor principal {site.get('utility') or 'distribuidora'}",
            role="main_utility",
            dwg_code=str(site.get("supply_id") or "MEDIDOR-PRINCIPAL"),
            tablero="Acometida principal",
            csv_point=None,
            node_id=None,
            included_in_total=True,
            mapping_status="confirmed",
            verification_note="Referencia oficial del recibo mensual (100% de la sede).",
        )
    ]
    for node in nodes:
        role: Literal["main_utility", "main_feeder", "submeter", "transfer", "generator"]
        if node.level == "feeder":
            role = "main_feeder"
        elif node.level == "overlap":
            role = "generator" if "emergen" in _norm(node.id) else "transfer"
        else:
            role = "submeter"
        meters.append(
            TopologyMeterContract(
                meter_id=node.meter_id or f"MTR_{node.id.upper()}",
                name=node.friendly_name or node.punto_csv or node.id,
                role=role,
                dwg_code=node.dwg_code,
                tablero=node.tablero,
                csv_point=node.punto_csv or None,
                node_id=node.id,
                included_in_total=node.included_in_total,
                mapping_status=node.mapping_status,
                voltage_nominal=node.voltage_nominal,
                verification_note=node.verification_note or node.electrician_check,
            )
        )
    return meters


def _merge_contrato_medicion_nodes(
    raw_nodes: list[dict[str, Any]],
    mc: MeasurementContractSummary | None,
) -> list[dict[str, Any]]:
    """Enriquece nodos existentes con alias/estado de `contrato_medicion` y agrega puntos faltantes."""
    if mc is None or not mc.nodes:
        return raw_nodes

    by_id: dict[str, int] = {}
    by_compact: dict[str, int] = {}
    for idx, node in enumerate(raw_nodes):
        for cand in (node.get("id"), node.get("meter_id"), node.get("dwg_code"), node.get("punto_csv")):
            s = str(cand or "").strip()
            if s:
                by_id.setdefault(s, idx)
                comp = _compact_code(s)
                if comp:
                    by_compact.setdefault(comp, idx)

    for mc_node in mc.nodes:
        match_idx: int | None = None
        for cand in (mc_node.meter_id, mc_node.id, mc_node.punto_csv):
            s = str(cand or "").strip()
            if not s:
                continue
            if s in by_id:
                match_idx = by_id[s]
                break
            comp = _compact_code(s)
            if comp and comp in by_compact:
                match_idx = by_compact[comp]
                break

        if match_idx is not None:
            target = raw_nodes[match_idx]
            merged_aliases = list(
                dict.fromkeys([*(target.get("aliases") or []), *mc_node.aliases])
            )
            if merged_aliases:
                target["aliases"] = merged_aliases
            target["mapping_status"] = mc_node.mapping_status
            if mc_node.verification_note:
                prev_note = str(target.get("verification_note") or "").strip()
                target["verification_note"] = (
                    f"{prev_note} {mc_node.verification_note}".strip()
                    if prev_note and mc_node.verification_note not in prev_note
                    else mc_node.verification_note
                )
            if mc_node.tablero and not target.get("tablero"):
                target["tablero"] = mc_node.tablero
            if mc_node.meter_id and not target.get("meter_id"):
                target["meter_id"] = mc_node.meter_id
            if mc_node.punto_csv and not target.get("punto_csv"):
                target["punto_csv"] = mc_node.punto_csv
            if mc_node.role == "principal":
                target["included_in_total"] = True
        else:
            nid = mc_node.meter_id or mc_node.id or mc_node.punto_csv or ""
            if not nid:
                continue
            is_feeder = mc_node.role in {"principal", "general de emergencia", "transferencia"}
            raw_nodes.append(
                {
                    "id": nid,
                    "meter_id": mc_node.meter_id,
                    "tablero": mc_node.tablero or "",
                    "punto_csv": mc_node.punto_csv or nid,
                    "friendly_name": mc_node.friendly_name or mc_node.punto_csv or nid,
                    "area_negocio": mc_node.role or "",
                    "level": "feeder" if is_feeder else "subcircuit",
                    "dwg_code": mc_node.tablero or mc_node.punto_csv or nid,
                    "aliases": list(mc_node.aliases),
                    "included_in_total": mc_node.role == "principal",
                    "mapping_status": mc_node.mapping_status,
                    "verification_note": mc_node.verification_note,
                    "area_id": _infer_area_id(
                        nid,
                        f"{mc_node.friendly_name or ''} {' '.join(mc_node.aliases)}",
                        mc_node.tablero or "",
                    ),
                }
            )
    return raw_nodes


def get_topology_contract(dashboard: dict[str, Any] | None = None) -> TopologyMapContract:
    """Construye el contrato validado de topología combinando `topology_map.json`, catálogo, `pareto_circuits`, plano indexado y `contrato_medicion`."""
    raw = _read_topology_json()
    site_meta = dict(raw.get("site") or (dashboard or {}).get("site") or {})
    raw_nodes = list(raw.get("nodes") or [])
    has_file_nodes = bool(raw_nodes)
    plan_index = get_plan_index_contract(dashboard)
    mc = get_measurement_contract(dashboard)
    site_id = (dashboard or {}).get("site_id")

    # Índice rápido de comparaciones Excel pegadas (para anotar discrepancias y orígenes sugeridos)
    excel_by_code: dict[str, ExcelComparisonRowContract] = {}
    if plan_index and plan_index.memoria_calculo:
        for row in plan_index.memoria_calculo.comparacion:
            key = _compact_code(row.destino)
            if key:
                excel_by_code[key] = row

    # Incorpora catálogo del sitio propietario si no coincide con Salaverry o trae equipos propios
    catalog = ((dashboard or {}).get("agent_data") or {}).get("catalog") or []
    existing_ids = {str(n.get("id")) for n in raw_nodes}
    if catalog and (not raw_nodes or site_id not in (None, "", "salaverry")):
        if site_id not in (None, "", "salaverry"):
            raw_nodes = []
            existing_ids = set()
        for item in catalog:
            code = str(item.get("normalized_code") or item.get("circuit_id") or "")
            if not code or code in existing_ids:
                continue
            raw_nodes.append(
                {
                    "id": code,
                    "tablero": item.get("board") or item.get("tablero") or "",
                    "punto_csv": item.get("raw_code") or code,
                    "friendly_name": item.get("friendly_name") or code,
                    "area_negocio": item.get("area_label") or item.get("area_id") or "",
                    "parent_id": item.get("parent_code"),
                    "level": "subcircuit" if item.get("parent_code") else "feeder",
                    "dwg_code": item.get("raw_code") or code,
                    "area_id": item.get("area_id") or _infer_area_id(code),
                    "floor_number": item.get("floor_number"),
                }
            )
            existing_ids.add(code)

    # Fallback sobre `pareto_circuits` cuando `docs/topology_map.json` no está presente
    if not has_file_nodes:
        for item in (dashboard or {}).get("pareto_circuits") or []:
            cid = str(item.get("circuit_id") or "")
            if not cid or cid in existing_ids:
                continue
            raw_nodes.append(
                {
                    "id": cid,
                    "tablero": item.get("tablero") or item.get("parent_id") or "",
                    "punto_csv": item.get("punto_csv") or item.get("dwg_code") or cid,
                    "friendly_name": item.get("friendly_name") or cid,
                    "area_negocio": item.get("area_negocio") or "",
                    "parent_id": item.get("parent_id"),
                    "level": item.get("level") or "subcircuit",
                    "dwg_code": item.get("dwg_code") or cid,
                    "electrician_check": item.get("electrician_check") or "",
                    "area_id": item.get("area_id") or _infer_area_id(
                        cid, str(item.get("area_negocio") or ""), str(item.get("friendly_name") or "")
                    ),
                }
            )
            existing_ids.add(cid)

        # Completar nodos estándar de Salaverry solo en modo mock o cuando site_id es explícitamente salaverry
        if site_id == "salaverry" or (use_mock_analytics() and site_id in (None, "")):
            for item in _FALLBACK_SALAVERRY_NODES:
                cid = str(item["id"])
                if cid not in existing_ids:
                    raw_nodes.append(dict(item))
                    existing_ids.add(cid)

    if not has_file_nodes:
        raw_nodes = _merge_contrato_medicion_nodes(raw_nodes, mc)

    nodes: list[TopologyNodeContract] = []
    for item in raw_nodes:
        nid = str(item.get("id") or "")
        dwg_code = str(item.get("dwg_code") or nid)
        area_id = item.get("area_id")
        if area_id not in ("climatizacion", "iluminacion", "ventilacion", "servicios", "no_medido"):
            area_id = _infer_area_id(nid, str(item.get("area_negocio") or ""), str(item.get("tablero") or ""))
        floor_num = item.get("floor_number")
        if floor_num is None:
            floor_num = _infer_floor(nid, str(item.get("friendly_name") or ""))
        aliases = list(
            dict.fromkeys(
                [
                    *(item.get("aliases") or []),
                    *_DEFAULT_ALIASES.get(nid, ()),
                    dwg_code,
                    str(item.get("punto_csv") or ""),
                    str(item.get("friendly_name") or ""),
                    nid,
                ]
            )
        )
        aliases = [a for a in aliases if a and a.strip()]
        included_in_total = bool(
            item["included_in_total"] if "included_in_total" in item else item.get("level") == "feeder"
        )
        mapping_status: MappingStatus = item.get("mapping_status") or (
            "unconfirmed" if item.get("level") == "overlap" and "emergen" in _norm(nid) else "confirmed"
        )
        verification_note = str(item.get("verification_note") or "")

        excel_match = excel_by_code.get(_compact_code(dwg_code)) or excel_by_code.get(_compact_code(nid))
        if excel_match:
            if excel_match.estado == "origen sugerido":
                if "mapping_status" not in item:
                    mapping_status = "unconfirmed"
                extra = (
                    f"La memoria Excel pegada en el plano sugiere origen en {excel_match.tablero_origen or 'tablero no dibujado'}"
                    + (f" ({excel_match.kw_memoria:g} kW)" if excel_match.kw_memoria is not None else "")
                    + "; pendiente por confirmar contra el dibujo."
                )
                verification_note = f"{verification_note} {extra}".strip() if verification_note else extra
            elif excel_match.estado == "difiere" and excel_match.kw_plano is not None and excel_match.kw_memoria is not None:
                extra = (
                    f"Discrepancia con memoria Excel: dibujo {excel_match.kw_plano:g} kW vs. Excel {excel_match.kw_memoria:g} kW "
                    "(manda el dibujo)."
                )
                verification_note = f"{verification_note} {extra}".strip() if verification_note else extra

        nodes.append(
            TopologyNodeContract(
                id=nid,
                tablero=str(item.get("tablero") or ""),
                punto_csv=str(item.get("punto_csv") or ""),
                friendly_name=str(item.get("friendly_name") or nid),
                area_negocio=str(item.get("area_negocio") or ""),
                parent_id=item.get("parent_id"),
                level=str(item.get("level") or "subcircuit"),
                dwg_code=dwg_code,
                voltage_nominal=item.get("voltage_nominal"),
                device_class=str(item.get("device_class") or ""),
                electrician_check=str(item.get("electrician_check") or ""),
                area_id=area_id,
                floor_number=floor_num,
                aliases=aliases,
                meter_id=item.get("meter_id"),
                included_in_total=included_in_total,
                mapping_status=mapping_status,
                verification_note=verification_note,
                dwg_evidence=item.get("dwg_evidence"),
            )
        )

    meters_raw = raw.get("meters")
    if meters_raw:
        meters = [TopologyMeterContract.model_validate(m) for m in meters_raw]
    elif mc is not None and mc.meters:
        node_by_meter = {n.meter_id or n.id: n for n in nodes}
        meters = []
        for m in mc.meters:
            matched_node = node_by_meter.get(m.meter_id or "")
            m_status: MappingStatus = (
                matched_node.mapping_status
                if matched_node
                else ("confirmed" if m.has_telemetry else "unconfirmed")
            )
            note_parts = []
            if m.model:
                note_parts.append(m.model)
            if not m.has_telemetry:
                note_parts.append("Medidor dibujado en el plano sin telemetría vinculada.")
            elif not m.in_plan:
                note_parts.append("Punto de telemetría sin medidor dibujado en el plano.")
            meters.append(
                TopologyMeterContract(
                    meter_id=m.meter_id or f"MTR_{(m.element or 'UNIFILAR').upper()}",
                    name=matched_node.friendly_name if matched_node else (m.element or m.meter_id or "Medidor"),
                    role="main_feeder" if (matched_node and matched_node.level == "feeder") else "submeter",
                    dwg_code=m.element or "",
                    tablero=m.element or "",
                    csv_point=matched_node.punto_csv if matched_node else None,
                    node_id=matched_node.id if matched_node else None,
                    included_in_total=matched_node.included_in_total if matched_node else False,
                    mapping_status=m_status,
                    ct_ratio=m.ct,
                    verification_note="; ".join(note_parts) or (matched_node.verification_note if matched_node else ""),
                )
            )
    else:
        meters = _build_default_meters(nodes, site_meta)

    unmetered_raw = raw.get("unmetered_loads")
    if unmetered_raw:
        unmetered_loads = [UnmeteredLoadContract.model_validate(u) for u in unmetered_raw]
    elif mc is not None:
        unmetered_loads = [
            UnmeteredLoadContract(
                name=f"Punto sin medición: {pt}",
                estimated_share_pct=0.0,
                mapping_status="unmetered",
                verification_note="Reportado como punto faltante en contrato_medicion.",
            )
            for pt in mc.missing_points
        ]
        for board in mc.unmetered_boards:
            if board.outputs_without_meter or board.unmetered_kwh > 0 or board.status == "inconsistente":
                detail_parts = []
                if board.outputs_without_meter:
                    detail_parts.append(f"Salidas sin medición: {', '.join(board.outputs_without_meter)}")
                if board.status == "inconsistente":
                    detail_parts.append("Inconsistente: salidas medidas superan al tablero")
                unmetered_loads.append(
                    UnmeteredLoadContract(
                        name=f"Tablero {board.board} ({board.status})",
                        estimated_share_pct=round(board.unmetered_pct or 0.0, 1),
                        mapping_status="doubtful" if board.status == "inconsistente" else "unmetered",
                        verification_note="; ".join(detail_parts) or "Balance parcial según contrato_medicion.",
                    )
                )
        if mc.unmetered_pct and mc.unmetered_pct > 0:
            unmetered_loads.append(
                UnmeteredLoadContract(
                    name="Energía sin medir respecto al medidor principal",
                    estimated_share_pct=round(mc.unmetered_pct, 1),
                    mapping_status="unmetered",
                    verification_note="; ".join(mc.warnings) if mc.warnings else "Diferencia según contrato_medicion.",
                )
            )
    elif use_mock_analytics() or site_id == "salaverry":
        unmetered_loads = [
            UnmeteredLoadContract(
                name="Cargas auxiliares sin submedidor (ascensores y pérdidas TR-1/TR-2)",
                estimated_share_pct=16.2,
                mapping_status="unmetered",
                verification_note=str(site_meta.get("unmetered_share_note") or "Diferencia frente al medidor principal."),
            )
        ]
    else:
        unmetered_loads = []

    val_raw = raw.get("validation_summary")
    if val_raw:
        validation_summary = TopologyValidationSummary.model_validate(val_raw)
    else:
        if mc is not None and mc.unmetered_pct is not None:
            default_unmetered = round(mc.unmetered_pct, 1)
        elif mc is not None and not mc.has_energy_readings and not use_mock_analytics():
            default_unmetered = 0.0
        else:
            default_unmetered = 16.2 if (use_mock_analytics() or site_id == "salaverry") else 0.0
        mc_vs = mc.validation_summary if mc is not None else {}
        validation_summary = TopologyValidationSummary(
            confirmed_count=int(mc_vs["confirmed"]) if "confirmed" in mc_vs else sum(1 for n in nodes if n.mapping_status == "confirmed"),
            doubtful_count=int(mc_vs["doubtful"]) if "doubtful" in mc_vs else sum(1 for n in nodes if n.mapping_status == "doubtful"),
            unconfirmed_count=int(mc_vs["unconfirmed"]) if "unconfirmed" in mc_vs else sum(1 for n in nodes if n.mapping_status == "unconfirmed"),
            unmetered_share_pct=default_unmetered,
        )

    has_real_mc = bool(
        mc is not None and (mc.nodes or mc.meters or mc.missing_points or mc.has_energy_readings)
    )
    origin: DataOrigin = (
        "real_analytics"
        if (raw.get("meters") or raw.get("validation_summary") or plan_index is not None or has_real_mc)
        else "derived_dashboard"
    )
    if use_mock_analytics() and not has_file_nodes and plan_index is None and not has_real_mc:
        origin = "mock_contract"
    elif not use_mock_analytics() and not nodes and not meters_raw and plan_index is None and not has_real_mc:
        origin = "insufficient_data"

    return TopologyMapContract(
        site=site_meta,
        nodes=nodes,
        meters=meters,
        unmetered_loads=unmetered_loads,
        validation_summary=validation_summary,
        plan_index=plan_index,
        data_origin=origin,
    )


def resolve_topology_entities(
    text: str,
    topology: TopologyMapContract | None = None,
    *,
    dashboard: dict[str, Any] | None = None,
) -> list[TopologyNodeContract]:
    """Encuentra equipos/circuitos/tableros mencionados usando sinónimos, códigos DWG y lenguaje natural.

    Nota alineada a main: «panel» se refiere al panel de ZEIA, no a un tablero eléctrico.
    """
    topo = topology or get_topology_contract(dashboard)
    query_norm = _norm(text)
    if not query_norm:
        return []
    # Evitar que "en el panel" / "panel de zeia" se confunda con alias parciales
    cleaned_query = re.sub(r"\b(?:en\s+el\s+|por\s+el\s+|del\s+)?panel(?:\s+de\s+zeia)?\b", " ", query_norm).strip()
    if not cleaned_query:
        return []
    cleaned_query_spaced = re.sub(r"[_-]+", " ", cleaned_query)
    cleaned_query_spaced = re.sub(r"\s+", " ", cleaned_query_spaced).strip()

    scored: list[tuple[int, TopologyNodeContract]] = []
    for node in topo.nodes:
        best = 0
        candidates = [
            (node.id, 100),
            (node.dwg_code, 98),
            (node.punto_csv, 90),
            (node.friendly_name, 88),
            *((alias, 84) for alias in node.aliases),
            *((alias, 84) for alias in _DEFAULT_ALIASES.get(node.id, ())),
            (node.tablero, 60),
        ]
        for raw_candidate, weight in candidates:
            cand = _norm(raw_candidate)
            if len(cand) < 3 or cand == "panel":
                continue
            cand_spaced = re.sub(r"\s+", " ", re.sub(r"[_-]+", " ", cand)).strip()
            if re.search(rf"(?<![a-z0-9]){re.escape(cand)}(?![a-z0-9])", cleaned_query) or (
                len(cand_spaced) >= 3
                and re.search(rf"(?<![a-z0-9]){re.escape(cand_spaced)}(?![a-z0-9])", cleaned_query_spaced)
            ):
                best = max(best, weight + min(len(cand), 20))
        if best > 0:
            scored.append((best, node))

    scored.sort(key=lambda pair: (-pair[0], 0 if pair[1].level == "subcircuit" else 1))
    seen: set[str] = set()
    result: list[TopologyNodeContract] = []
    for _, node in scored:
        if node.id not in seen:
            seen.add(node.id)
            result.append(node)
    return result


# ---------------------------------------------------------------------------
# Fixtures Mock realistas de Salaverry (USE_MOCK_ANALYTICS=true o fallback)
# ---------------------------------------------------------------------------


def _mock_salaverry_snapshots(tc: float) -> dict[str, PeriodSnapshot]:
    return {
        "2026-04": PeriodSnapshot(
            ym="2026-04",
            label="Abr 2026",
            total_bill_pen=94180.0,
            total_usd=20640.0,
            total_pen_raw=16780.0,
            medidor_kwh=165200.0,
            sum3_kwh=138438.0,
            covered_pct=83.8,
            unmetered_pct=16.2,
            demanda_coincidente_kw=548.0,
            demanda_max_hp_kw=560.0,
            reactive_pen=2320.0,
            pu_efectivo_hp_usd_mwh=57.8,
            pu_efectivo_hfp_usd_mwh=48.6,
            kwh_hfp_pen=0.281,
            kw_hp_pen=53.9,
        ),
        "2026-05": PeriodSnapshot(
            ym="2026-05",
            label="May 2026",
            total_bill_pen=round(21100.0 * tc + 17295.0, 2),
            total_usd=21100.0,
            total_pen_raw=17295.0,
            medidor_kwh=168500.0,
            sum3_kwh=141203.0,
            covered_pct=83.8,
            unmetered_pct=16.2,
            demanda_coincidente_kw=562.0,
            demanda_max_hp_kw=574.0,
            reactive_pen=2480.0,
            pu_efectivo_hp_usd_mwh=58.4,
            pu_efectivo_hfp_usd_mwh=49.2,
            kwh_hfp_pen=0.285,
            kw_hp_pen=54.6,
        ),
        "2026-06": PeriodSnapshot(
            ym="2026-06",
            label="Jun 2026",
            total_bill_pen=round(24200.0 * tc + 19100.0, 2),
            total_usd=24200.0,
            total_pen_raw=19100.0,
            medidor_kwh=181980.0,
            sum3_kwh=152499.0,
            covered_pct=83.8,
            unmetered_pct=16.2,
            demanda_coincidente_kw=618.0,
            demanda_max_hp_kw=631.0,
            reactive_pen=3190.0,
            pu_efectivo_hp_usd_mwh=64.9,
            pu_efectivo_hfp_usd_mwh=54.1,
            kwh_hfp_pen=0.308,
            kw_hp_pen=58.2,
        ),
        "2026-07": PeriodSnapshot(
            ym="2026-07",
            label="Jul 2026",
            total_bill_pen=105240.0,
            total_usd=23120.0,
            total_pen_raw=18540.0,
            medidor_kwh=176400.0,
            sum3_kwh=147823.0,
            covered_pct=83.8,
            unmetered_pct=16.2,
            demanda_coincidente_kw=594.0,
            demanda_max_hp_kw=608.0,
            reactive_pen=2910.0,
            pu_efectivo_hp_usd_mwh=63.1,
            pu_efectivo_hfp_usd_mwh=52.8,
            kwh_hfp_pen=0.301,
            kw_hp_pen=57.4,
        ),
        "2026-08": PeriodSnapshot(
            ym="2026-08",
            label="Ago 2026",
            total_bill_pen=103150.0,
            total_usd=22600.0,
            total_pen_raw=18400.0,
            medidor_kwh=172900.0,
            sum3_kwh=144890.0,
            covered_pct=83.8,
            unmetered_pct=16.2,
            demanda_coincidente_kw=582.0,
            demanda_max_hp_kw=595.0,
            reactive_pen=2840.0,
            pu_efectivo_hp_usd_mwh=62.5,
            pu_efectivo_hfp_usd_mwh=52.2,
            kwh_hfp_pen=0.299,
            kw_hp_pen=57.0,
        ),
        "2026-09": PeriodSnapshot(
            ym="2026-09",
            label="Sep 2026",
            total_bill_pen=107820.0,
            total_usd=23720.0,
            total_pen_raw=18870.0,
            medidor_kwh=179450.0,
            sum3_kwh=150379.0,
            covered_pct=83.8,
            unmetered_pct=16.2,
            demanda_coincidente_kw=604.0,
            demanda_max_hp_kw=616.0,
            reactive_pen=3050.0,
            pu_efectivo_hp_usd_mwh=63.4,
            pu_efectivo_hfp_usd_mwh=53.0,
            kwh_hfp_pen=0.304,
            kw_hp_pen=57.6,
        ),
    }


def _mock_period_comparison(base_ym: str, target_ym: str, site_id: str, tc: float) -> PeriodComparisonContract:
    snaps = _mock_salaverry_snapshots(tc)
    base = snaps.get(base_ym) or snaps["2026-05"].model_copy(update={"ym": base_ym, "label": _month_label(base_ym)})
    target = snaps.get(target_ym) or snaps["2026-06"].model_copy(update={"ym": target_ym, "label": _month_label(target_ym)})

    delta_bill = round(target.total_bill_pen - base.total_bill_pen, 2)
    delta_bill_pct = round((delta_bill / base.total_bill_pen) * 100.0, 1) if base.total_bill_pen else 0.0
    delta_kwh = round(target.medidor_kwh - base.medidor_kwh, 1)
    delta_kwh_pct = round((delta_kwh / base.medidor_kwh) * 100.0, 1) if base.medidor_kwh else 0.0
    delta_peak = round(target.demanda_coincidente_kw - base.demanda_coincidente_kw, 1)
    delta_reactive = round(target.reactive_pen - base.reactive_pen, 2)

    if base_ym == "2026-05" and target_ym == "2026-06" and abs(tc - 3.75) < 0.01:
        tariff_pen, cons_pen, demand_pen, react_pen, residual_pen = 5820.0, 3840.0, 3060.0, 710.0, 0.0
    else:
        cons_pen = round(delta_kwh * (base.kwh_hfp_pen or 0.29), 2)
        demand_pen = round(delta_peak * (base.kw_hp_pen or 55.0), 2)
        react_pen = delta_reactive
        tariff_pen = round(delta_bill - cons_pen - demand_pen - react_pen, 2)
        residual_pen = 0.0

    denom = abs(delta_bill) if abs(delta_bill) > 0 else 1.0

    def _dir(val: float) -> Literal["increase", "decrease", "neutral"]:
        return "increase" if val > 0 else ("decrease" if val < 0 else "neutral")

    drivers = [
        CausalDriver(
            category="tariff",
            label="Tarifa y peajes (efecto externo)",
            impact_pen=tariff_pen,
            impact_pct_of_delta=round(abs(tariff_pen) / denom * 100.0, 1),
            direction=_dir(tariff_pen),
            explanation=(
                f"El precio efectivo en Hora Punta pasó de US$ {base.pu_efectivo_hp_usd_mwh:.1f} a "
                f"US$ {target.pu_efectivo_hp_usd_mwh:.1f}/MWh y en Fuera de Punta de "
                f"US$ {base.pu_efectivo_hfp_usd_mwh:.1f} a US$ {target.pu_efectivo_hfp_usd_mwh:.1f}/MWh."
            ),
            evidence=f"Recibos Kallpa {base.label} vs {target.label}",
            confirmed=True,
        ),
        CausalDriver(
            category="consumption",
            label="Volumen de consumo activo (kWh)",
            impact_pen=cons_pen,
            impact_pct_of_delta=round(abs(cons_pen) / denom * 100.0, 1),
            direction=_dir(cons_pen),
            explanation=(
                f"La energía activa varió en {delta_kwh:+,.0f} kWh ({delta_kwh_pct:+.1f}%), "
                "impulsada por mayor uso de climatización y alumbrado fuera de horario (23:00–07:00)."
            ),
            evidence="Medidor principal + SUM3 (cobertura 83.8%)",
            confirmed=True,
        ),
        CausalDriver(
            category="demand",
            label="Potencia coincidente en Hora Punta (18:00–23:00)",
            impact_pen=demand_pen,
            impact_pct_of_delta=round(abs(demand_pen) / denom * 100.0, 1),
            direction=_dir(demand_pen),
            explanation=(
                f"La demanda coincidente pasó de {base.demanda_coincidente_kw:,.1f} kW a "
                f"{target.demanda_coincidente_kw:,.1f} kW ({delta_peak:+.1f} kW) por arranque simultáneo de Chillers."
            ),
            evidence="Registros 15-min Hora Punta en TG-TR2",
            confirmed=True,
        ),
        CausalDriver(
            category="reactive",
            label="Penalidad por energía reactiva",
            impact_pen=react_pen,
            impact_pct_of_delta=round(abs(react_pen) / denom * 100.0, 1),
            direction=_dir(react_pen),
            explanation=(
                f"El recargo por reactiva pasó de S/ {base.reactive_pen:,.2f} a S/ {target.reactive_pen:,.2f}, "
                "concentrado en extractores TF-VM y fuerza especial TD-FE."
            ),
            evidence="Recibo Kallpa + factor de potencia en TF-VM / TD-FE",
            confirmed=True,
        ),
    ]
    drivers.sort(key=lambda d: -abs(d.impact_pen))

    equipment_deltas = [
        EquipmentDelta(
            circuit_id="chiller_2",
            dwg_code="CHILL2",
            friendly_name="Aire Acondicionado Central — Equipo 2",
            tablero="TG-TR2 (TF-AA) - HVAC",
            area_id="climatizacion",
            base_kwh=18400.0,
            target_kwh=23650.0,
            delta_kwh=5250.0,
            delta_pct=28.5,
            delta_cost_pen=3420.0,
            base_peak_kw=142.0,
            target_peak_kw=186.0,
            delta_peak_kw=44.0,
            base_night_kwh=1120.0,
            target_night_kwh=1640.0,
            night_delta_kwh=520.0,
            share_of_total_delta_pct=38.9,
            mapping_status="confirmed",
            explanation="Arranque simultáneo con Chiller 1 en Hora Punta (18:00–23:00) y mayor carga térmica.",
            electrician_check="Configurar bloqueo/limitador de demanda para evitar operación al 100% junto a Chiller 1.",
        ),
        EquipmentDelta(
            circuit_id="td_a2",
            dwg_code="TD-A2",
            friendly_name="Iluminación — Piso 2",
            tablero="Tableros TG-TR1 Iluminación",
            area_id="iluminacion",
            base_kwh=11200.0,
            target_kwh=14980.0,
            delta_kwh=3780.0,
            delta_pct=33.8,
            delta_cost_pen=1164.0,
            base_peak_kw=22.4,
            target_peak_kw=26.1,
            delta_peak_kw=3.7,
            base_night_kwh=2150.0,
            target_night_kwh=4890.0,
            night_delta_kwh=2740.0,
            share_of_total_delta_pct=28.0,
            mapping_status="confirmed",
            explanation="Superó el umbral +30% por luminarias encendidas con tienda cerrada (23:00–07:00).",
            electrician_check="Verificar relé horario y contactor de alumbrado Piso 2.",
        ),
        EquipmentDelta(
            circuit_id="tf_vm",
            dwg_code="TF-VM",
            friendly_name="Extractores y Ventilación Mecánica 24/7",
            tablero="TG-TR2 (TF-AA) - HVAC",
            area_id="ventilacion",
            base_kwh=7850.0,
            target_kwh=9110.0,
            delta_kwh=1260.0,
            delta_pct=16.1,
            delta_cost_pen=1098.0,
            base_peak_kw=12.8,
            target_peak_kw=14.9,
            delta_peak_kw=2.1,
            base_night_kwh=2610.0,
            target_night_kwh=3030.0,
            night_delta_kwh=420.0,
            share_of_total_delta_pct=9.3,
            mapping_status="confirmed",
            explanation="Operación continua 24/7 con factor de potencia crítico (~0.14) que eleva la multa por reactiva.",
            electrician_check="Instalar timer nocturno y banco de compensación local en TF-VM.",
        ),
        EquipmentDelta(
            circuit_id="chiller_1",
            dwg_code="CHILL1",
            friendly_name="Aire Acondicionado Central — Equipo 1",
            tablero="TG-TR2 (TF-AA) - HVAC",
            area_id="climatizacion",
            base_kwh=29800.0,
            target_kwh=30806.0,
            delta_kwh=1006.0,
            delta_pct=3.4,
            delta_cost_pen=980.0,
            base_peak_kw=198.0,
            target_peak_kw=208.0,
            delta_peak_kw=10.0,
            base_night_kwh=980.0,
            target_night_kwh=1020.0,
            night_delta_kwh=40.0,
            share_of_total_delta_pct=7.5,
            mapping_status="confirmed",
            explanation="Mantuvo carga base alta durante el pico conjunto con Chiller 2.",
            electrician_check="Revisar setpoint de agua helada entre 18:00 y 21:00.",
        ),
    ]

    primary = (
        f"La variación de S/ {delta_bill:+,.2f} ({delta_bill_pct:+.1f}%) entre {base.label} y {target.label} "
        f"se explica principalmente por {drivers[0].label.lower()} (S/ {drivers[0].impact_pen:+,.2f}) y "
        f"{drivers[1].label.lower()} (S/ {drivers[1].impact_pen:+,.2f})."
    )
    return PeriodComparisonContract(
        site_id=site_id,
        base_ym=base.ym,
        target_ym=target.ym,
        base_label=base.label,
        target_label=target.label,
        exchange_rate=tc,
        base=base,
        target=target,
        delta_bill_pen=delta_bill,
        delta_bill_pct=delta_bill_pct,
        delta_kwh=delta_kwh,
        delta_kwh_pct=delta_kwh_pct,
        delta_peak_kw=delta_peak,
        delta_reactive_pen=delta_reactive,
        tariff_effect_pen=tariff_pen,
        consumption_effect_pen=cons_pen,
        demand_effect_pen=demand_pen,
        reactive_effect_pen=react_pen,
        residual_pen=residual_pen,
        primary_cause=primary,
        drivers=drivers,
        equipment_deltas=equipment_deltas,
        confirmed_findings=[
            f"Efecto tarifario verificado en recibos: S/ {tariff_pen:+,.2f}.",
            "Aumento de consumo medido en SUM3 (+11,296 kWh, 83.8% de cobertura), liderado por Chiller 2 y TD-A2 (Piso 2).",
            f"Pico coincidente en Hora Punta creció {delta_peak:+.1f} kW por simultaneidad en TG-TR2.",
        ],
        pending_confirmation=[
            "El 16.2% de carga sin submedidor dedicado (ascensores y pérdidas TR-1/TR-2) aportó +2,184 kWh sin desagregación individual.",
            "Confirmar con operaciones si hubo horarios extendidos, campañas o trabajos de mantenimiento nocturno en Piso 2.",
            "Validar en campo el estado del banco de condensadores en TG-TR2 / TF-VM.",
        ],
        data_origin="mock_contract",
        source="Contrato analítico mock (USE_MOCK_ANALYTICS=true · alineado a Salaverry)",
    )


def _mock_anomaly_report(ym: str, site_id: str) -> AnomalyReportContract:
    anomalies = [
        AnomalyRecordContract(
            anomaly_id=f"ANOM_30PCT_{ym.replace('-', '')}_td_a2",
            ym=ym,
            occurred_at=f"{_month_label(ym)} (madrugadas 23:00–07:00)",
            time_window="23:00–07:00",
            category="SOBRECONSUMO_30",
            severity="ALTA",
            circuit_id="td_a2",
            dwg_code="TD-A2",
            friendly_name="Iluminación — Piso 2",
            tablero="Tableros TG-TR1 Iluminación",
            area_id="iluminacion",
            metric_value=14980.0,
            metric_unit="kWh",
            baseline_value=11200.0,
            variation_pct=33.8,
            est_impact_pen=1164.0,
            wasted_kwh=2740.0,
            title="Sobreconsumo +33.8% en Iluminación — Piso 2 (TD-A2)",
            explanation="Superó el umbral de +30% respecto al mes previo por luminarias encendidas con tienda cerrada.",
            recommended_action="Verificar relé horario y contactor del tablero TD-A2 a las 22:00 h.",
            mapping_status="confirmed",
            pending_confirmation="Confirmar si hubo inventario o limpieza nocturna excepcional.",
        ),
        AnomalyRecordContract(
            anomaly_id=f"PICO_HP_{ym.replace('-', '')}_chiller_2",
            ym=ym,
            occurred_at=f"{ym}-18 19:30",
            time_window="18:00–23:00",
            category="PICO_HORA_PUNTA",
            severity="CRITICA",
            circuit_id="chiller_2",
            dwg_code="CHILL2",
            friendly_name="Aire Acondicionado Central — Equipo 2",
            tablero="TG-TR2 (TF-AA) - HVAC",
            area_id="climatizacion",
            metric_value=618.0,
            metric_unit="kW",
            baseline_value=562.0,
            variation_pct=10.0,
            est_impact_pen=3060.0,
            wasted_kwh=56.0,
            title="Pico simultáneo en Hora Punta (618.0 kW) impulsado por Chillers 1 y 2",
            explanation="Chiller 2 operó a 186 kW en simultáneo con Chiller 1 (208 kW) dentro del bloque 18:00–23:00.",
            recommended_action="Escalonar el arranque de Chiller 2 por 15–20 minutos en Hora Punta.",
            mapping_status="confirmed",
            pending_confirmation="Validar setpoint de temperatura en piso de venta durante el evento.",
        ),
        AnomalyRecordContract(
            anomaly_id=f"SYS_REACTIVA_{ym.replace('-', '')}_tf_vm",
            ym=ym,
            occurred_at=f"{_month_label(ym)} (operación continua 24/7)",
            time_window="00:00–23:59",
            category="REACTIVA_BAJO_FP",
            severity="ALTA",
            circuit_id="tf_vm",
            dwg_code="TF-VM",
            friendly_name="Extractores y Ventilación Mecánica 24/7",
            tablero="TG-TR2 (TF-AA) - HVAC",
            area_id="ventilacion",
            metric_value=0.14,
            metric_unit="FP",
            baseline_value=0.90,
            variation_pct=None,
            est_impact_pen=3190.0,
            wasted_kwh=3030.0,
            title="Factor de potencia crítico (~0.14) en Extractores TF-VM",
            explanation="Genera la mayor fracción de la multa mensual por energía reactiva inductiva.",
            recommended_action="Instalar timer de apagado nocturno y calibrar banco de condensadores.",
            mapping_status="confirmed",
            pending_confirmation="Confirmar inspección eléctrica del banco de condensadores en TG-TR2.",
        ),
    ]
    total_impact = sum(a.est_impact_pen for a in anomalies)
    return AnomalyReportContract(
        site_id=site_id,
        ym=ym,
        total_count=len(anomalies),
        anomalies=anomalies,
        confirmed_summary=(
            f"Se identificaron {len(anomalies)} anomalías relevantes en {_month_label(ym)} "
            f"con un impacto mensual estimado de S/ {total_impact:,.2f}."
        ),
        pending_confirmation=[
            "Confirmar en sitio si los encendidos nocturnos respondieron a inventario o falla de timer.",
            "Verificar cargas no submedidas (16.2%) fuera de SUM3.",
        ],
        peak_demand_hp={
            "window": "18:00 a 23:00",
            "peak_kw": 618.0,
            "peak_timestamp": f"{ym}-18 19:30",
            "recoverable_peak_kw": 56.0,
            "recoverable_peak_pen": 3060.0,
            "devices": [
                {
                    "circuit_id": "chiller_1",
                    "circuit_code": "CHILL1",
                    "friendly_name": "Aire Acondicionado Central — Equipo 1",
                    "area_id": "climatizacion",
                    "kw": 208.0,
                    "share_pct": 33.7,
                },
                {
                    "circuit_id": "chiller_2",
                    "circuit_code": "CHILL2",
                    "friendly_name": "Aire Acondicionado Central — Equipo 2",
                    "area_id": "climatizacion",
                    "kw": 186.0,
                    "share_pct": 30.1,
                },
            ],
            "impact_explanation": "Pico simultáneo en Hora Punta (18:00 a 23:00) impulsado por Chillers 1 y 2.",
        },
        data_origin="mock_contract",
        source="Contrato analítico mock de anomalías (USE_MOCK_ANALYTICS=true)",
    )


def _mock_month_forecast(
    target_ym: str,
    cutoff_ym: str,
    site_id: str,
    has_observed: bool,
) -> MonthForecastContract:
    observed = (
        ForecastObservedContrast(
            available=True,
            actual_ym=target_ym,
            actual_kwh=179450.0,
            actual_bill_pen=107820.0,
            error_kwh=5250.0,
            error_kwh_pct=3.0,
            error_bill_pen=3220.0,
            error_bill_pct=3.1,
            status="above_forecast",
            explanation=(
                f"Al contrastar con lo observado en {_month_label(target_ym)} (179,450 kWh y S/ 107,820.00), "
                "el consumo real cerró +3.0% (+5,250 kWh) y +S/ 3,220.00 por encima de la proyección base, "
                "principalmente por el repunte nocturno en Iluminación Piso 1 (TD-A1) y picos en TG-TR2."
            ),
        )
        if has_observed
        else ForecastObservedContrast(
            available=False,
            actual_ym=target_ym,
            status="pending",
            explanation=f"Aún no se carga el recibo/cierre real de {_month_label(target_ym)} para contrastar la proyección.",
        )
    )
    return MonthForecastContract(
        site_id=site_id,
        target_ym=target_ym,
        target_label=_month_label(target_ym),
        cutoff_ym=cutoff_ym,
        cutoff_label=_month_label(cutoff_ym),
        method=(
            f"Estacionalidad por día de semana y tendencia histórica hasta {_month_label(cutoff_ym)}, "
            "valorizada con la última tarifa marginal Kallpa y factor de cobertura 83.8%"
        ),
        projected_kwh=174200.0,
        projected_kwh_low=165500.0,
        projected_kwh_high=182900.0,
        projected_bill_pen=104600.0,
        projected_bill_low_pen=99400.0,
        projected_bill_high_pen=109800.0,
        projected_peak_kw=588.0,
        projected_savings_pen=9450.0,
        optimized_bill_pen=95150.0,
        assumptions=[
            f"Entrenado únicamente con datos cerrados hasta {_month_label(cutoff_ym)} (sin fuga de información).",
            "Mantiene la tarifa efectiva y peajes de agosto 2026 y tipo de cambio vigente.",
            "Asume continuidad operativa sin medidas de recorte activadas en el escenario base.",
        ],
        risk_drivers=[
            "Arranque simultáneo de Chiller 1 y Chiller 2 entre 18:00 y 23:00 (+30 a +55 kW en Hora Punta).",
            "Consumo nocturno persistente en iluminación de Pisos 1 y 2 (TD-A1 y TD-A2).",
            "Multa recurrente por energía reactiva si no se compensa TF-VM y TD-FE.",
        ],
        observed_contrast=observed,
        pending_confirmation=[
            f"Confirmar tarifa indexada y tipo de cambio de cierre del recibo de {_month_label(target_ym)}.",
            "Validar si las acciones de apagado nocturno y escalonamiento de Chillers se ejecutaron en el mes.",
        ],
        data_origin="mock_contract",
        source=f"Proyección analítica mock con corte {_month_label(cutoff_ym)} (USE_MOCK_ANALYTICS=true)",
    )


# ---------------------------------------------------------------------------
# Derivación en vivo desde el dashboard real actual (cuando Persona 2 aún no
# publica sus funciones nuevas y USE_MOCK_ANALYTICS=false)
# ---------------------------------------------------------------------------


def _snapshot_from_forensic(row: dict[str, Any]) -> PeriodSnapshot:
    return PeriodSnapshot(
        ym=str(row.get("ym") or ""),
        label=str(row.get("label") or _month_label(str(row.get("ym") or ""))),
        total_bill_pen=round(float(row.get("total_bill_pen") or 0.0), 2),
        total_usd=round(float(row.get("total_usd") or 0.0), 2),
        total_pen_raw=round(float(row.get("total_pen_raw") or 0.0), 2),
        medidor_kwh=round(float(row.get("medidor_kwh") or 0.0), 1),
        sum3_kwh=round(float(row.get("sum3_kwh") or 0.0), 1),
        covered_pct=round(float(row.get("covered_pct") or 0.0), 1),
        unmetered_pct=round(float(row.get("unmetered_pct") or 0.0), 1),
        demanda_coincidente_kw=round(float(row.get("demanda_coincidente_kw") or 0.0), 1),
        demanda_max_hp_kw=round(float(row.get("demanda_max_hp_kw") or 0.0), 1),
        reactive_pen=round(float(row.get("desperdicio_reactiva_pen") or 0.0), 2),
        pu_efectivo_hp_usd_mwh=round(float(row.get("pu_efectivo_hp_usd_mwh") or 0.0), 2),
        pu_efectivo_hfp_usd_mwh=round(float(row.get("pu_efectivo_hfp_usd_mwh") or 0.0), 2),
        kwh_hfp_pen=round(float(row.get("kwh_hfp_pen") or 0.0), 4),
        kw_hp_pen=round(float(row.get("kw_hp_pen") or 0.0), 2),
        has_invoice=True,
        has_telemetry=float(row.get("sum3_kwh") or 0.0) > 0,
    )


def _derive_comparison_from_dashboard(
    base_ym: str,
    target_ym: str,
    dashboard: dict[str, Any],
    *,
    load_month=None,
) -> PeriodComparisonContract | None:
    tc = float(dashboard.get("exchange_rate") or 3.75)
    site_id = str(dashboard.get("site_id") or "salaverry")
    forensic_by_ym = {str(r["ym"]): r for r in (dashboard.get("monthly_forensic") or []) if r.get("ym")}

    if base_ym not in forensic_by_ym or target_ym not in forensic_by_ym:
        agent_invoices = {
            str(inv["ym"]): inv for inv in ((dashboard.get("agent_data") or {}).get("invoices") or []) if inv.get("ym")
        }
        for ym in (base_ym, target_ym):
            if ym not in forensic_by_ym and ym in agent_invoices:
                inv = agent_invoices[ym]
                total_bill = round(float(inv.get("total_pen") or 0.0) + float(inv.get("total_usd") or 0.0) * tc, 2)
                forensic_by_ym[ym] = {
                    "ym": ym,
                    "label": _month_label(ym),
                    "total_bill_pen": total_bill,
                    "total_usd": float(inv.get("total_usd") or 0.0),
                    "total_pen_raw": float(inv.get("total_pen") or 0.0),
                    "medidor_kwh": float(inv.get("medidor_kwh") or 0.0),
                    "demanda_coincidente_kw": float(inv.get("demanda_coincidente_kw") or 0.0),
                    "demanda_max_hp_kw": float(inv.get("demanda_max_hp_kw") or 0.0),
                    "desperdicio_reactiva_pen": float(inv.get("reactiva_pen_con_igv") or 0.0),
                    "pu_efectivo_hp_usd_mwh": float(inv.get("pu_efectivo_hp_usd_mwh") or 0.0),
                    "pu_efectivo_hfp_usd_mwh": float(inv.get("pu_efectivo_hfp_usd_mwh") or 0.0),
                    "kwh_hfp_pen": round(total_bill / float(inv["medidor_kwh"]), 4) if inv.get("medidor_kwh") else 0.0,
                    "kw_hp_pen": 0.0,
                }

    if base_ym not in forensic_by_ym or target_ym not in forensic_by_ym:
        return None

    base_row = forensic_by_ym[base_ym]
    target_row = forensic_by_ym[target_ym]
    base = _snapshot_from_forensic(base_row)
    target = _snapshot_from_forensic(target_row)

    delta_bill = round(target.total_bill_pen - base.total_bill_pen, 2)
    delta_bill_pct = round((delta_bill / base.total_bill_pen) * 100.0, 1) if base.total_bill_pen else 0.0
    delta_kwh = round(target.medidor_kwh - base.medidor_kwh, 1)
    delta_kwh_pct = round((delta_kwh / base.medidor_kwh) * 100.0, 1) if base.medidor_kwh else 0.0
    delta_peak = round(target.demanda_coincidente_kw - base.demanda_coincidente_kw, 1)
    delta_reactive = round(target.reactive_pen - base.reactive_pen, 2)

    if "efecto_mercado_pen" in base_row and "efecto_mercado_pen" in target_row:
        tariff_pen = round(float(target_row["efecto_mercado_pen"]) - float(base_row["efecto_mercado_pen"]), 2)
    else:
        tariff_pen = 0.0
    cons_pen = round(delta_kwh * (base.kwh_hfp_pen or target.kwh_hfp_pen or 0.0), 2)
    demand_pen = round(delta_peak * (base.kw_hp_pen or target.kw_hp_pen or 0.0), 2)
    react_pen = delta_reactive
    residual_pen = round(delta_bill - (tariff_pen + cons_pen + demand_pen + react_pen), 2)

    denom = abs(delta_bill) if abs(delta_bill) > 0 else 1.0

    def _dir(val: float) -> Literal["increase", "decrease", "neutral"]:
        return "increase" if val > 0 else ("decrease" if val < 0 else "neutral")

    drivers = [
        CausalDriver(
            category="tariff",
            label="Cambio de tarifa y peajes",
            impact_pen=tariff_pen,
            impact_pct_of_delta=round(abs(tariff_pen) / denom * 100.0, 1),
            direction=_dir(tariff_pen),
            explanation=(
                f"Precio efectivo HP: US$ {base.pu_efectivo_hp_usd_mwh:.1f} → US$ {target.pu_efectivo_hp_usd_mwh:.1f}/MWh; "
                f"HFP: US$ {base.pu_efectivo_hfp_usd_mwh:.1f} → US$ {target.pu_efectivo_hfp_usd_mwh:.1f}/MWh."
            ),
            evidence=f"Recibos {base.label} vs {target.label}",
            confirmed=True,
        ),
        CausalDriver(
            category="consumption",
            label="Cambio en volumen de consumo (kWh)",
            impact_pen=cons_pen,
            impact_pct_of_delta=round(abs(cons_pen) / denom * 100.0, 1),
            direction=_dir(cons_pen),
            explanation=f"Consumo activo varió en {delta_kwh:+,.1f} kWh ({delta_kwh_pct:+.1f}%).",
            evidence="Energía activa del medidor principal",
            confirmed=True,
        ),
        CausalDriver(
            category="demand",
            label="Cambio en demanda coincidente (Hora Punta)",
            impact_pen=demand_pen,
            impact_pct_of_delta=round(abs(demand_pen) / denom * 100.0, 1),
            direction=_dir(demand_pen),
            explanation=(
                f"Demanda coincidente: {base.demanda_coincidente_kw:,.1f} kW → "
                f"{target.demanda_coincidente_kw:,.1f} kW ({delta_peak:+.1f} kW)."
            ),
            evidence="Demanda facturada en Hora Punta",
            confirmed=True,
        ),
        CausalDriver(
            category="reactive",
            label="Variación en energía reactiva",
            impact_pen=react_pen,
            impact_pct_of_delta=round(abs(react_pen) / denom * 100.0, 1),
            direction=_dir(react_pen),
            explanation=f"Cargo por reactiva: S/ {base.reactive_pen:,.2f} → S/ {target.reactive_pen:,.2f}.",
            evidence="Recargo de energía reactiva en recibos",
            confirmed=True,
        ),
    ]
    if abs(residual_pen) >= 1.0:
        drivers.append(
            CausalDriver(
                category="other",
                label="Otros cargos, tipo de cambio y redondeos",
                impact_pen=residual_pen,
                impact_pct_of_delta=round(abs(residual_pen) / denom * 100.0, 1),
                direction=_dir(residual_pen),
                explanation="Diferencia residual por cargos fijos, redondeos o ajuste de tipo de cambio.",
                evidence="Conciliación de recibo total",
                confirmed=False,
            )
        )
    drivers.sort(key=lambda d: -abs(d.impact_pen))

    topo = get_topology_contract(dashboard)
    topo_by_id = {n.id: n for n in topo.nodes}
    equipment_deltas: list[EquipmentDelta] = []

    base_circuits: dict[str, dict[str, Any]] = {}
    target_circuits: dict[str, dict[str, Any]] = {}
    history = (dashboard.get("agent_data") or {}).get("history") or {}
    if base_ym in history and target_ym in history:
        base_circuits = history[base_ym].get("circuits") or {}
        target_circuits = history[target_ym].get("circuits") or {}
    elif load_month is not None:
        try:
            dash_base = dashboard if dashboard.get("selected_month") == base_ym else load_month(base_ym)
            dash_target = dashboard if dashboard.get("selected_month") == target_ym else load_month(target_ym)
            base_circuits = {
                c["circuit_id"]: {
                    "energy_kwh": c.get("total_kwh", 0.0),
                    "peak_kw": c.get("peak_hp_kw", 0.0),
                    "night_kwh": c.get("night_kwh", 0.0),
                    "est_cost_pen": c.get("est_cost_pen", 0.0),
                    "level": c.get("level", "subcircuit"),
                }
                for c in (dash_base.get("pareto_circuits") or [])
            }
            target_circuits = {
                c["circuit_id"]: {
                    "energy_kwh": c.get("total_kwh", 0.0),
                    "peak_kw": c.get("peak_hp_kw", 0.0),
                    "night_kwh": c.get("night_kwh", 0.0),
                    "est_cost_pen": c.get("est_cost_pen", 0.0),
                    "level": c.get("level", "subcircuit"),
                }
                for c in (dash_target.get("pareto_circuits") or [])
            }
        except Exception as exc:
            logger.info("No se pudo cargar telemetría mensual para comparativa por equipo: %s", exc)

    kwh_price = target.kwh_hfp_pen or base.kwh_hfp_pen or 0.30
    common_codes = set(base_circuits) & set(target_circuits)
    for cid in common_codes:
        b_row = base_circuits[cid]
        t_row = target_circuits[cid]
        node = topo_by_id.get(cid)
        level = (node.level if node else None) or b_row.get("level") or "subcircuit"
        if level in {"feeder", "overlap"}:
            continue
        b_kwh = float(b_row.get("energy_kwh") or 0.0)
        t_kwh = float(t_row.get("energy_kwh") or 0.0)
        d_kwh = round(t_kwh - b_kwh, 1)
        d_pct = round((d_kwh / b_kwh) * 100.0, 1) if b_kwh > 0 else 0.0
        b_peak = float(b_row.get("peak_kw") or 0.0)
        t_peak = float(t_row.get("peak_kw") or 0.0)
        d_peak = round(t_peak - b_peak, 1)
        b_night = float(b_row.get("night_kwh") or 0.0)
        t_night = float(t_row.get("night_kwh") or 0.0)
        d_night = round(t_night - b_night, 1)
        d_cost = round(
            float(t_row.get("est_cost_pen") or (t_kwh * kwh_price))
            - float(b_row.get("est_cost_pen") or (b_kwh * kwh_price)),
            2,
        )
        share_pct = round((d_kwh / delta_kwh) * 100.0, 1) if abs(delta_kwh) > 0 else 0.0
        equipment_deltas.append(
            EquipmentDelta(
                circuit_id=cid,
                dwg_code=node.dwg_code if node else cid,
                friendly_name=node.friendly_name if node else cid,
                tablero=node.tablero if node else "",
                area_id=node.area_id if node else _infer_area_id(cid),
                base_kwh=round(b_kwh, 1),
                target_kwh=round(t_kwh, 1),
                delta_kwh=d_kwh,
                delta_pct=d_pct,
                delta_cost_pen=d_cost,
                base_peak_kw=round(b_peak, 1),
                target_peak_kw=round(t_peak, 1),
                delta_peak_kw=d_peak,
                base_night_kwh=round(b_night, 1),
                target_night_kwh=round(t_night, 1),
                night_delta_kwh=d_night,
                share_of_total_delta_pct=share_pct,
                mapping_status=node.mapping_status if node else "unconfirmed",
                explanation=(
                    f"Varió {d_kwh:+,.1f} kWh ({d_pct:+.1f}%)"
                    + (f", con {d_night:+,.1f} kWh en horario nocturno" if abs(d_night) >= 50 else "")
                    + (f" y {d_peak:+.1f} kW en pico." if abs(d_peak) >= 2 else ".")
                ),
                electrician_check=node.electrician_check if node else "",
            )
        )
    equipment_deltas.sort(key=lambda item: -abs(item.delta_kwh))

    pending = [
        "Confirmar cambios operativos en tienda (horarios extendidos, campañas o mantenimiento nocturno)."
    ]
    mc = get_measurement_contract(dashboard)
    if mc is not None and mc.unmetered_pct is not None and target.unmetered_pct == 0:
        target.unmetered_pct = round(mc.unmetered_pct, 1)
    if target.unmetered_pct > 0:
        pending.append(
            f"El {target.unmetered_pct:.1f}% de la energía del recibo no tiene submedición dedicada por equipo."
        )
    if mc is not None and mc.warnings:
        pending.extend(mc.warnings)
    if not equipment_deltas:
        pending.append("Falta telemetría comparable por circuito entre ambos periodos para desagregar el 100% por equipo.")
    pending = list(dict.fromkeys(pending))

    primary = (
        f"Entre {base.label} y {target.label} la factura varió en S/ {delta_bill:+,.2f} ({delta_bill_pct:+.1f}%), "
        f"con mayor peso en {drivers[0].label.lower()} (S/ {drivers[0].impact_pen:+,.2f})."
    )
    return PeriodComparisonContract(
        site_id=site_id,
        base_ym=base.ym,
        target_ym=target.ym,
        base_label=base.label,
        target_label=target.label,
        exchange_rate=tc,
        base=base,
        target=target,
        delta_bill_pen=delta_bill,
        delta_bill_pct=delta_bill_pct,
        delta_kwh=delta_kwh,
        delta_kwh_pct=delta_kwh_pct,
        delta_peak_kw=delta_peak,
        delta_reactive_pen=delta_reactive,
        tariff_effect_pen=tariff_pen,
        consumption_effect_pen=cons_pen,
        demand_effect_pen=demand_pen,
        reactive_effect_pen=react_pen,
        residual_pen=residual_pen,
        primary_cause=primary,
        drivers=drivers,
        equipment_deltas=equipment_deltas,
        confirmed_findings=[
            f"Factura total: S/ {base.total_bill_pen:,.2f} ({base.label}) → S/ {target.total_bill_pen:,.2f} ({target.label}).",
            f"Consumo activo medidor: {base.medidor_kwh:,.0f} kWh → {target.medidor_kwh:,.0f} kWh ({delta_kwh:+,.0f} kWh).",
        ],
        pending_confirmation=pending,
        data_origin="derived_dashboard",
        source="Derivado de monthly_forensic y telemetría del dashboard activo",
    )


def _derive_anomalies_from_dashboard(
    ym: str,
    dashboard: dict[str, Any],
    *,
    equipment: str | None = None,
    area_id: str | None = None,
) -> AnomalyReportContract:
    site_id = str(dashboard.get("site_id") or "")
    site_label = str((dashboard.get("site") or {}).get("branch") or "la sede activa")
    agent_data = dashboard.get("agent_data") or {}
    history = agent_data.get("history") or {}
    forensic_yms = {str(r.get("ym")) for r in (dashboard.get("monthly_forensic") or []) if r.get("ym")}
    invoice_yms = {str(inv.get("ym")) for inv in (agent_data.get("invoices") or []) if inv.get("ym")}
    selected_month = dashboard.get("selected_month")
    peak_hp = dashboard.get("peak_demand_hp") or {}
    closed_doors = dashboard.get("closed_doors_analysis") or {}
    history_ym = history.get(ym) or {}
    has_history_ym = isinstance(history_ym, dict) and bool(history_ym.get("circuits") or history_ym.get("site"))
    has_selected_data = ym == selected_month and bool(
        dashboard.get("anomalies")
        or dashboard.get("circuit_anomalies_30pct")
        or float(peak_hp.get("peak_kw") or 0) > 0
        or float(closed_doors.get("night_kwh") or 0) > 0
        or dashboard.get("pareto_circuits")
        or ym in forensic_yms
        or ym in invoice_yms
    )
    has_period_data = has_selected_data or has_history_ym or ym in forensic_yms or ym in invoice_yms

    if not has_period_data:
        notice = (
            f"Faltan datos reales suficientes para auditar anomalías en {_month_label(ym)} "
            f"para {site_label}."
        )
        return AnomalyReportContract(
            site_id=site_id,
            ym=ym,
            total_count=0,
            anomalies=[],
            confirmed_summary=notice,
            pending_confirmation=[notice],
            peak_demand_hp=None,
            data_available=False,
            missing_data_notice=notice,
            data_origin="insufficient_data",
            source="Sin datos reales suficientes (USE_MOCK_ANALYTICS=false)",
        )

    topo = get_topology_contract(dashboard)
    topo_by_id = {n.id: n for n in topo.nodes}
    records: list[AnomalyRecordContract] = []

    for row in dashboard.get("anomalies") or []:
        cid = str(row.get("circuit_id") or "")
        node = topo_by_id.get(cid)
        resolved_area = node.area_id if node else _infer_area_id(cid, str(row.get("friendly_name") or ""))
        if equipment and cid != equipment:
            continue
        if area_id and resolved_area != area_id:
            continue
        records.append(
            AnomalyRecordContract(
                anomaly_id=str(row.get("anomaly_id") or f"ANOM_{cid}"),
                ym=str(row.get("ym") or ym),
                occurred_at=str(row.get("event_date") or ym),
                time_window=str(row.get("time_window") or ""),
                category=str(row.get("category") or "ANOMALIA"),
                severity=str(row.get("severity") or "ALTA"),
                circuit_id=cid,
                dwg_code=str(row.get("dwg_code") or (node.dwg_code if node else cid)),
                friendly_name=str(row.get("friendly_name") or (node.friendly_name if node else cid)),
                tablero=str(row.get("tablero") or (node.tablero if node else "")),
                area_id=resolved_area,
                metric_value=round(float(row.get("metric_kw") or 0.0), 2),
                metric_unit="kW",
                est_impact_pen=round(float(row.get("est_impact_pen") or 0.0), 2),
                wasted_kwh=round(float(row.get("wasted_kwh") or 0.0), 1),
                title=str(row.get("title") or "Anomalía energética detectada"),
                explanation=str(row.get("business_summary") or ""),
                recommended_action=str(row.get("action_steps") or ""),
                mapping_status=node.mapping_status if node else "confirmed",
                pending_confirmation="Validar causa operativa en sitio con mantenimiento.",
            )
        )

    for alert in dashboard.get("circuit_anomalies_30pct") or []:
        cid = str(alert.get("circuit_id") or "")
        if any(r.circuit_id == cid and "30" in r.category for r in records):
            continue
        node = topo_by_id.get(cid)
        resolved_area = alert.get("area_id") or (node.area_id if node else _infer_area_id(cid))
        if resolved_area not in ("climatizacion", "iluminacion", "ventilacion", "servicios", "no_medido"):
            resolved_area = _infer_area_id(cid)
        if equipment and cid != equipment:
            continue
        if area_id and resolved_area != area_id:
            continue
        records.append(
            AnomalyRecordContract(
                anomaly_id=f"ANOM_30PCT_{ym.replace('-', '')}_{cid}",
                ym=str(alert.get("ym") or ym),
                occurred_at=f"{ym} (vs. {alert.get('previous_ym', 'mes previo')})",
                time_window="Mensual vs. mes anterior (+30%)",
                category="SOBRECONSUMO_30",
                severity=str(alert.get("severity") or "ALTA"),
                circuit_id=cid,
                dwg_code=str(alert.get("circuit_code") or cid),
                friendly_name=str(alert.get("friendly_name") or cid),
                tablero=node.tablero if node else "",
                area_id=resolved_area,
                metric_value=round(float(alert.get("consumo_actual") or 0.0), 2),
                metric_unit=str(alert.get("unit") or "kW"),
                baseline_value=round(float(alert.get("promedio_mes_anterior") or 0.0), 2),
                variation_pct=round(float(alert.get("variacion_pct") or 0.0), 1),
                est_impact_pen=0.0,
                title=f"{alert.get('friendly_name', cid)} superó el umbral +30% (+{alert.get('variacion_pct', 0)}%)",
                explanation=str(alert.get("message") or ""),
                recommended_action=node.electrician_check if node else "Auditar horario y carga conectada.",
                mapping_status=node.mapping_status if node else "confirmed",
                pending_confirmation="Confirmar si corresponde a carga adicional autorizada o equipo encendido fuera de horario.",
            )
        )

    peak_kw = float(peak_hp.get("peak_kw") or 0.0)
    if (
        ym == selected_month
        and peak_kw > 0
        and not any(r.category == "PICO_HORA_PUNTA" for r in records)
    ):
        devs = peak_hp.get("devices") or []
        top_dev = devs[0] if devs else {}
        top_cid = str(top_dev.get("circuit_id") or "")
        top_area = str(top_dev.get("area_id") or "climatizacion")
        if top_area not in ("climatizacion", "iluminacion", "ventilacion", "servicios", "no_medido"):
            top_area = "climatizacion"
        if (not equipment or equipment == top_cid or any(d.get("circuit_id") == equipment for d in devs)) and (
            not area_id or area_id == top_area or any(d.get("area_id") == area_id for d in devs)
        ):
            top_names = ", ".join(f"{d['friendly_name']} ({float(d['kw']):,.1f} kW)" for d in devs[:3])
            records.append(
                AnomalyRecordContract(
                    anomaly_id=f"PICO_HP_{ym.replace('-', '')}",
                    ym=ym,
                    occurred_at=str(peak_hp.get("peak_timestamp") or ym),
                    time_window=str(peak_hp.get("window") or "18:00 a 23:00"),
                    category="PICO_HORA_PUNTA",
                    severity="CRITICA",
                    circuit_id=top_cid,
                    dwg_code=", ".join(str(d.get("circuit_code") or "") for d in devs[:3]),
                    friendly_name=top_names or "Pico simultáneo en Hora Punta",
                    tablero="Hora Punta (18:00 a 23:00)",
                    area_id=top_area,
                    metric_value=round(peak_kw, 2),
                    metric_unit="kW",
                    est_impact_pen=round(float(peak_hp.get("recoverable_peak_pen") or 0.0), 2),
                    wasted_kwh=round(float(peak_hp.get("recoverable_peak_kw") or 0.0), 1),
                    title=f"Pico simultáneo en Hora Punta: {peak_kw:,.1f} kW",
                    explanation=(
                        str(peak_hp.get("impact_explanation") or "")
                        or f"Pico máximo en Hora Punta (18:00–23:00) de {peak_kw:,.1f} kW."
                    ),
                    recommended_action="Escalonar el arranque de los equipos de mayor carga entre 18:00 y 23:00.",
                    mapping_status="confirmed",
                    pending_confirmation="Validar escalonamiento de cargas durante Hora Punta.",
                )
            )

    records.sort(key=lambda r: -r.est_impact_pen)
    total_pen = sum(r.est_impact_pen for r in records)
    pending = ["Confirmar eventos operativos en tienda y mediciones sin sensor dedicado."]
    mc = get_measurement_contract(dashboard)
    if mc is not None and mc.warnings:
        pending.extend(mc.warnings)
    return AnomalyReportContract(
        site_id=site_id,
        ym=ym,
        total_count=len(records),
        anomalies=records,
        confirmed_summary=(
            f"En {_month_label(ym)} se registran {len(records)} anomalías con impacto estimado de S/ {total_pen:,.2f}."
            if records
            else f"No se registran anomalías activas en {_month_label(ym)} para el filtro consultado."
        ),
        pending_confirmation=list(dict.fromkeys(pending)),
        peak_demand_hp=dict(peak_hp) if (ym == selected_month and peak_kw > 0) else None,
        data_available=True,
        data_origin="derived_dashboard",
        source="Auditoría de anomalías del dashboard activo",
    )


def _derive_forecast_from_dashboard(
    target_ym: str,
    cutoff_ym: str,
    dashboard: dict[str, Any],
) -> MonthForecastContract | None:
    tc = float(dashboard.get("exchange_rate") or 3.75)
    forensic = list(dashboard.get("monthly_forensic") or [])
    prior = [row for row in forensic if str(row.get("ym") or "") <= cutoff_ym and float(row.get("medidor_kwh") or 0) > 0]
    if not prior:
        agent_data = dashboard.get("agent_data") or {}
        for inv in agent_data.get("invoices") or []:
            ym = str(inv.get("ym") or "")
            if not ym or ym > cutoff_ym:
                continue
            kwh = float(inv.get("medidor_kwh") or 0.0)
            bill = round(float(inv.get("total_pen") or 0.0) + float(inv.get("total_usd") or 0.0) * tc, 2)
            if kwh > 0 or bill > 0:
                prior.append(
                    {
                        "ym": ym,
                        "medidor_kwh": kwh,
                        "total_bill_pen": bill,
                        "demanda_coincidente_kw": float(inv.get("demanda_coincidente_kw") or 0.0),
                        "desperdicio_total_pen": 0.0,
                    }
                )
    if not prior or not any(float(r.get("medidor_kwh") or 0) > 0 for r in prior):
        return None
    prior = [r for r in prior if float(r.get("medidor_kwh") or 0) > 0]
    prior.sort(key=lambda r: r["ym"])
    recent = prior[-3:]
    avg_kwh = sum(float(r["medidor_kwh"]) for r in recent) / len(recent)
    avg_bill = sum(float(r["total_bill_pen"]) for r in recent) / len(recent)
    avg_peak = sum(float(r.get("demanda_coincidente_kw") or 0.0) for r in recent) / len(recent)
    latest = prior[-1]
    savings = float(latest.get("desperdicio_total_pen") or 0.0)

    f30 = dashboard.get("forecast_30d") or {}
    if f30.get("base_ym") == cutoff_ym and float(f30.get("projected_30d_pen") or 0) > 0:
        proj_bill = round(float(f30["projected_30d_pen"]), 2)
        proj_savings = round(float(f30.get("projected_savings_30d_pen") or savings), 2)
        opt_bill = round(float(f30.get("optimized_30d_pen") or max(proj_bill - proj_savings, 0.0)), 2)
    else:
        proj_bill = round(avg_bill, 2)
        proj_savings = round(savings, 2)
        opt_bill = round(max(proj_bill - proj_savings, 0.0), 2)

    proj_kwh = round(avg_kwh, 1)
    observed_row = next((row for row in forensic if row.get("ym") == target_ym), None)
    if observed_row and float(observed_row.get("medidor_kwh") or 0) > 0:
        act_kwh = round(float(observed_row["medidor_kwh"]), 1)
        act_bill = round(float(observed_row["total_bill_pen"]), 2)
        err_kwh = round(act_kwh - proj_kwh, 1)
        err_kwh_pct = round((err_kwh / proj_kwh) * 100.0, 1) if proj_kwh else 0.0
        err_bill = round(act_bill - proj_bill, 2)
        err_bill_pct = round((err_bill / proj_bill) * 100.0, 1) if proj_bill else 0.0
        status: Literal["on_track", "above_forecast", "below_forecast", "pending"] = (
            "on_track" if abs(err_kwh_pct) <= 3.0 else ("above_forecast" if err_kwh > 0 else "below_forecast")
        )
        contrast = ForecastObservedContrast(
            available=True,
            actual_ym=target_ym,
            actual_kwh=act_kwh,
            actual_bill_pen=act_bill,
            error_kwh=err_kwh,
            error_kwh_pct=err_kwh_pct,
            error_bill_pen=err_bill,
            error_bill_pct=err_bill_pct,
            status=status,
            explanation=(
                f"Contrastado con el cierre real de {_month_label(target_ym)}: {act_kwh:,.0f} kWh "
                f"({err_kwh:+,.0f} kWh / {err_kwh_pct:+.1f}%) y S/ {act_bill:,.2f} "
                f"(S/ {err_bill:+,.2f} / {err_bill_pct:+.1f}% frente a lo proyectado)."
            ),
        )
    else:
        contrast = ForecastObservedContrast(
            available=False,
            actual_ym=target_ym,
            status="pending",
            explanation=f"Aún no existe cierre facturado de {_month_label(target_ym)} para contrastar la proyección.",
        )

    pending = [
        f"Confirmar tarifa efectiva y factor de potencia real al cierre de {_month_label(target_ym)}."
    ]
    mc = get_measurement_contract(dashboard)
    if mc is not None and mc.warnings:
        pending.extend(mc.warnings)

    return MonthForecastContract(
        site_id=str(dashboard.get("site_id") or ""),
        target_ym=target_ym,
        target_label=_month_label(target_ym),
        cutoff_ym=cutoff_ym,
        cutoff_label=_month_label(cutoff_ym),
        method=f"Proyección basada en últimos {len(recent)} meses cerrados hasta {_month_label(cutoff_ym)} y forecast 30d",
        projected_kwh=proj_kwh,
        projected_kwh_low=round(proj_kwh * 0.95, 1),
        projected_kwh_high=round(proj_kwh * 1.05, 1),
        projected_bill_pen=proj_bill,
        projected_bill_low_pen=round(proj_bill * 0.95, 2),
        projected_bill_high_pen=round(proj_bill * 1.05, 2),
        projected_peak_kw=round(avg_peak, 1),
        projected_savings_pen=proj_savings,
        optimized_bill_pen=opt_bill,
        assumptions=[
            f"Calculado exclusivamente con datos hasta {_month_label(cutoff_ym)}.",
            "Asume estabilidad tarifaria y tipo de cambio del último periodo cerrado.",
        ],
        risk_drivers=[
            "Simultaneidad de equipos de climatización en Hora Punta (18:00–23:00).",
            "Consumo residual nocturno (23:00–07:00) en iluminación comercial.",
        ],
        observed_contrast=contrast,
        pending_confirmation=list(dict.fromkeys(pending)),
        data_available=True,
        data_origin="derived_dashboard",
        source=f"Proyección derivada del histórico hasta {_month_label(cutoff_ym)}",
    )


def _insufficient_comparison_contract(
    base_ym: str,
    target_ym: str,
    site_id: str,
    tc: float,
    *,
    site_name: str = "",
) -> PeriodComparisonContract:
    label = site_name or "la sede activa"
    notice = (
        f"Faltan datos reales suficientes en {label} para comparar "
        f"{_month_label(base_ym)} y {_month_label(target_ym)} (no hay recibos ni telemetría completa para ambos períodos)."
    )
    return PeriodComparisonContract(
        site_id=site_id,
        base_ym=base_ym,
        target_ym=target_ym,
        base_label=_month_label(base_ym),
        target_label=_month_label(target_ym),
        exchange_rate=tc,
        base=PeriodSnapshot(ym=base_ym, label=_month_label(base_ym), has_invoice=False, has_telemetry=False),
        target=PeriodSnapshot(ym=target_ym, label=_month_label(target_ym), has_invoice=False, has_telemetry=False),
        primary_cause=notice,
        drivers=[],
        equipment_deltas=[],
        confirmed_findings=[],
        pending_confirmation=[notice],
        data_available=False,
        missing_data_notice=notice,
        data_origin="insufficient_data",
        source="Sin datos reales suficientes (USE_MOCK_ANALYTICS=false)",
    )


def _insufficient_forecast_contract(
    target_ym: str,
    cutoff_ym: str,
    site_id: str,
    *,
    site_name: str = "",
) -> MonthForecastContract:
    label = site_name or "la sede activa"
    notice = (
        f"Faltan datos reales históricos suficientes en {label} hasta {_month_label(cutoff_ym)} "
        f"para proyectar {_month_label(target_ym)}."
    )
    return MonthForecastContract(
        site_id=site_id,
        target_ym=target_ym,
        target_label=_month_label(target_ym),
        cutoff_ym=cutoff_ym,
        cutoff_label=_month_label(cutoff_ym),
        method="No disponible: faltan datos reales históricos suficientes.",
        projected_kwh=0.0,
        projected_kwh_low=0.0,
        projected_kwh_high=0.0,
        projected_bill_pen=0.0,
        projected_bill_low_pen=0.0,
        projected_bill_high_pen=0.0,
        projected_peak_kw=0.0,
        projected_savings_pen=0.0,
        optimized_bill_pen=0.0,
        assumptions=[],
        risk_drivers=[],
        observed_contrast=ForecastObservedContrast(
            available=False,
            actual_ym=target_ym,
            status="pending",
            explanation=notice,
        ),
        pending_confirmation=[notice],
        data_available=False,
        missing_data_notice=notice,
        data_origin="insufficient_data",
        source="Sin datos reales suficientes (USE_MOCK_ANALYTICS=false)",
    )


# ---------------------------------------------------------------------------
# Puntos únicos de entrada consumidos por tools.py, conversation.py y orchestrator.py
# ---------------------------------------------------------------------------


def get_period_comparison(
    base_ym: str,
    target_ym: str,
    dashboard: dict[str, Any],
    *,
    load_month=None,
    owner_id: str | None = None,
) -> PeriodComparisonContract:
    """Obtiene comparativa + análisis de causa + desagregación por equipos según contrato Persona 2."""
    site_id = str(dashboard.get("site_id") or "")
    site_name = str((dashboard.get("site") or {}).get("branch") or "")
    tc = float(dashboard.get("exchange_rate") or 3.75)

    if base_ym > target_ym:
        base_ym, target_ym = target_ym, base_ym

    if use_mock_analytics():
        return _mock_period_comparison(base_ym, target_ym, site_id or "salaverry", tc)

    try:
        from app.services import analytics as analytics_service

        fn = getattr(analytics_service, "compare_periods", None)
        if callable(fn):
            raw = fn(base_ym, target_ym, site_id=site_id, tc=tc, owner_id=owner_id)
            return PeriodComparisonContract.model_validate(raw)
    except Exception as exc:
        logger.warning("Fallo al invocar analytics.compare_periods real; derivando desde dashboard: %s", exc)

    derived = _derive_comparison_from_dashboard(base_ym, target_ym, dashboard, load_month=load_month)
    if derived is not None:
        return derived
    return _insufficient_comparison_contract(base_ym, target_ym, site_id, tc, site_name=site_name)


def get_anomaly_report(
    ym: str | None,
    dashboard: dict[str, Any],
    *,
    equipment: str | None = None,
    area_id: str | None = None,
    owner_id: str | None = None,
) -> AnomalyReportContract:
    """Obtiene reporte consolidado de anomalías según contrato Persona 2."""
    site_id = str(dashboard.get("site_id") or "")
    tc = float(dashboard.get("exchange_rate") or 3.75)
    resolved_ym = ym or str(dashboard.get("selected_month") or "")

    if use_mock_analytics():
        report = _mock_anomaly_report(resolved_ym or "2026-06", site_id or "salaverry")
        if equipment or area_id:
            filtered = [
                a for a in report.anomalies
                if (not equipment or a.circuit_id == equipment)
                and (not area_id or a.area_id == area_id)
            ]
            report = report.model_copy(update={"anomalies": filtered, "total_count": len(filtered)})
        return report

    if not resolved_ym:
        notice = "Falta indicar o cargar un período válido con datos reales para auditar anomalías."
        return AnomalyReportContract(
            site_id=site_id,
            ym="",
            total_count=0,
            anomalies=[],
            confirmed_summary=notice,
            pending_confirmation=[notice],
            data_available=False,
            missing_data_notice=notice,
            data_origin="insufficient_data",
            source="Sin datos reales suficientes (USE_MOCK_ANALYTICS=false)",
        )

    try:
        from app.services import analytics as analytics_service

        fn = getattr(analytics_service, "detect_period_anomalies", None)
        if callable(fn):
            raw = fn(ym=resolved_ym, site_id=site_id, tc=tc, owner_id=owner_id)
            report = AnomalyReportContract.model_validate(raw)
            if equipment or area_id:
                filtered = [
                    a for a in report.anomalies
                    if (not equipment or a.circuit_id == equipment)
                    and (not area_id or a.area_id == area_id)
                ]
                report = report.model_copy(update={"anomalies": filtered, "total_count": len(filtered)})
            return report
    except Exception as exc:
        logger.warning("Fallo al invocar analytics.detect_period_anomalies real; derivando desde dashboard: %s", exc)

    return _derive_anomalies_from_dashboard(resolved_ym, dashboard, equipment=equipment, area_id=area_id)


def get_month_forecast(
    target_ym: str,
    dashboard: dict[str, Any],
    *,
    cutoff_ym: str | None = None,
    owner_id: str | None = None,
) -> MonthForecastContract:
    """Proyecta un mes objetivo (p. ej. 2026-09 con corte 2026-08) y lo contrasta con lo observado."""
    site_id = str(dashboard.get("site_id") or "")
    site_name = str((dashboard.get("site") or {}).get("branch") or "")
    tc = float(dashboard.get("exchange_rate") or 3.75)
    resolved_cutoff = cutoff_ym or _prev_ym(target_ym)

    if use_mock_analytics():
        has_observed = bool(dashboard.get("has_september")) if target_ym == "2026-09" else False
        if target_ym == "2026-09" and "has_september" not in dashboard:
            has_observed = True
        return _mock_month_forecast(target_ym, resolved_cutoff, site_id or "salaverry", has_observed)

    try:
        from app.services import analytics as analytics_service

        fn = getattr(analytics_service, "forecast_month", None)
        if callable(fn):
            raw = fn(target_ym, cutoff_ym=resolved_cutoff, site_id=site_id, tc=tc, owner_id=owner_id)
            return MonthForecastContract.model_validate(raw)
    except Exception as exc:
        logger.warning("Fallo al invocar analytics.forecast_month real; derivando desde dashboard: %s", exc)

    derived = _derive_forecast_from_dashboard(target_ym, resolved_cutoff, dashboard)
    if derived is not None:
        return derived
    return _insufficient_forecast_contract(target_ym, resolved_cutoff, site_id, site_name=site_name)