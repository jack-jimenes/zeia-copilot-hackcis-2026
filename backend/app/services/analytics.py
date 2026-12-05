"""Motor analítico sobre la capa Gold (DuckDB/Parquet) y facturas Kallpa activas.

Implementa:
  - Auditoría Forense "Efecto Mercado vs. Efecto Desperdicio"
  - Cobertura transparente de sub-medición (~83.8% medido / ~16.2% resto de sede)
  - Perfil 24h (Puertas Cerradas 23-07h vs Hora Punta 18-23h)
  - Regla +30% por circuito/equipo, consumo fantasma (S/ y US$) y pico simultáneo en Hora Punta
  - Pareto de circuitos en Soles e incidencias Puntuales vs Sistémicas
  - Forecasting diario de cierre a 30 días
"""

from __future__ import annotations

import json
import sys
from calendar import monthrange
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import duckdb

from app.core.config import settings
from app.services.custom_sites import (
    ARCHETYPE_BENCHMARKS,
    get_custom_plan_path,
    get_custom_site,
    load_approved_actions,
    load_custom_sites,
)
from app.services.storage import SiteNotFound, storage
from app.services.iot_stream import LIVE_STATUS, iot_status
from app.services import historical_replay, telemetry_publisher

if str(settings.root_dir) not in sys.path:
    sys.path.insert(0, str(settings.root_dir))

from pipelines.parse_kallpa_pdf import (  # noqa: E402
    marginal_kw_hp_pen,
    marginal_kwh_hfp_pen,
    marginal_kwh_hp_pen,
)

_HOURLY_WEIGHTS = (2, 2, 2, 2, 2, 2, 3, 4, 6, 7, 8, 8, 8, 8, 8, 8, 8, 8, 9, 9, 8, 7, 5, 3)
FALLBACK_REFERENCE_PROFILE = {
    "areas": {"climatizacion": 0.50, "iluminacion": 0.17, "ventilacion": 0.06, "servicios": 0.11, "no_medido": 0.16},
    "hourly": tuple(weight / sum(_HOURLY_WEIGHTS) for weight in _HOURLY_WEIGHTS),
    "avoidable_night_share": 0.45,
    "recoverable_peak_share": 0.08,
}
_REFERENCE_AREAS = {
    "climatizacion": ("Climatización", "ACT_PEAK_CHILLERS", "Escalonar el encendido de los equipos de climatización", "DEMANDA_HORA_PUNTA_15M"),
    "iluminacion": ("Iluminación", "ACT_NOCTURNO_PISOS", "Revisar la iluminación fuera de horario", "ENERGIA_NOCTURNA"),
    "ventilacion": ("Ventilación", "ACT_REACTIVA_VENT", "Revisar el recargo por energía reactiva", "MULTA_ENERGIA_DESPERDICIADA"),
    "servicios": ("Servicios generales", "ACT_SERVICIOS_BASE", "Revisar cargas fuera de horario", "ENERGIA_NOCTURNA"),
    "no_medido": ("Otras cargas", "", "", ""),
}
PROJECTION_STATUS = "PROYECCIÓN · POR VALIDAR"


def load_active_invoices() -> list[dict[str, Any]]:
    path = settings.data_gold / "invoices_active.json"
    if not path.exists():
        return []
    invoices = json.loads(path.read_text(encoding="utf-8"))
    invoices.sort(key=lambda x: x["ym"])
    return invoices


def load_topology() -> dict[str, Any]:
    path = settings.docs_dir / "topology_map.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def _con() -> duckdb.DuckDBPyConnection:
    return duckdb.connect(database=":memory:")


def _month_telemetry(ym: str) -> dict[str, Any]:
    con = _con()
    monthly_p = str(settings.data_gold / "monthly_metrics.parquet").replace("'", "''")
    row = con.execute(
        f"SELECT ym, sum3_kwh, hvac_kwh, tg_tr1_kwh, tge_tr1_kwh, reactive_culprit_kvarh, "
        f"max_sum3_hp_kw, avg_daily_peak_hp_kw, total_night_kwh, night_avoidable_kwh "
        f"FROM read_parquet('{monthly_p}') WHERE ym = ?",
        [ym],
    ).fetchone()
    if row:
        return {
            "ym": row[0],
            "sum3_kwh": float(row[1]),
            "hvac_kwh": float(row[2]),
            "tg_tr1_kwh": float(row[3]),
            "tge_tr1_kwh": float(row[4]),
            "reactive_culprit_kvarh": float(row[5]),
            "max_sum3_hp_kw": float(row[6]),
            "avg_daily_peak_hp_kw": float(row[7]),
            "total_night_kwh": float(row[8]),
            "night_avoidable_kwh": float(row[9]),
        }
    # Si se sube un recibo de un mes futuro sin CSV, usar el último mes de telemetría disponible como referencia
    last = con.execute(
        f"SELECT ym, sum3_kwh, hvac_kwh, tg_tr1_kwh, tge_tr1_kwh, reactive_culprit_kvarh, "
        f"max_sum3_hp_kw, avg_daily_peak_hp_kw, total_night_kwh, night_avoidable_kwh "
        f"FROM read_parquet('{monthly_p}') ORDER BY ym DESC LIMIT 1"
    ).fetchone()
    return {
        "ym": last[0],
        "sum3_kwh": float(last[1]),
        "hvac_kwh": float(last[2]),
        "tg_tr1_kwh": float(last[3]),
        "tge_tr1_kwh": float(last[4]),
        "reactive_culprit_kvarh": float(last[5]),
        "max_sum3_hp_kw": float(last[6]),
        "avg_daily_peak_hp_kw": float(last[7]),
        "total_night_kwh": float(last[8]),
        "night_avoidable_kwh": float(last[9]),
    }


def compute_forensic_breakdown(
    inv: dict[str, Any],
    base_inv: dict[str, Any],
    tele: dict[str, Any],
    tc: float,
) -> dict[str, Any]:
    """Descompone la factura total en Efecto Mercado Externo vs Desperdicio Recuperable."""
    total_bill_pen = round(inv["total_usd"] * tc + inv["total_pen"], 2)
    base_bill_pen = round(base_inv["total_usd"] * tc + base_inv["total_pen"], 2)

    # Efecto Mercado Puro: diferencia de precio efectivo HP/HFP y potencia aplicado al volumen actual (con IGV)
    delta_hp_usd = (inv["pu_efectivo_hp_usd_mwh"] - base_inv["pu_efectivo_hp_usd_mwh"]) * inv["hp_mwh"]
    delta_hfp_usd = (inv["pu_efectivo_hfp_usd_mwh"] - base_inv["pu_efectivo_hfp_usd_mwh"]) * inv["hfp_mwh"]
    delta_pot_usd = (inv["potencia_pu_usd_kw"] - base_inv["potencia_pu_usd_kw"]) * inv["potencia_hp_kw"]
    delta_energy_market_pen = (delta_hp_usd + delta_hfp_usd + delta_pot_usd) * 1.18 * tc

    # Variación de tarifas reguladas (Peaje principal + AD15/AD6 + FISE)
    delta_peaje_pen = (inv["peaje_principal_pu_pen_kw"] - base_inv["peaje_principal_pu_pen_kw"]) * inv["peaje_principal_kw"] * 1.18
    delta_ad_pen = ((inv["ad15_pu_ctm_kwh"] + inv["ad6_pu_ctm_kwh"]) - (base_inv["ad15_pu_ctm_kwh"] + base_inv["ad6_pu_ctm_kwh"])) / 100.0 * inv["medidor_kwh"] * 1.18
    delta_fise_pen = (inv["fise_pu_ctm_kwh"] - base_inv["fise_pu_ctm_kwh"]) / 100.0 * inv["energia_brg_mwh"] * 1000.0
    efecto_mercado_pen = round(delta_energy_market_pen + delta_peaje_pen + delta_ad_pen + delta_fise_pen, 2)

    efecto_volumen_y_otros_pen = round((total_bill_pen - base_bill_pen) - efecto_mercado_pen, 2)

    # Desperdicio 100% Recuperable (conservador, accionable en el mes):
    # 1. Consumo nocturno evitable en alumbrado (TG-TR1) + 50% de fuerza no crítica (TGE-TR1)
    kwh_hfp_pen = marginal_kwh_hfp_pen(inv, tc)
    kw_hp_pen = marginal_kw_hp_pen(inv, tc, include_vad=False)

    # Descontamos ~5 kW de iluminación de seguridad/vigilancia legítima (5 kW * 8h * 30d = 1,200 kWh para 23:00–07:00)
    evitable_night_kwh = max(tele["night_avoidable_kwh"] - 1200.0, 0.0)
    desperdicio_nocturno_pen = round(evitable_night_kwh * kwh_hfp_pen, 2)
    desperdicio_nocturno_usd = round(desperdicio_nocturno_pen / tc, 2) if tc > 0 else 0.0

    # 2. Exceso de demanda coincidente evitable por escalonamiento de Chillers sobre baseline eficiente (534 kW)
    excess_hp_kw = max(inv["demanda_coincidente_kw"] - 534.0, 0.0)
    # Si ya está cerca de 534 kW (como Setiembre), aún hay ~25 kW de oportunidad por escalonamiento Chiller 1/2
    recoverable_peak_kw = max(excess_hp_kw, 25.0)
    desperdicio_picos_hp_pen = round(recoverable_peak_kw * kw_hp_pen, 2)

    # 3. Multa por energía reactiva inductiva (100% evitable corrigiendo banco en TG-TR2 / TD-FE)
    desperdicio_reactiva_pen = round(inv["reactiva_pen_con_igv"], 2)

    desperdicio_total_pen = round(
        desperdicio_nocturno_pen + desperdicio_picos_hp_pen + desperdicio_reactiva_pen, 2
    )

    covered_pct = round(min((tele["sum3_kwh"] / inv["medidor_kwh"]) * 100.0, 100.0), 1)
    unmetered_pct = round(max(100.0 - covered_pct, 0.0), 1)
    unmetered_kwh = round(max(inv["medidor_kwh"] - tele["sum3_kwh"], 0.0), 0)

    base_operativa_pen = round(
        max(total_bill_pen - max(efecto_mercado_pen, 0.0) - desperdicio_total_pen, 0.0), 2
    )

    return {
        "ym": inv["ym"],
        "label": inv["label"],
        "total_usd": inv["total_usd"],
        "total_pen_raw": inv["total_pen"],
        "total_bill_pen": total_bill_pen,
        "base_bill_pen": base_bill_pen,
        "base_operativa_pen": base_operativa_pen,
        "delta_vs_apr_pen": round(total_bill_pen - base_bill_pen, 2),
        "efecto_mercado_pen": efecto_mercado_pen,
        "efecto_volumen_y_otros_pen": efecto_volumen_y_otros_pen,
        "desperdicio_total_pen": desperdicio_total_pen,
        "desperdicio_nocturno_pen": desperdicio_nocturno_pen,
        "desperdicio_nocturno_usd": desperdicio_nocturno_usd,
        "desperdicio_picos_hp_pen": desperdicio_picos_hp_pen,
        "desperdicio_reactiva_pen": desperdicio_reactiva_pen,
        "evitable_night_kwh": round(evitable_night_kwh, 0),
        "recoverable_peak_kw": round(recoverable_peak_kw, 1),
        "kwh_hfp_pen": kwh_hfp_pen,
        "kw_hp_pen": kw_hp_pen,
        "pu_tabla_usd_mwh": inv["pu_tabla_usd_mwh"],
        "pu_efectivo_hp_usd_mwh": inv["pu_efectivo_hp_usd_mwh"],
        "pu_efectivo_hfp_usd_mwh": inv["pu_efectivo_hfp_usd_mwh"],
        "demanda_coincidente_kw": inv["demanda_coincidente_kw"],
        "demanda_max_hp_kw": inv["demanda_max_hp_kw"],
        "factor_carga": inv["factor_carga"],
        "medidor_kwh": inv["medidor_kwh"],
        "sum3_kwh": round(tele["sum3_kwh"], 0),
        "covered_pct": covered_pct,
        "unmetered_pct": unmetered_pct,
        "unmetered_kwh": unmetered_kwh,
    }


def compute_forecast_30d(
    invoices: list[dict[str, Any]],
    tc: float,
    peak_shaving_kw: float = 0.0,
    night_reduction_pct: float = 0.0,
    reactive_fix_pct: float = 0.0,
    target_monthly_savings_pen: float | None = None,
) -> dict[str, Any]:
    """Proyecta los próximos 30 días usando estacionalidad por día de semana + última tarifa Kallpa."""
    latest_inv = invoices[-1]
    con = _con()
    daily_p = str(settings.data_gold / "daily_series.parquet").replace("'", "''")

    # Usar hasta el último mes de facturas activas para que el forecast refleje Abr-Ago antes de subir Setiembre
    cutoff_ym = latest_inv["ym"]
    rows = con.execute(
        f"""
        WITH recent AS (
            SELECT fecha, dow, sum3_kwh, night_avoidable_kwh
            FROM read_parquet('{daily_p}')
            WHERE ym <= ?
            ORDER BY fecha DESC
            LIMIT 56
        )
        SELECT dow, AVG(sum3_kwh) AS avg_kwh, AVG(night_avoidable_kwh) AS avg_night_kwh, MAX(fecha) AS max_fecha
        FROM recent
        GROUP BY dow
        ORDER BY dow
        """,
        [cutoff_ym],
    ).fetchall()

    max_fecha_row = con.execute(
        f"SELECT MAX(fecha) FROM read_parquet('{daily_p}') WHERE ym <= ?", [cutoff_ym]
    ).fetchone()
    last_date = max_fecha_row[0]

    dow_map = {int(r[0]): (float(r[1]), float(r[2])) for r in rows}
    # Escalar por el factor de cobertura hacia el medidor principal Kallpa (1 / 0.838)
    coverage_scale = latest_inv["medidor_kwh"] / max(
        _month_telemetry(latest_inv["ym"])["sum3_kwh"], 1.0
    )
    kwh_pen = marginal_kwh_hfp_pen(latest_inv, tc)
    kw_hp_pen = marginal_kw_hp_pen(latest_inv, tc, include_vad=False)

    # Costos fijos/potencia mensuales prorrateados en 30 días
    baseline_bill_pen = round(latest_inv["total_usd"] * tc + latest_inv["total_pen"], 2)
    energy_var_total_pen = latest_inv["medidor_kwh"] * kwh_pen
    fixed_and_demand_pen = max(baseline_bill_pen - energy_var_total_pen, 0.0)
    daily_fixed_pen = fixed_and_demand_pen / 30.0

    # Reducción mensual por sliders
    monthly_demand_save_pen = peak_shaving_kw * kw_hp_pen
    monthly_reactive_save_pen = latest_inv["reactiva_pen_con_igv"] * (reactive_fix_pct / 100.0)
    daily_fixed_opt_pen = max(
        (fixed_and_demand_pen - monthly_demand_save_pen - monthly_reactive_save_pen) / 30.0, 0.0
    )

    series = []
    cum_base = 0.0
    cum_opt = 0.0
    for day_idx in range(1, 31):
        d = last_date + timedelta(days=day_idx)
        dow = d.isoweekday()
        sum3_kwh, night_av_kwh = dow_map.get(dow, (6000.0, 140.0))
        med_kwh = sum3_kwh * coverage_scale
        evitable_kwh = max(night_av_kwh - 35.0, 0.0) * (night_reduction_pct / 100.0)
        med_opt_kwh = max(med_kwh - evitable_kwh, 0.0)

        day_base_pen = med_kwh * kwh_pen + daily_fixed_pen
        cum_base += day_base_pen
        if target_monthly_savings_pen is not None:
            cum_opt = max(cum_base - target_monthly_savings_pen * (day_idx / 30.0), 0.0)
        else:
            day_opt_pen = med_opt_kwh * kwh_pen + daily_fixed_opt_pen
            cum_opt += day_opt_pen

        series.append(
            {
                "day": day_idx,
                "date": d.strftime("%d/%m"),
                "baseline_kwh": round(med_kwh, 0),
                "optimized_kwh": round(med_opt_kwh, 0),
                "baseline_cum_pen": round(cum_base, 0),
                "optimized_cum_pen": round(cum_opt, 0),
            }
        )

    final_savings_30d = (
        round(target_monthly_savings_pen, 2)
        if target_monthly_savings_pen is not None
        else round(max(cum_base - cum_opt, 0.0), 2)
    )
    return {
        "base_ym": latest_inv["ym"],
        "base_label": latest_inv["label"],
        "projected_30d_pen": round(cum_base, 2),
        "optimized_30d_pen": round(max(cum_base - final_savings_30d, 0.0), 2),
        "projected_savings_30d_pen": final_savings_30d,
        "series": series,
    }


SIMULATED_SITES_CATALOG: dict[str, dict[str, Any]] = {
    "salaverry": {
        "site_id": "salaverry",
        "name": "Sede Salaverry",
        "city": "Lima",
        "format": "Tienda por Departamentos",
        "data_status": "AUDITADO",
        "is_simulated": False,
        "scale": 1.0,
        "night_mult": 1.0,
        "peak_mult": 1.0,
        "react_mult": 1.0,
        "contracted_kw": 686,
        "top_issue": "Luces encendidas en Piso 2 (23–07 h) y picos simultáneos de aire central",
    },
    "sim_jockey": {
        "site_id": "sim_jockey",
        "name": "Sede Jockey Plaza",
        "city": "Lima",
        "format": "Flagship Retail",
        "data_status": "SIMULADO",
        "is_simulated": True,
        "scale": 1.24,
        "night_mult": 0.88,
        "peak_mult": 1.32,
        "react_mult": 1.15,
        "contracted_kw": 850,
        "top_issue": "Picos de climatización en horario nocturno comercial (18–23 h)",
    },
    "sim_san_miguel": {
        "site_id": "sim_san_miguel",
        "name": "Sede Plaza San Miguel",
        "city": "Lima",
        "format": "Tienda por Departamentos",
        "data_status": "SIMULADO",
        "is_simulated": True,
        "scale": 0.92,
        "night_mult": 1.18,
        "peak_mult": 0.94,
        "react_mult": 0.92,
        "contracted_kw": 620,
        "top_issue": "Iluminación comercial residual fuera de horario en 3 niveles",
    },
    "sim_chiclayo": {
        "site_id": "sim_chiclayo",
        "name": "Sede Real Plaza Chiclayo",
        "city": "Chiclayo",
        "format": "Tienda Regional",
        "data_status": "SIMULADO",
        "is_simulated": True,
        "scale": 0.78,
        "night_mult": 1.25,
        "peak_mult": 0.86,
        "react_mult": 0.76,
        "contracted_kw": 520,
        "top_issue": "Consumo base continuo con tienda cerrada en zonas de exhibición",
    },
    "sim_trujillo": {
        "site_id": "sim_trujillo",
        "name": "Sede Mall Plaza Trujillo",
        "city": "Trujillo",
        "format": "Tienda Regional",
        "data_status": "SIMULADO",
        "is_simulated": True,
        "scale": 0.81,
        "night_mult": 0.94,
        "peak_mult": 1.09,
        "react_mult": 0.84,
        "contracted_kw": 540,
        "top_issue": "Encendido simultáneo de equipos de frío antes del cierre vespertino",
    },
    "sim_arequipa": {
        "site_id": "sim_arequipa",
        "name": "Sede Cayma Arequipa",
        "city": "Arequipa",
        "format": "Tienda Regional",
        "data_status": "SIMULADO",
        "is_simulated": True,
        "scale": 0.74,
        "night_mult": 0.70,
        "peak_mult": 0.82,
        "react_mult": 0.68,
        "contracted_kw": 490,
        "top_issue": "Operación estable con oportunidad moderada en extractores 24/7",
    },
}


def _build_floor_comparison(
    pareto_circuits: list[dict[str, Any]],
    has_september: bool,
    night_mult: float = 1.0,
) -> list[dict[str, Any]]:
    floor_ids = [
        ("td_a1", "Piso 1", "Planta baja y vitrinas"),
        ("td_a2", "Piso 2", "Moda y calzado"),
        ("td_a3", "Piso 3", "Hogar y electro"),
        ("td_a4", "Piso 4", "Áreas administrativas y soporte"),
    ]
    by_id = {c["circuit_id"]: c for c in pareto_circuits}
    items = []
    for cid, label, zone_desc in floor_ids:
        c = by_id.get(cid)
        if not c:
            continue
        night_kw = round(float(c["night_avg_kw"]) * night_mult, 1)
        night_pen = round(float(c["est_night_pen"]) * night_mult, 2)
        total_pen = round(float(c["est_cost_pen"]) * night_mult, 2)
        items.append(
            {
                "circuit_id": cid,
                "floor_label": label,
                "zone_desc": zone_desc,
                "night_avg_kw": night_kw,
                "est_night_pen": night_pen,
                "est_total_pen": total_pen,
                "share_night_pct": 0.0,
                "is_top_offender": False,
                "technical_ref": c["dwg_code"],
                "plain_note": "",
            }
        )

    total_night_kw = sum(i["night_avg_kw"] for i in items) or 1.0
    max_kw = max((i["night_avg_kw"] for i in items), default=0.0)
    for item in items:
        item["share_night_pct"] = round((item["night_avg_kw"] / total_night_kw) * 100.0, 1)
        item["is_top_offender"] = item["night_avg_kw"] == max_kw and max_kw > 0
        if item["is_top_offender"]:
            item["plain_note"] = (
                f"Mayor gasto con tienda cerrada ({item['share_night_pct']}% de la luz nocturna)"
            )
        elif item["circuit_id"] == "td_a1" and has_september and item["night_avg_kw"] >= 6.0:
            item["plain_note"] = "Repunte reciente de encendido nocturno en Piso 1"
        elif item["night_avg_kw"] >= 5.0:
            item["plain_note"] = "Circuito comercial quedando parcialmente encendido"
        else:
            item["plain_note"] = "Iluminación mínima de seguridad / pasillos"
    return items


def _build_business_areas(
    pareto_circuits: list[dict[str, Any]],
    current_forensic: dict[str, Any],
    alum_share: float,
    scale: float = 1.0,
    night_mult: float = 1.0,
    peak_mult: float = 1.0,
    react_mult: float = 1.0,
) -> list[dict[str, Any]]:
    by_id = {c["circuit_id"]: c for c in pareto_circuits}
    total_bill = float(current_forensic["total_bill_pen"]) or 1.0

    def _sub(cid: str, label: str, extra_scale: float = 1.0) -> dict[str, Any] | None:
        c = by_id.get(cid)
        if not c:
            return None
        cost = round(float(c["est_cost_pen"]) * extra_scale, 2)
        night_kw = round(float(c["night_avg_kw"]) * scale, 1)
        bad_pf = 0 < float(c["avg_pf"]) < 0.85
        return {
            "id": cid,
            "name": label,
            "cost_pen": cost,
            "night_avg_kw": night_kw,
            "status": "critical" if (bad_pf or night_kw >= 8.0) else ("warning" if night_kw >= 3.0 else "ok"),
            "technical_ref": c["dwg_code"],
        }

    # Prorrateo exacto del presupuesto medido sobre la factura total del mes (cero desfase con no_medido)
    covered_ratio = min(max(float(current_forensic["covered_pct"]) / 100.0, 0.0), 1.0)
    measured_budget = round(total_bill * covered_ratio, 2)
    unmetered_cost = round(total_bill - measured_budget, 2)

    vent_c = by_id.get("tf_vm")
    vent_kwh = float(vent_c["total_kwh"]) if vent_c else 0.0
    hvac_feeder = by_id.get("tg_tr2_hvac")
    hvac_kwh = max((float(hvac_feeder["total_kwh"]) if hvac_feeder else 0.0) - vent_kwh, 0.0)
    alum_feeder = by_id.get("tg_tr1_alum")
    alum_kwh = float(alum_feeder["total_kwh"]) if alum_feeder else 0.0
    serv_feeder = by_id.get("tge_tr1")
    serv_kwh = float(serv_feeder["total_kwh"]) if serv_feeder else 0.0

    measured_kwh_sum = max(hvac_kwh + alum_kwh + vent_kwh + serv_kwh, 1.0)
    vent_cost = round(measured_budget * (vent_kwh / measured_kwh_sum), 2)
    hvac_total = round(measured_budget * (hvac_kwh / measured_kwh_sum), 2)
    alum_cost = round(measured_budget * (alum_kwh / measured_kwh_sum), 2)
    serv_cost = round(max(measured_budget - vent_cost - hvac_total - alum_cost, 0.0), 2)

    # Escala proporcional para los sub-equipos de modo que reflejen costo integral proporcional en S/
    kwh_hfp = max(float(current_forensic["kwh_hfp_pen"]), 0.01)
    equip_bill_mult = measured_budget / max(measured_kwh_sum * kwh_hfp, 1.0)

    peak_save = round(float(current_forensic["desperdicio_picos_hp_pen"]), 2)
    illum_save = round(float(current_forensic["desperdicio_nocturno_pen"]) * alum_share, 2)
    serv_save = round(float(current_forensic["desperdicio_nocturno_pen"]) * (1.0 - alum_share), 2)
    react_save = round(float(current_forensic["desperdicio_reactiva_pen"]), 2)

    areas = [
        {
            "area_id": "climatizacion",
            "name": "Aire Acondicionado y Frío",
            "subtitle": "Climatización central, manejadoras y bombas de agua helada",
            "cost_pen": hvac_total,
            "share_pct": round((hvac_total / total_bill) * 100.0, 1),
            "status": "warning",
            "plain_headline": "Encendido simultáneo en horario nocturno comercial eleva la tarifa fija",
            "plain_diagnosis": "Cuando los dos equipos centrales arrancan a la vez entre las 6:00 p.m. y 11:00 p.m., generan un pico de 15 minutos que encarece todo el recibo del mes.",
            "plain_strategy": "Escalonar automáticamente el segundo enfriador 15–20 minutos en horario crítico sin afectar la temperatura de tienda.",
            "monthly_savings_pen": peak_save,
            "annual_savings_pen": round(peak_save * 12, 2),
            "technical_ref": "TG-TR2 / CHILL1 + CHILL2",
            "equipment_list": [x for x in [
                _sub("chiller_1", "Enfriador Central 1", equip_bill_mult),
                _sub("chiller_2", "Enfriador Central 2", equip_bill_mult),
                _sub("tf_umas_1", "Climatización Pisos (Manejadora 1)", equip_bill_mult),
                _sub("tf_umas_2", "Climatización Pisos (Manejadora 2)", equip_bill_mult),
                _sub("tf_bahs", "Bombas Secundarias Agua Helada", equip_bill_mult),
                _sub("tf_bahp", "Bombas Primarias Agua Helada", equip_bill_mult),
                _sub("subtd_tf_aa1", "Aire Acondicionado Complementario", equip_bill_mult),
            ] if x],
        },
        {
            "area_id": "iluminacion",
            "name": "Iluminación de Tienda (Pisos 1–4)",
            "subtitle": "Luces comerciales, exhibidores y zonas comunes por nivel",
            "cost_pen": alum_cost,
            "share_pct": round((alum_cost / total_bill) * 100.0, 1),
            "status": "critical",
            "plain_headline": "Consumo continuo con tienda cerrada (11:00 p.m. – 7:00 a.m.)",
            "plain_diagnosis": "Piso 2 concentra la mayor carga nocturna de luminarias activas fuera de horario comercial, dejando margen inmediato de recorte.",
            "plain_strategy": "Programar apagado automático desde las 11:00 p.m. dejando solo el circuito mínimo de seguridad y vigilancia.",
            "monthly_savings_pen": illum_save,
            "annual_savings_pen": round(illum_save * 12, 2),
            "technical_ref": "TG-TR1 / TD-A1..TD-A4",
            "equipment_list": [x for x in [
                _sub("td_a2", "Iluminación Piso 2", equip_bill_mult),
                _sub("td_a1", "Iluminación Piso 1", equip_bill_mult),
                _sub("td_a3", "Iluminación Piso 3", equip_bill_mult),
                _sub("td_a4", "Iluminación Piso 4 y Áreas Comunes", equip_bill_mult),
            ] if x],
        },
        {
            "area_id": "ventilacion",
            "name": "Ventilación y Extractores 24/7",
            "subtitle": "Motores de renovación de aire y extracción continua",
            "cost_pen": vent_cost,
            "share_pct": round((vent_cost / total_bill) * 100.0, 1),
            "status": "critical",
            "plain_headline": "Genera multa mensual por energía mal aprovechada (descalibración)",
            "plain_diagnosis": "Opera de forma continua con baja eficiencia eléctrica, originando penalidades directas en la factura mensual.",
            "plain_strategy": "Recalibrar equipo de compensación en cuarto eléctrico y apagar extracción no esencial en horario nocturno.",
            "monthly_savings_pen": react_save,
            "annual_savings_pen": round(react_save * 12, 2),
            "technical_ref": "TF-VM / TG-TR2",
            "equipment_list": [x for x in [
                _sub("tf_vm", "Extractores y Ventilación Mecánica", equip_bill_mult),
            ] if x],
        },
        {
            "area_id": "servicios",
            "name": "Cajas, Escaleras y Servicios",
            "subtitle": "Ascensores, escaleras mecánicas, cisterna y fuerza operativa",
            "cost_pen": serv_cost,
            "share_pct": round((serv_cost / total_bill) * 100.0, 1),
            "status": "warning",
            "plain_headline": "Cargas base nocturnas evitables al cierre de operación",
            "plain_diagnosis": "Equipos auxiliares y servicios mantienen demanda nocturna por encima del mínimo operativo de madrugada.",
            "plain_strategy": "Apagar circuitos no críticos al cierre diario conservando únicamente servidores, cámaras y seguridad.",
            "monthly_savings_pen": serv_save,
            "annual_savings_pen": round(serv_save * 12, 2),
            "technical_ref": "TGE-TR1 / TD-FE",
            "equipment_list": [x for x in [
                _sub("td_fe", "Fuerza Estabilizada, Cajas y TI", equip_bill_mult),
                _sub("tge_tr1", "Servicios Generales y Transporte Vertical", equip_bill_mult),
            ] if x],
        },
        {
            "area_id": "no_medido",
            "name": "Otros equipos sin medidor individual",
            "subtitle": "Diferencia transparente contra medidor principal de facturación",
            "cost_pen": unmetered_cost,
            "share_pct": round(100.0 - round((vent_cost / total_bill) * 100.0, 1) - round((hvac_total / total_bill) * 100.0, 1) - round((alum_cost / total_bill) * 100.0, 1) - round((serv_cost / total_bill) * 100.0, 1), 1),
            "status": "ok",
            "plain_headline": f"Representa el {current_forensic['unmetered_pct']}% restante de la factura total",
            "plain_diagnosis": "Corresponde a cargas menores o derivaciones sin sensor dedicado; Zeia las reporta explícitamente para garantizar cuadre exacto contra el recibo.",
            "plain_strategy": "Si la gerencia desea desagregarlo en piloto fase 2, se añade 1 medidor adicional en tablero secundario.",
            "monthly_savings_pen": 0.0,
            "annual_savings_pen": 0.0,
            "technical_ref": f"Cargas no sub-medidas (~{current_forensic['unmetered_pct']}%)",
            "equipment_list": [],
        },
    ]
    return areas


def compute_chain_projection(
    monthly_savings_1_site: float,
    num_sites: int,
    audited_sites_count: int = 1,
) -> dict[str, Any]:
    """Proyección segmentada por arquetipos (20% Grande · 50% Estándar · 30% Compacto)."""
    base_annual_1 = max(monthly_savings_1_site, 0.0) * 12.0
    if num_sites <= 1:
        annual_base = round(base_annual_1, 2)
        return {
            "num_sites": 1,
            "audited_sites_count": audited_sites_count,
            "modeled_sites_count": 0,
            "annual_savings_pen": annual_base,
            "annual_range_low_pen": round(annual_base * 0.85, 2),
            "annual_range_high_pen": round(annual_base * 1.15, 2),
            "archetype_mix": [
                {"archetype": "Sede Base", "count": 1, "multiplier": 1.0, "annual_savings_pen": annual_base}
            ],
        }

    n_grande = round(num_sites * 0.20)
    n_compacto = round(num_sites * 0.30)
    n_mediano = max(num_sites - n_grande - n_compacto, 0)

    sav_grande = round(n_grande * base_annual_1 * 1.24, 2)
    sav_mediano = round(n_mediano * base_annual_1 * 1.00, 2)
    sav_compacto = round(n_compacto * base_annual_1 * 0.76, 2)
    annual_base = round(sav_grande + sav_mediano + sav_compacto, 2)

    return {
        "num_sites": num_sites,
        "audited_sites_count": min(audited_sites_count, num_sites),
        "modeled_sites_count": max(num_sites - audited_sites_count, 0),
        "annual_savings_pen": annual_base,
        "annual_range_low_pen": round(annual_base * 0.78, 2),
        "annual_range_high_pen": round(annual_base * 1.18, 2),
        "archetype_mix": [
            {"archetype": "Formato Grande (+24%)", "count": n_grande, "multiplier": 1.24, "annual_savings_pen": sav_grande},
            {"archetype": "Formato Estándar (Base)", "count": n_mediano, "multiplier": 1.00, "annual_savings_pen": sav_mediano},
            {"archetype": "Formato Compacto (-24%)", "count": n_compacto, "multiplier": 0.76, "annual_savings_pen": sav_compacto},
        ],
    }


def _build_savings_ledger(
    current_forensic: dict[str, Any],
    floor_comparison: list[dict[str, Any]],
    alum_share: float,
    data_status: str,
    has_september: bool,
    approved_map: dict[str, bool] | None = None,
) -> list[dict[str, Any]]:
    top_floor = next((f for f in floor_comparison if f["is_top_offender"]), None)
    floor_label = top_floor["floor_label"] if top_floor else "Piso 2"
    floor_kw = top_floor["night_avg_kw"] if top_floor else 8.8
    sep_suffix = " (con alza reciente en Piso 1)" if has_september else ""

    illum_pen = round(float(current_forensic["desperdicio_nocturno_pen"]) * alum_share, 2)
    serv_pen = round(float(current_forensic["desperdicio_nocturno_pen"]) * (1.0 - alum_share), 2)
    peak_pen = round(float(current_forensic["desperdicio_picos_hp_pen"]), 2)
    react_pen = round(float(current_forensic["desperdicio_reactiva_pen"]), 2)
    kw_hp = float(current_forensic["kw_hp_pen"])
    approvals = approved_map or {}

    ledger = [
        {
            "action_id": "ACT_PEAK_CHILLERS",
            "area_id": "climatizacion",
            "area_name": "Aire Acondicionado y Frío",
            "title": "Evitar encendido simultáneo de los 2 aires centrales en horario crítico",
            "tariff_axis": "DEMANDA_HORA_PUNTA_15M",
            "tariff_badge": "Pico crítico 15 min (6–11 p.m.)",
            "event_impact_text": f"Evitar 1 solo pico de 15 min ahorra ~S/ {kw_hp:,.0f}/kW en toda la factura del mes",
            "automation_control": "Regla automática Zeia: escalonar 20 min el segundo enfriador cuando la sede supera 465 kW",
            "monthly_savings_pen": peak_pen,
            "annual_savings_pen": round(peak_pen * 12, 2),
            "technical_ref": "TG-TR2 / CHILL1+CHILL2",
            "data_status": data_status,
            "approved": bool(approvals.get("ACT_PEAK_CHILLERS", False)),
        },
        {
            "action_id": "ACT_REACTIVA_VENT",
            "area_id": "ventilacion",
            "area_name": "Ventilación y Extractores",
            "title": "Eliminar multa mensual por equipos de ventilación descalibrados 24/7",
            "tariff_axis": "MULTA_ENERGIA_DESPERDICIADA",
            "tariff_badge": "Multa mensual evitable",
            "event_impact_text": f"Penalidad recurrente en recibo: S/ {react_pen:,.0f} todos los meses si no se corrige",
            "automation_control": "Calibración de equipo de compensación + apagado de extracción no esencial tras el cierre",
            "monthly_savings_pen": react_pen,
            "annual_savings_pen": round(react_pen * 12, 2),
            "technical_ref": "TF-VM / TG-TR2",
            "data_status": data_status,
            "approved": bool(approvals.get("ACT_REACTIVA_VENT", False)),
        },
        {
            "action_id": "ACT_NOCTURNO_PISOS",
            "area_id": "iluminacion",
            "area_name": "Iluminación de Tienda",
            "title": f"Corte automático nocturno liderado por {floor_label}{sep_suffix}",
            "tariff_axis": "ENERGIA_NOCTURNA",
            "tariff_badge": "Energía fuera de horario (23–07 h)",
            "event_impact_text": f"~S/ {illum_pen / 30:,.0f} por noche desperdiciados · {floor_kw} kW continuos en {floor_label}",
            "automation_control": "Encendido/apagado programado 11:00 p.m.–7:00 a.m. conservando solo luces de vigilancia",
            "monthly_savings_pen": illum_pen,
            "annual_savings_pen": round(illum_pen * 12, 2),
            "technical_ref": "TG-TR1 / TD-A2",
            "data_status": data_status,
            "approved": bool(approvals.get("ACT_NOCTURNO_PISOS", False)),
        },
        {
            "action_id": "ACT_SERVICIOS_BASE",
            "area_id": "servicios",
            "area_name": "Cajas y Servicios Generales",
            "title": "Reducir carga residual en zonas operativas y fuerzas con tienda cerrada",
            "tariff_axis": "ENERGIA_NOCTURNA",
            "tariff_badge": "Energía fuera de horario (23–07 h)",
            "event_impact_text": f"~S/ {serv_pen / 30:,.0f} por noche en circuitos operativos fuera de horario",
            "automation_control": "Apagado escalonado de fuerza no esencial al cierre manteniendo TI, cámaras y frío crítico",
            "monthly_savings_pen": serv_pen,
            "annual_savings_pen": round(serv_pen * 12, 2),
            "technical_ref": "TGE-TR1 / TD-FE",
            "data_status": data_status,
            "approved": bool(approvals.get("ACT_SERVICIOS_BASE", False)),
        },
    ]
    ledger.sort(key=lambda x: -x["monthly_savings_pen"])
    return ledger


_SHORT_MONTHS = ("Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul", "Ago", "Sep", "Oct", "Nov", "Dic")


def _month_label(ym: str, fallback: str | None = None) -> str:
    if ym and len(ym) == 7 and ym[4] == "-" and ym[:4].isdigit() and ym[5:7].isdigit():
        month_num = int(ym[5:7])
        if 1 <= month_num <= 12:
            return f"{_SHORT_MONTHS[month_num - 1]} {ym[:4]}"
    return fallback or ym


def _reference_breakdown(invoice: dict, base: dict, tc: float) -> dict:
    usd = invoice.get("total_usd", 0)
    pen = invoice.get("total_pen", 0)
    total = round(pen + usd * tc, 2)
    base_total = round(base.get("total_pen", 0) + base.get("total_usd", 0) * tc, 2)
    energy = invoice.get("medidor_kwh", 0)
    night_fraction = sum(FALLBACK_REFERENCE_PROFILE["hourly"][:7]) + FALLBACK_REFERENCE_PROFILE["hourly"][23]
    night_kwh = energy * night_fraction * FALLBACK_REFERENCE_PROFILE["avoidable_night_share"]
    priced = "brg_factor" in invoice
    energy_price = marginal_kwh_hfp_pen(invoice, tc) if priced else (total / energy if energy else 0)
    peak_price = marginal_kw_hp_pen(invoice, tc) if priced else 0
    demand = invoice.get("demanda_coincidente_kw", 0)
    recoverable_peak = demand * FALLBACK_REFERENCE_PROFILE["recoverable_peak_share"] if peak_price else 0
    reactive = round(min(max(invoice.get("reactiva_pen_con_igv", 0) + invoice.get("reactive_usd", 0) * tc, 0), total), 2)
    night = round(min(max(night_kwh * energy_price, 0), total - reactive), 2)
    peak = round(min(max(recoverable_peak * peak_price, 0), max(total - reactive - night, 0)), 2)
    market = 0.0
    if priced and "brg_factor" in base:
        for band in ("hp", "hfp"):
            price = f"pu_efectivo_{band}_usd_mwh"
            market += (invoice[price] - base[price]) * invoice[f"{band}_mwh"] * 1.18 * tc
    waste = round(night + peak + reactive, 2)
    return {
        "ym": invoice.get("ym", ""), "label": _month_label(invoice.get("ym", ""), invoice.get("label", "")), "total_usd": usd, "total_pen_raw": pen,
        "total_bill_pen": total, "base_bill_pen": base_total,
        "base_operativa_pen": round(max(total - max(market, 0) - waste, 0), 2),
        "delta_vs_apr_pen": round(total - base_total, 2), "efecto_mercado_pen": round(market, 2),
        "efecto_volumen_y_otros_pen": round(total - base_total - market, 2), "desperdicio_total_pen": waste,
        "desperdicio_nocturno_pen": night,
        "desperdicio_nocturno_usd": round(night / tc, 2) if tc > 0 else 0.0,
        "desperdicio_picos_hp_pen": peak, "desperdicio_reactiva_pen": reactive,
        "reactive_billed_kvarh": invoice.get("reactiva_kvarh"),
        "reactive_billed_pen": invoice.get("reactiva_pen_con_igv"),
        "evitable_night_kwh": round(night / energy_price, 2) if energy_price > 0 else 0,
        "recoverable_peak_kw": round(peak / peak_price, 2) if peak_price > 0 else 0,
        "kwh_hfp_pen": round(energy_price, 4), "kw_hp_pen": peak_price,
        "pu_tabla_usd_mwh": invoice.get("pu_tabla_usd_mwh", 0),
        "pu_efectivo_hp_usd_mwh": invoice.get("pu_efectivo_hp_usd_mwh", 0),
        "pu_efectivo_hfp_usd_mwh": invoice.get("pu_efectivo_hfp_usd_mwh", 0),
        "demanda_coincidente_kw": demand, "demanda_max_hp_kw": invoice.get("demanda_max_hp_kw", 0),
        "factor_carga": invoice.get("factor_carga", 0), "medidor_kwh": energy,
        "sum3_kwh": 0, "covered_pct": 0, "unmetered_pct": 100 if energy else 0, "unmetered_kwh": energy,
    }


def reference_forecast(current: dict, savings: float, kwh_saved: float = 0) -> dict:
    total = current["total_bill_pen"]
    energy = current["medidor_kwh"]
    savings = min(max(savings, 0), total)
    series = []
    if current["ym"]:
        year, month = map(int, current["ym"].split("-"))
        end = date(year, month, monthrange(year, month)[1])
        series = [
            {"day": day, "date": str(end + timedelta(days=day)),
             "baseline_kwh": round(energy / 30, 2), "optimized_kwh": round(max(energy - kwh_saved, 0) / 30, 2),
             "baseline_cum_pen": round(total * day / 30, 2),
             "optimized_cum_pen": round((total - savings) * day / 30, 2)}
            for day in range(1, 31)
        ]
    return {"base_ym": current["ym"], "base_label": current["label"], "projected_30d_pen": total,
            "optimized_30d_pen": round(total - savings, 2), "projected_savings_30d_pen": round(savings, 2),
            "series": series}


def _available_sites(sites: list[dict]) -> list[dict]:
    return [
        {"site_id": site["site_id"], "name": site["name"], "data_status": site.get("data_status", PROJECTION_STATUS), "is_simulated": False,
         "archetype_label": ARCHETYPE_BENCHMARKS[site["archetype"]]["label"]}
        for site in sites
    ]


def _hourly_zone(hour: int) -> str:
    if hour >= 23 or hour < 7:
        return "Puertas Cerradas"
    if 18 <= hour <= 22:
        return "Hora Punta"
    return "Operación"


def _compute_circuit_anomalies_30pct(
    current_rows: list[dict[str, Any]],
    previous_rows: list[dict[str, Any]],
    ym: str,
    prev_ym: str,
    *,
    unit: str = "kWh/día",
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Regla +30 %: compara el consumo de cada circuito/equipo contra el promedio del mes anterior + 30 %."""
    prev_by_id = {row["circuit_id"]: row for row in previous_rows}
    alerts: list[dict[str, Any]] = []
    anomalies: list[dict[str, Any]] = []
    for row in current_rows:
        cid = row["circuit_id"]
        prev = prev_by_id.get(cid)
        if not prev:
            continue
        prev_avg = float(prev.get("consumption") or 0.0)
        curr_val = float(row.get("consumption") or 0.0)
        if prev_avg <= 0.0:
            continue
        threshold = round(prev_avg * 1.30, 2)
        if curr_val > prev_avg * 1.30:
            variacion = round(((curr_val / prev_avg) - 1.0) * 100.0, 1)
            severity = "CRITICA" if variacion >= 60.0 else "ALTA"
            name = row["friendly_name"]
            code = row.get("circuit_code") or cid
            dwg_code = row.get("dwg_code") or code
            board = row.get("tablero") or "Tablero General"
            msg = (
                f"{name} ({code}) registró {curr_val:,.2f} {unit} frente a "
                f"{prev_avg:,.2f} {unit} del mes anterior ({prev_ym}), superando el umbral +30 % "
                f"({threshold:,.2f} {unit}, +{variacion} %)."
            )
            alerts.append({
                "circuit_id": cid,
                "circuit_code": code,
                "friendly_name": name,
                "area_id": row.get("area_id", ""),
                "ym": ym,
                "previous_ym": prev_ym,
                "consumo_actual": round(curr_val, 2),
                "promedio_mes_anterior": round(prev_avg, 2),
                "umbral_30_pct": threshold,
                "variacion_pct": variacion,
                "unit": unit,
                "severity": severity,
                "message": msg,
            })
            anomalies.append({
                "anomaly_id": f"ANOM_30PCT_{ym.replace('-', '')}_{cid}",
                "ym": ym,
                "event_date": f"{ym} (vs. {prev_ym})",
                "category": "SOBRECONSUMO_30",
                "billing_scope": "MENSUAL",
                "severity": severity,
                "circuit_id": cid,
                "friendly_name": name,
                "dwg_code": dwg_code,
                "tablero": board,
                "time_window": "Mensual vs. mes anterior (+30 %)",
                "metric_kw": round(curr_val, 2),
                "wasted_kwh": round(max(float(row.get("energy_kwh") or 0.0) - float(prev.get("energy_kwh") or 0.0), 0.0), 1),
                "est_impact_pen": round(float(row.get("est_impact_pen") or 0.0), 2),
                "title": f"{name} superó el umbral +30 % (+{variacion} %)",
                "business_summary": msg,
                "action_steps": f"Auditar horario de operación y carga conectada en {name} ({dwg_code}).",
            })
    alerts.sort(key=lambda item: -item["variacion_pct"])
    anomalies.sort(key=lambda item: -item["metric_kw"])
    return alerts, anomalies


def _compute_closed_doors_analysis(
    circuits_list: list[dict[str, Any]],
    tc: float,
    energy_price: float,
    total_night_kwh: float,
    evitable_night_kwh: float,
    avoidable_night_pen: float,
) -> dict[str, Any]:
    """Consumo Fantasma / Nocturno (23:00 a 07:00) en Iluminación y Aire Acondicionado, en S/ y US$."""
    area_labels = {"iluminacion": "Iluminación", "climatizacion": "Aire Acondicionado"}
    analyzed: list[dict[str, Any]] = []
    for c in circuits_list:
        area_id = c.get("area_id", "")
        if area_id not in area_labels:
            continue
        night_kwh = float(c.get("night_kwh") or 0.0)
        if night_kwh <= 0.0:
            continue
        energy_kwh = float(c.get("energy_kwh") or 0.0)
        night_avg_kw = float(c.get("night_avg_kw") or 0.0)
        night_share = round(100.0 * night_kwh / energy_kwh, 1) if energy_kwh > 0 else 0.0
        est_pen = round(night_kwh * energy_price, 2) if energy_price > 0 else 0.0
        est_usd = round(est_pen / tc, 2) if tc > 0 else 0.0
        is_high = (night_avg_kw >= 5.0) or (night_share >= 20.0)
        analyzed.append({
            "circuit_id": c["circuit_id"],
            "circuit_code": c.get("circuit_code") or c["circuit_id"],
            "friendly_name": c["friendly_name"],
            "area_id": area_id,
            "area_label": area_labels[area_id],
            "night_kwh": round(night_kwh, 1),
            "night_avg_kw": round(night_avg_kw, 2),
            "night_share_pct": night_share,
            "est_night_pen": est_pen,
            "est_night_usd": est_usd,
            "is_high": is_high,
        })
    analyzed.sort(key=lambda item: -item["night_kwh"])
    high_circuits = [item for item in analyzed if item["is_high"]]
    lighting_high = any(item["area_id"] == "iluminacion" for item in high_circuits)
    hvac_high = any(item["area_id"] == "climatizacion" for item in high_circuits)

    total_night_pen = round(total_night_kwh * energy_price, 2) if (total_night_kwh > 0 and energy_price > 0) else round(avoidable_night_pen, 2)
    total_night_usd = round(total_night_pen / tc, 2) if tc > 0 else 0.0
    cost_pen = round(avoidable_night_pen, 2) if avoidable_night_pen > 0 else total_night_pen
    cost_usd = round(cost_pen / tc, 2) if tc > 0 else 0.0

    flagged = []
    if lighting_high:
        flagged.append("Iluminación")
    if hvac_high:
        flagged.append("Aire Acondicionado")
    if flagged:
        summary_text = (
            f"Con la tienda cerrada (23:00 a 07:00) se queman S/ {cost_pen:,.2f} (US$ {cost_usd:,.2f}) al mes, "
            f"con consumo alto en {' y '.join(flagged)}."
        )
    elif cost_pen > 0:
        summary_text = (
            f"Consumo nocturno (23:00 a 07:00) estimado en S/ {cost_pen:,.2f} (US$ {cost_usd:,.2f}) al mes."
        )
    else:
        summary_text = "Sin consumo nocturno alto detectado entre 23:00 y 07:00."

    return {
        "window": "23:00 a 07:00",
        "window_label": "11:00 PM a 7:00 AM",
        "night_kwh": round(total_night_kwh, 1),
        "evitable_night_kwh": round(evitable_night_kwh, 1),
        "cost_pen": cost_pen,
        "cost_usd": cost_usd,
        "total_night_energy_pen": total_night_pen,
        "total_night_energy_usd": total_night_usd,
        "lighting_high_night": lighting_high,
        "hvac_high_night": hvac_high,
        "high_consumption_circuits": high_circuits,
        "summary_text": summary_text,
    }


def _compute_peak_demand_hp(
    peak_hp_raw: dict[str, Any] | None,
    circuits_meta: dict[str, dict[str, Any]],
    current_forensic: dict[str, Any],
    invoice: dict[str, Any] | None,
    contracted_kw: float,
    tc: float,
    scale: float = 1.0,
) -> dict[str, Any]:
    """Picos de Potencia en Hora Punta (18:00 a 23:00) y dispositivos responsables."""
    if peak_hp_raw and peak_hp_raw.get("peak_kw", 0) > 0:
        peak_kw = round(float(peak_hp_raw["peak_kw"]) * scale, 2)
        peak_ts = peak_hp_raw.get("peak_timestamp")
        devices = []
        for dev in peak_hp_raw.get("devices", []):
            code = dev.get("circuit_code") or dev.get("circuit_id") or ""
            meta = circuits_meta.get(code, {})
            devices.append({
                "circuit_id": meta.get("circuit_id", code),
                "circuit_code": meta.get("raw_code", code),
                "friendly_name": meta.get("friendly_name", dev.get("friendly_name", code)),
                "area_id": meta.get("area_id", dev.get("area_id", "")),
                "kw": round(float(dev["kw"]) * scale, 2),
                "share_pct": float(dev.get("share_pct") or 0.0),
            })
    else:
        inv = invoice or {}
        peak_kw = round(float(current_forensic.get("demanda_max_hp_kw") or current_forensic.get("demanda_coincidente_kw") or 0.0), 2)
        peak_ts = inv.get("demanda_max_hp_ts") or inv.get("demanda_coincidente_ts") or None
        devices = []

    kw_hp_pen = round(float(current_forensic.get("kw_hp_pen") or 0.0), 2)
    kw_hp_usd = round(kw_hp_pen / tc, 2) if tc > 0 else 0.0
    est_billing_pen = round(peak_kw * kw_hp_pen, 2) if kw_hp_pen > 0 else 0.0
    est_billing_usd = round(est_billing_pen / tc, 2) if tc > 0 else 0.0
    rec_kw = round(float(current_forensic.get("recoverable_peak_kw") or 0.0), 1)
    rec_pen = round(float(current_forensic.get("desperdicio_picos_hp_pen") or 0.0), 2)
    rec_usd = round(rec_pen / tc, 2) if tc > 0 else 0.0

    return {
        "window": "18:00 a 23:00",
        "window_label": "6:00 PM a 11:00 PM (Hora Punta Perú)",
        "peak_kw": peak_kw,
        "peak_timestamp": peak_ts,
        "contracted_kw": round(float(contracted_kw or 0.0), 1),
        "kw_hp_pen": kw_hp_pen,
        "kw_hp_usd": kw_hp_usd,
        "est_peak_billing_pen": est_billing_pen,
        "est_peak_billing_usd": est_billing_usd,
        "recoverable_peak_kw": rec_kw,
        "recoverable_peak_pen": rec_pen,
        "recoverable_peak_usd": rec_usd,
        "devices": devices,
        "impact_explanation": (
            "En Perú, la Hora Punta (18:00 a 23:00) define el cobro mensual de potencia del recibo. "
            "Cuando varios equipos arrancan simultáneamente en un mismo bloque de 15 minutos, "
            "ese pico simultáneo infla hasta 5 veces el costo de potencia frente a una operación escalonada."
        ),
    }


def _peak_hp_from_silver_bytes(parquet_bytes: bytes, ym: str) -> dict[str, Any] | None:
    with TemporaryDirectory() as directory:
        path = Path(directory) / "silver.parquet"
        path.write_bytes(parquet_bytes)
        with duckdb.connect() as con:
            rows = con.execute("""
                WITH hp AS (
                    SELECT ts15, sum(if(included_in_total, avg_kw, 0)) AS site_kw
                    FROM read_parquet(?)
                    WHERE strftime(ts15, '%Y-%m') = ? AND date_part('hour', ts15) BETWEEN 18 AND 22
                    GROUP BY 1
                ),
                max_hp AS (
                    SELECT ts15 AS peak_ts, site_kw AS peak_kw
                    FROM hp
                    ORDER BY site_kw DESC, ts15 ASC
                    LIMIT 1
                )
                SELECT strftime(m.peak_ts, '%Y-%m-%d %H:%M'), round(m.peak_kw, 2),
                       s.circuit_code, s.area_id, round(s.avg_kw, 2),
                       NOT EXISTS (
                           SELECT 1 FROM read_parquet(?) c
                           WHERE c.ts15 = s.ts15 AND c.parent_code = s.circuit_code
                       ) AS is_leaf
                FROM max_hp m
                JOIN read_parquet(?) s ON s.ts15 = m.peak_ts
                WHERE s.avg_kw > 0
                  AND s.circuit_code NOT IN ('ttatr1', 'ttatr1normal', 'ttatr1emergencia')
                ORDER BY s.avg_kw DESC
            """, [str(path), ym, str(path), str(path)]).fetchall()
    if not rows:
        return None
    peak_ts, peak_kw = rows[0][0], float(rows[0][1])
    leaf = [(r[2], r[3], float(r[4])) for r in rows if r[5]]
    chosen = leaf or [(r[2], r[3], float(r[4])) for r in rows]
    return {
        "peak_kw": round(peak_kw, 2),
        "peak_timestamp": peak_ts,
        "window": "18:00 a 23:00",
        "devices": [
            {"circuit_code": code, "area_id": area_id, "kw": round(kw, 2),
             "share_pct": round(100 * kw / peak_kw, 1) if peak_kw > 0 else 0.0}
            for code, area_id, kw in chosen
        ],
    }


def _owned_dashboard(owner: str, site_id: str | None, tc: float, month: str | None,
                     include_agent_data: bool = False) -> dict:
    sites = storage.list_sites(owner)
    if site_id is not None:
        site = next((row for row in sites if row["site_id"] == site_id), None)
        if site is None:
            raise SiteNotFound
    else:
        site = next(iter(sites), {})
    resolved = site.get("site_id", "")
    invoices = [row["payload"] for row in storage.invoices(owner, resolved)] if site else []
    summary = site.get("history_summary", {})
    replay = (historical_replay.view(owner, resolved)
              if site and not telemetry_publisher.uses_dataset(site) and resolved not in telemetry_publisher.configured_sites()
              else None)
    published = replay or (telemetry_publisher.site_history(site) if site else None)
    replay_floors = {}
    if published:
        replay_month = historical_replay.MONTH
        visible = published["summary"]
        power_quality = summary.get("months", {}).get(replay_month, {}).get("power_quality")
        previous = {ym: values for ym, values in summary.get("months", {}).items() if ym < replay_month}
        summary = {**summary, "months": {**previous, **visible["months"]}}
        invoices = historical_replay.visible_invoices(invoices, published["closed"])
        if published["closed"] and replay_month in summary["months"] and power_quality is not None:
            summary["months"][replay_month] = {**summary["months"][replay_month], "power_quality": power_quality}
        site = {**site, "history_summary": summary}
        replay_floors = visible["floors"]
        month = month if month and month < replay_month else replay_month
    periods = set(summary.get("months", {}))
    if published:
        periods.add(historical_replay.MONTH)
    invoice_periods = {invoice["ym"] for invoice in invoices}
    if not month and periods:
        month = max(periods | invoice_periods)
    historical_only = month in periods and month not in invoice_periods
    if historical_only:
        label = _month_label(month)
        invoices = sorted([*invoices, {"ym": month, "label": label}], key=lambda row: row["ym"])
    dashboard = _reference_dashboard(site, invoices, storage.approvals(owner, resolved) if site else {},
                                    _available_sites(sites), tc, month)
    if settings.ADMIN_USER_IDS.strip():
        dashboard["managed_onboarding"] = True
    if include_agent_data:
        dashboard["agent_data"] = {
            "invoices": [invoice for invoice in invoices if invoice["ym"] in invoice_periods],
            "history": summary.get("months", {}),
            "catalog": storage.circuits(owner, resolved) if site else [],
            "events": summary.get("events", []),
        }
    if historical_only:
        dashboard["has_invoice"] = False
        dashboard["monthly_forensic"] = [row for row in dashboard["monthly_forensic"] if row["ym"] in invoice_periods]
    labels = {period["ym"]: period["label"] for period in dashboard["active_months"]}
    dashboard["active_months"] = [{"ym": ym, "label": _month_label(ym, labels.get(ym, ym))} for ym in sorted(periods | labels.keys())]
    if site:
        floors = storage.floors(owner, resolved)
        circuits = storage.circuits(owner, resolved)
        if published:
            floors = [{**floor, "metrics": {**floor.get("metrics", {}),
                       historical_replay.MONTH: replay_floors.get(str(floor["floor_number"]), {}).get(historical_replay.MONTH)}}
                      for floor in floors]
        partial_replay = bool(published and not published["closed"] and dashboard["selected_month"] == historical_replay.MONTH)
        _apply_history(dashboard, site, floors, circuits=circuits, invoices=invoices, partial_replay=partial_replay)
        live = replay["status"] if replay else iot_status(owner, resolved, verify_owner=False)
        dashboard["iot_status"] = live
        if live["is_live"] and live.get("source") == "base_gateway":
            dashboard["data_status"] = "ESTIMADO · FLUJO BASE"
        elif replay or live["is_live"]:
            dashboard["data_status"] = "AUDITADO · REPRODUCCIÓN HISTÓRICA" if replay else LIVE_STATUS
            by_floor = {item["floor_number"]: item for item in live["latest_readings"]}
            for floor in dashboard["floors"]:
                reading = by_floor.get(floor["floor_number"])
                if reading is not None:
                    floor["data_status"] = dashboard["data_status"]
                    floor["live"] = reading
    return dashboard


AUDITED_HISTORY = "AUDITADO · HISTÓRICO"


def public_floor(row: dict, site_id: str, month: str | None = None) -> dict:
    number = row["floor_number"]
    stats = row.get("metrics", {}).get(month) if month else None
    return {"floor_number": number, "label": row["label"],
            "image_url": f"/api/sites/{site_id}/floors/{number}/image" if row.get("image_storage_path") else None,
            "data_status": AUDITED_HISTORY if stats else PROJECTION_STATUS, "metrics": stats}


def _apply_history(
    dashboard: dict,
    site: dict,
    floors: list[dict],
    *,
    circuits: list[dict] | None = None,
    invoices: list[dict] | None = None,
    partial_replay: bool = False,
) -> None:
    month = dashboard["selected_month"]
    all_months = site.get("history_summary", {}).get("months", {})
    summary = all_months.get(month)
    dashboard["data_status"] = site.get("data_status", PROJECTION_STATUS)
    dashboard["floors"] = [public_floor(row, site["site_id"], month) for row in floors if row.get("floor_number")]
    if not summary or not summary.get("site"):
        return
    stats = summary["site"]
    dashboard["historical_metrics"] = stats
    dashboard["historical_circuit_metrics"] = summary["circuits"]
    if "power_quality" in summary:
        dashboard["historical_power_quality"] = summary["power_quality"]
    dashboard["telemetry_month"] = month
    kpis = dashboard["current_kpis"]
    kwh = stats["energy_kwh"]
    billed = kpis["medidor_kwh"]
    kpis["sum3_kwh"] = kwh
    kpis["covered_pct"] = round(min(100 * kwh / billed, 100), 1) if billed else 0
    kpis["unmetered_pct"] = round(100 - kpis["covered_pct"], 1) if billed else 0
    kpis["unmetered_kwh"] = round(max(billed - kwh, 0), 4) if billed else 0
    dashboard["hourly_profile"] = [
        {"hr": item["hr"], "hour": f"{item['hr']:02d}:00", "total_kw": item["total_kw"],
         "hvac_kw": 0, "tg_tr1_kw": 0, "tge_tr1_kw": 0,
         "zone": _hourly_zone(item["hr"])}
        for item in summary["hours"]
    ]
    for area in dashboard["business_areas"]:
        energy = summary["areas"].get(area["area_id"])
        if energy is not None:
            area["historical_metrics"] = energy

    tc = float(dashboard.get("exchange_rate") or settings.DEFAULT_EXCHANGE_RATE_PEN)
    energy_price = float(kpis.get("kwh_hfp_pen") or 0.0)
    if energy_price <= 0.0:
        if kwh > 0 and kpis.get("total_bill_pen", 0) > 0:
            energy_price = round(float(kpis["total_bill_pen"]) / kwh, 4)
        else:
            energy_price = next((float(m["kwh_hfp_pen"]) for m in reversed(dashboard["monthly_forensic"]) if m.get("kwh_hfp_pen", 0) > 0), 0.0)
    kw_hp_pen = float(kpis.get("kw_hp_pen") or 0.0)
    if kw_hp_pen <= 0.0:
        kw_hp_pen = next((float(m["kw_hp_pen"]) for m in reversed(dashboard["monthly_forensic"]) if m.get("kw_hp_pen", 0) > 0), 0.0)

    circuits_meta = {
        row["normalized_code"]: {
            "circuit_id": row["normalized_code"],
            "raw_code": row.get("raw_code", row["normalized_code"]),
            "friendly_name": row.get("friendly_name", row["normalized_code"]),
            "area_id": row.get("area_id", ""),
        }
        for row in (circuits or [])
    }

    # Regla 1: Anomalía +30 % por circuito/equipo frente al promedio del mes anterior
    prev_yms = sorted(ym for ym, val in all_months.items() if ym < month and val.get("circuits"))
    if prev_yms:
        prev_ym = prev_yms[-1]
        prev_summary = all_months[prev_ym]
        curr_hours = float(stats.get("covered_hours") or 0.0)
        prev_hours = float((prev_summary.get("site") or {}).get("covered_hours") or 0.0)
        use_daily = curr_hours > 0.0 and prev_hours > 0.0
        unit = "kWh/día" if use_daily else "kWh"

        def _circuit_rows(m_summary: dict, site_hrs: float) -> list[dict[str, Any]]:
            rows = []
            for code, c_stats in m_summary.get("circuits", {}).items():
                meta = circuits_meta.get(code, {})
                c_kwh = float(c_stats.get("energy_kwh") or 0.0)
                val = (c_kwh / site_hrs) * 24.0 if use_daily else c_kwh
                rows.append({
                    "circuit_id": code,
                    "circuit_code": meta.get("raw_code", code),
                    "friendly_name": meta.get("friendly_name", code),
                    "area_id": meta.get("area_id", ""),
                    "dwg_code": meta.get("raw_code", code),
                    "consumption": val,
                    "energy_kwh": c_kwh,
                    "est_impact_pen": round(c_kwh * energy_price, 2) if energy_price > 0 else 0.0,
                })
            return rows

        alerts_30, anom_30 = _compute_circuit_anomalies_30pct(
            _circuit_rows(summary, curr_hours),
            _circuit_rows(prev_summary, prev_hours),
            month,
            prev_ym,
            unit=unit,
        )
        dashboard["circuit_anomalies_30pct"] = alerts_30
        dashboard["anomalies"].extend(anom_30)

    # Regla 2: Consumo Fantasma / Nocturno (23:00 a 07:00) en S/ y US$, foco en Iluminación y Aire Acondicionado
    site_night_hours = float(stats.get("night_hours") or 0.0)
    night_circuits_input = []
    for code, c_stats in summary.get("circuits", {}).items():
        meta = circuits_meta.get(code, {})
        c_night_kwh = float(c_stats.get("night_kwh") or 0.0)
        c_night_hours = site_night_hours or float(c_stats.get("night_hours") or 0.0)
        c_night_avg_kw = (c_night_kwh / c_night_hours) if c_night_hours > 0 else 0.0
        night_circuits_input.append({
            "circuit_id": code,
            "circuit_code": meta.get("raw_code", code),
            "friendly_name": meta.get("friendly_name", code),
            "area_id": meta.get("area_id", ""),
            "energy_kwh": float(c_stats.get("energy_kwh") or 0.0),
            "night_kwh": c_night_kwh,
            "night_avg_kw": c_night_avg_kw,
        })
    closed_doors = _compute_closed_doors_analysis(
        night_circuits_input,
        tc,
        energy_price,
        float(stats.get("night_kwh") or 0.0),
        float(kpis.get("evitable_night_kwh") or 0.0),
        float(kpis.get("desperdicio_nocturno_pen") or 0.0),
    )
    dashboard["closed_doors_analysis"] = closed_doors
    for hc in closed_doors["high_consumption_circuits"]:
        dashboard["anomalies"].append({
            "anomaly_id": f"NOCTURNO_{month.replace('-', '')}_{hc['circuit_id']}",
            "ym": month,
            "event_date": month,
            "category": "NOCTURNO_23_07",
            "billing_scope": "MENSUAL",
            "severity": "ALTA" if hc["night_avg_kw"] >= 10.0 else "MEDIA",
            "circuit_id": hc["circuit_id"],
            "friendly_name": hc["friendly_name"],
            "dwg_code": hc["circuit_code"],
            "tablero": hc["area_label"],
            "time_window": "23:00 - 07:00 (Puertas Cerradas)",
            "metric_kw": hc["night_avg_kw"],
            "wasted_kwh": hc["night_kwh"],
            "est_impact_pen": hc["est_night_pen"],
            "title": f"{hc['area_label']} con consumo nocturno alto ({hc['friendly_name']})",
            "business_summary": (
                f"Entre 23:00 y 07:00, {hc['friendly_name']} consumió {hc['night_kwh']:,.1f} kWh "
                f"({hc['night_avg_kw']:,.1f} kW promedio; S/ {hc['est_night_pen']:,.2f} / US$ {hc['est_night_usd']:,.2f})."
            ),
            "action_steps": f"Programar corte automático de {hc['area_label'].lower()} entre 23:00 y 07:00.",
        })

    # Regla 3: Picos de Potencia en Hora Punta (18:00 a 23:00) y dispositivos responsables
    peak_hp_raw = summary.get("peak_hp")
    if peak_hp_raw is None and not partial_replay and site.get("silver_parquet_path"):
        parquet_bytes = storage.get_asset(site["silver_parquet_path"])
        if parquet_bytes:
            peak_hp_raw = _peak_hp_from_silver_bytes(parquet_bytes, month)
    selected_inv = next((inv for inv in (invoices or []) if inv.get("ym") == month), None)
    contracted_kw = float((selected_inv or {}).get("potencia_contratada_kw") or 0.0)
    peak_hp = _compute_peak_demand_hp(
        peak_hp_raw,
        circuits_meta,
        {**kpis, "kw_hp_pen": kw_hp_pen},
        selected_inv,
        contracted_kw,
        tc,
    )
    dashboard["peak_demand_hp"] = peak_hp
    if peak_hp["devices"]:
        top_names = ", ".join(f"{d['friendly_name']} ({d['kw']:,.1f} kW)" for d in peak_hp["devices"][:3])
        dashboard["anomalies"].append({
            "anomaly_id": f"PICO_HP_{month.replace('-', '')}",
            "ym": month,
            "event_date": peak_hp["peak_timestamp"] or month,
            "category": "PICO_HORA_PUNTA",
            "billing_scope": "MENSUAL",
            "severity": "CRITICA",
            "circuit_id": peak_hp["devices"][0]["circuit_id"],
            "friendly_name": top_names,
            "dwg_code": ", ".join(d["circuit_code"] for d in peak_hp["devices"][:3]),
            "tablero": "Hora Punta (18:00 a 23:00)",
            "time_window": "18:00 - 23:00 (Hora Punta)",
            "metric_kw": peak_hp["peak_kw"],
            "wasted_kwh": peak_hp["recoverable_peak_kw"],
            "est_impact_pen": peak_hp["recoverable_peak_pen"],
            "title": f"Pico simultáneo en Hora Punta: {peak_hp['peak_kw']:,.1f} kW",
            "business_summary": (
                f"El pico máximo simultáneo en Hora Punta (18:00–23:00) alcanzó {peak_hp['peak_kw']:,.1f} kW "
                f"({peak_hp['peak_timestamp'] or month}), impulsado por {top_names}. "
                "Un pico simultáneo infla hasta 5 veces el costo de potencia del recibo."
            ),
            "action_steps": "Escalonar el arranque de los equipos de mayor carga durante 18:00–23:00.",
        })


def _reference_dashboard(site: dict, invoices: list[dict], approvals: dict, sites: list[dict],
                         tc: float, month: str | None) -> dict:
    history = [_reference_breakdown(row, invoices[0], tc) for row in invoices]
    current = next((row for row in history if row["ym"] == month), history[-1] if history else _reference_breakdown({}, {}, tc))
    waste = current["desperdicio_nocturno_pen"]
    opportunities = {
        "climatizacion": current["desperdicio_picos_hp_pen"], "iluminacion": round(waste * 0.65, 2),
        "ventilacion": current["desperdicio_reactiva_pen"], "servicios": round(waste - round(waste * 0.65, 2), 2),
        "no_medido": 0,
    }
    areas, ledger = [], []
    total = current["total_bill_pen"]
    remaining = total
    for area, ratio in FALLBACK_REFERENCE_PROFILE["areas"].items() if site else ():
        label, action, title, axis = _REFERENCE_AREAS[area]
        savings = opportunities[area]
        annual = round(savings * 12, 2)
        cost = round(total * ratio, 2) if area != "no_medido" else remaining
        remaining = round(remaining - cost, 2)
        areas.append({
            "area_id": area, "name": label, "subtitle": PROJECTION_STATUS, "cost_pen": cost,
            "share_pct": round(ratio * 100, 2), "status": "ok", "plain_headline": label,
            "plain_diagnosis": "Distribución estimada a partir del recibo.",
            "plain_strategy": title, "monthly_savings_pen": savings, "annual_savings_pen": annual,
            "technical_ref": "", "equipment_list": [],
        })
        if action and savings > 0:
            ledger.append({
                "action_id": action, "area_id": area, "area_name": label, "title": title, "tariff_axis": axis,
                "tariff_badge": PROJECTION_STATUS, "event_impact_text": "Estimación mensual para revisar con mantenimiento.",
                "automation_control": title, "monthly_savings_pen": savings, "annual_savings_pen": annual,
                "technical_ref": "", "data_status": PROJECTION_STATUS, "approved": approvals.get(action, False),
            })
    ledger.sort(key=lambda row: -row["monthly_savings_pen"])
    top = {**ledger[0], "why_now": ledger[0]["event_impact_text"]} if ledger else None
    hourly = []
    if current["ym"]:
        year, billing_month = map(int, current["ym"].split("-"))
        daily_kwh = current["medidor_kwh"] / monthrange(year, billing_month)[1]
        for hour, ratio in enumerate(FALLBACK_REFERENCE_PROFILE["hourly"]):
            est_kw = daily_kwh * ratio
            hourly.append({
                "hour": f"{hour:02}:00", "hr": hour, "hvac_kw": round(est_kw * 0.50, 2),
                "tg_tr1_kw": round(est_kw * 0.17, 2), "tge_tr1_kw": round(est_kw * 0.17, 2),
                "total_kw": round(est_kw, 2), "zone": _hourly_zone(hour),
            })
    site_id = site.get("site_id", "")
    current_inv = next((row for row in invoices if row.get("ym") == current["ym"]), None)
    return {
        "empty_state": not site, "available_sites": sites, "site_id": site_id, "data_status": PROJECTION_STATUS,
        "is_simulated": False, "plan_asset_url": f"/api/sites/{site_id}/plan" if site.get("plan_key") else None,
        "plan_type": site.get("plan_type"),
        "proactive_decision": top, "exchange_rate": tc, "selected_month": current["ym"],
        "site": {
            "client": "", "branch": site.get("name", ""), "supply_id": "", "utility": "", "brg": "",
            "contracted_power_hp_kw": 0, "contracted_power_hfp_kw": 0, "peak_hours_window": "18–23 h",
            "operating_hours_window": "", "closed_doors_window": "23–07 h",
            "unmetered_share_note": "Reparto estimado por áreas a partir del recibo.",
        },
        "active_months": [{"ym": row["ym"], "label": row["label"]} for row in history],
        "has_september": any(row["ym"] == "2026-09" for row in history), "current_kpis": current,
        "monthly_forensic": history, "hourly_profile": hourly, "circuit_profiles": {}, "pareto_circuits": [],
        "anomalies": [], "forecast_30d": reference_forecast(current, current["desperdicio_total_pen"], current["evitable_night_kwh"]),
        "business_areas": areas, "floor_comparison": [], "savings_ledger": ledger,
        "floors": [],
        "has_invoice": bool(history),
        "circuit_anomalies_30pct": [],
        "closed_doors_analysis": _compute_closed_doors_analysis(
            [], tc, current["kwh_hfp_pen"], current["evitable_night_kwh"],
            current["evitable_night_kwh"], current["desperdicio_nocturno_pen"],
        ),
        "peak_demand_hp": _compute_peak_demand_hp(
            None, {}, current, current_inv, float((current_inv or {}).get("potencia_contratada_kw") or 0.0), tc,
        ),
    }


def _legacy_data_available() -> bool:
    return (settings.docs_dir / "topology_map.json").is_file() and all(
        (settings.data_gold / name).is_file()
        for name in ("invoices_active.json", "monthly_metrics.parquet", "daily_series.parquet",
                     "hourly_profile.parquet", "pareto_circuits.parquet", "anomalies.parquet")
    )


def get_dashboard_payload(
    tc: float | None = None,
    month: str | None = None,
    site_id: str | None = None,
    *,
    owner_id: str | None = None,
    include_agent_data: bool = False,
) -> dict[str, Any]:
    tc_val = round(tc if tc and tc > 0 else settings.DEFAULT_EXCHANGE_RATE_PEN, 4)
    if owner_id is not None:
        return _owned_dashboard(owner_id, site_id, tc_val, month, include_agent_data)
    site_id = site_id or "salaverry"
    if not _legacy_data_available():
        return _reference_dashboard({}, [], {}, [], tc_val, month)
    invoices = load_active_invoices()
    if not invoices:
        return _reference_dashboard({}, [], {}, [], tc_val, month)

    base_inv = invoices[0]  # Abril 2026
    selected_inv = next((i for i in invoices if i["ym"] == month), invoices[-1])
    selected_ym = selected_inv["ym"]

    monthly_forensic = []
    for inv in invoices:
        tele = _month_telemetry(inv["ym"])
        monthly_forensic.append(compute_forensic_breakdown(inv, base_inv, tele, tc_val))

    current_forensic = next(m for m in monthly_forensic if m["ym"] == selected_ym)

    con = _con()
    hourly_p = str(settings.data_gold / "hourly_profile.parquet").replace("'", "''")
    pareto_p = str(settings.data_gold / "pareto_circuits.parquet").replace("'", "''")
    anomalies_p = str(settings.data_gold / "anomalies.parquet").replace("'", "''")

    tele_ym = _month_telemetry(selected_ym)["ym"]

    hourly_rows = con.execute(
        f"SELECT hr, hvac_kw, tg_tr1_kw, tge_tr1_kw, total_3_kw "
        f"FROM read_parquet('{hourly_p}') WHERE ym = ? ORDER BY hr",
        [tele_ym],
    ).fetchall()
    hourly_profile = [
        {
            "hour": f"{int(r[0]):02d}:00",
            "hr": int(r[0]),
            "hvac_kw": float(r[1]),
            "tg_tr1_kw": float(r[2]),
            "tge_tr1_kw": float(r[3]),
            "total_kw": float(r[4]),
            "zone": _hourly_zone(int(r[0])),
        }
        for r in hourly_rows
    ]

    # Pareto de subcircuitos + Cargas No Sub-medidas
    kwh_hfp_pen = current_forensic["kwh_hfp_pen"]
    pareto_rows = con.execute(
        f"""
        SELECT circuit_id, friendly_name, area_negocio, parent_id, level, dwg_code,
               total_kwh, total_kvarh, avg_kw, night_avg_kw, night_kwh, peak_hp_kw, avg_pf, electrician_check
        FROM read_parquet('{pareto_p}')
        WHERE ym = ? AND level != 'overlap'
        ORDER BY total_kwh DESC
        """,
        [tele_ym],
    ).fetchall()

    pareto_circuits = []
    for r in pareto_rows:
        total_kwh = float(r[6])
        night_kwh = float(r[10])
        est_cost_pen = round(total_kwh * kwh_hfp_pen, 2)
        est_night_pen = round(night_kwh * kwh_hfp_pen, 2)
        pareto_circuits.append(
            {
                "circuit_id": r[0],
                "friendly_name": r[1],
                "area_negocio": r[2],
                "parent_id": r[3],
                "level": r[4],
                "dwg_code": r[5],
                "total_kwh": total_kwh,
                "total_kvarh": float(r[7]),
                "avg_kw": float(r[8]),
                "night_avg_kw": float(r[9]) if r[9] is not None else 0.0,
                "night_kwh": night_kwh,
                "peak_hp_kw": float(r[11]),
                "avg_pf": float(r[12]) if r[12] is not None else 1.0,
                "est_cost_pen": est_cost_pen,
                "est_night_pen": est_night_pen,
                "electrician_check": r[13],
            }
        )

    # Anomalías filtradas a meses cargados (o sistémicas globales)
    has_september = any(i["ym"] == "2026-09" for i in invoices)
    loaded_yms = {i["ym"] for i in invoices}
    anom_rows = con.execute(
        f"SELECT anomaly_id, ym, event_date, category, billing_scope, severity, circuit_id, friendly_name, "
        f"dwg_code, tablero, time_window, metric_kw, wasted_kwh, title, business_summary, action_steps "
        f"FROM read_parquet('{anomalies_p}')"
    ).fetchall()

    # Calcular impacto nocturno real por alimentador del mes seleccionado para cero contradicciones
    circ_by_id = {c["circuit_id"]: c for c in pareto_circuits}
    alum_night_kwh = circ_by_id.get("tg_tr1_alum", {}).get("night_kwh", 0.0)
    tge_night_kwh = circ_by_id.get("tge_tr1", {}).get("night_kwh", 0.0)
    # Descontar ~1,200 kWh de seguridad/TI base (23:00–07:00) y prorratear el desperdicio nocturno real del mes
    total_evitable_ref = max(alum_night_kwh - 1200.0, 0.0) + max(tge_night_kwh * 0.5, 0.0)
    if total_evitable_ref > 0:
        alum_share = max(alum_night_kwh - 1200.0, 0.0) / total_evitable_ref
    else:
        alum_share = 0.65

    anomalies = []
    for r in anom_rows:
        ym_tag = r[1]
        if ym_tag != "2026-04..09" and ym_tag not in loaded_yms:
            continue
        wasted_kwh = float(r[12])
        anomaly_id = r[0]
        billing_scope = r[4]

        if anomaly_id == "SYS_NOCTURNO_TDA2":
            est_pen = round(current_forensic["desperdicio_nocturno_pen"] * alum_share, 2)
        elif anomaly_id == "SYS_BASE_TGE_TR1":
            est_pen = round(current_forensic["desperdicio_nocturno_pen"] * (1.0 - alum_share), 2)
        elif anomaly_id == "SYS_REACTIVA_TF_VM":
            est_pen = round(current_forensic["desperdicio_reactiva_pen"], 2)
        elif "PICO_HP" in anomaly_id:
            excess_kw = max(float(r[11]) - 465.0, 25.0)
            est_pen = round(excess_kw * current_forensic["kw_hp_pen"], 2)
        else:
            est_pen = round(wasted_kwh * kwh_hfp_pen, 2)

        event_date = r[2]
        title = r[13]
        business_summary = r[14]
        if not has_september:
            event_date = event_date.replace("Abr - Set 2026", "Abr - Ago 2026")
            business_summary = business_summary.replace(
                " y con repunte reciente de Piso 1 TD-A1 en setiembre", ""
            ).replace("abril–setiembre", "abril–agosto")

        anomalies.append(
            {
                "anomaly_id": anomaly_id,
                "ym": ym_tag,
                "event_date": event_date,
                "category": r[3],
                "billing_scope": billing_scope,
                "severity": r[5],
                "circuit_id": r[6],
                "friendly_name": r[7],
                "dwg_code": r[8],
                "tablero": r[9],
                "time_window": r[10],
                "metric_kw": float(r[11]),
                "wasted_kwh": wasted_kwh,
                "est_impact_pen": est_pen,
                "title": title,
                "business_summary": business_summary,
                "action_steps": r[15],
            }
        )
    # Ordenar primero por mes seleccionado y luego sistémicos mensuales
    anomalies.sort(
        key=lambda a: (
            0 if a["billing_scope"] == "MENSUAL" else (1 if a["ym"] == selected_ym else 2),
            -a["est_impact_pen"],
        )
    )

    custom_site = get_custom_site(site_id)
    custom_sites = load_custom_sites()

    if custom_site:
        scale = float(custom_site["scale_vs_salaverry"])
        night_mult = scale
        peak_mult = scale
        react_mult = max(float(custom_site["reactive_pen"]) / max(float(current_forensic["desperdicio_reactiva_pen"]), 1.0), scale * 0.85)
        is_sim = False
        data_status = str(custom_site["source_badge"])
        resolved_site_id = str(custom_site["site_id"])
        profile_name = str(custom_site["name"])
        contracted_kw = round(686 * scale)
        supply_label = f"AUD-{custom_site['supplier'][:6].upper()}"
    else:
        profile = SIMULATED_SITES_CATALOG.get(site_id, SIMULATED_SITES_CATALOG["salaverry"])
        scale = float(profile["scale"])
        night_mult = float(profile["night_mult"])
        peak_mult = float(profile["peak_mult"])
        react_mult = float(profile["react_mult"])
        is_sim = bool(profile["is_simulated"])
        data_status = str(profile["data_status"])
        resolved_site_id = str(profile["site_id"])
        profile_name = str(profile["name"])
        contracted_kw = profile["contracted_kw"]
        supply_label = f"SIMULADO-{profile['site_id'].replace('sim_', '').upper()}"

    site_meta = dict(load_topology()["site"])
    site_meta["closed_doors_window"] = "23–07 h"
    if resolved_site_id != "salaverry":
        site_meta["branch"] = profile_name
        site_meta["supply_id"] = supply_label
        site_meta["contracted_power_hp_kw"] = contracted_kw

        def _scale_forensic(f_row: dict[str, Any]) -> dict[str, Any]:
            r = dict(f_row)
            if custom_site and f_row["ym"] == selected_ym:
                r["total_bill_pen"] = float(custom_site["total_pen"])
                r["medidor_kwh"] = float(custom_site["energy_kwh"])
                r["desperdicio_reactiva_pen"] = float(custom_site["reactive_pen"])
            else:
                r["total_bill_pen"] = round(f_row["total_bill_pen"] * scale, 2)
                r["medidor_kwh"] = round(f_row["medidor_kwh"] * scale, 0)
                r["desperdicio_reactiva_pen"] = round(f_row["desperdicio_reactiva_pen"] * react_mult, 2)

            r["base_operativa_pen"] = round(f_row["base_operativa_pen"] * scale, 2)
            r["efecto_mercado_pen"] = round(f_row["efecto_mercado_pen"] * scale, 2)
            r["desperdicio_nocturno_pen"] = round(f_row["desperdicio_nocturno_pen"] * night_mult, 2)
            r["desperdicio_nocturno_usd"] = round(r["desperdicio_nocturno_pen"] / tc_val, 2) if tc_val > 0 else 0.0
            r["desperdicio_picos_hp_pen"] = round(f_row["desperdicio_picos_hp_pen"] * peak_mult, 2)
            r["desperdicio_total_pen"] = round(
                r["desperdicio_nocturno_pen"] + r["desperdicio_picos_hp_pen"] + r["desperdicio_reactiva_pen"],
                2,
            )
            r["sum3_kwh"] = round(r["medidor_kwh"] * (float(f_row["covered_pct"]) / 100.0), 0)
            r["unmetered_kwh"] = round(max(r["medidor_kwh"] - r["sum3_kwh"], 0.0), 0)
            r["demanda_coincidente_kw"] = round(f_row["demanda_coincidente_kw"] * scale, 1)
            return r

        monthly_forensic = [_scale_forensic(m) for m in monthly_forensic]
        current_forensic = next(m for m in monthly_forensic if m["ym"] == selected_ym)

        hourly_profile = [
            {
                **h,
                "hvac_kw": round(h["hvac_kw"] * scale, 1),
                "tg_tr1_kw": round(h["tg_tr1_kw"] * scale, 1),
                "tge_tr1_kw": round(h["tge_tr1_kw"] * scale, 1),
                "total_kw": round(h["total_kw"] * scale, 1),
            }
            for h in hourly_profile
        ]

    # Forecast a 30 días activo con los controles recomendados (> S/ 0 ahorro proyectado) y escalado por sede
    forecast = compute_forecast_30d(
        invoices,
        tc_val,
        peak_shaving_kw=45.0,
        night_reduction_pct=75.0,
        reactive_fix_pct=100.0,
        target_monthly_savings_pen=float(current_forensic["desperdicio_total_pen"]),
    )
    if resolved_site_id != "salaverry":
        forecast["projected_30d_pen"] = round(float(current_forensic["total_bill_pen"]), 2)
        forecast["optimized_30d_pen"] = round(
            max(float(current_forensic["total_bill_pen"]) - float(current_forensic["desperdicio_total_pen"]), 0.0),
            2,
        )
        forecast["projected_savings_30d_pen"] = round(float(current_forensic["desperdicio_total_pen"]), 2)
        forecast["series"] = [
            {
                **pt,
                "baseline_kwh": round(pt["baseline_kwh"] * scale, 0),
                "optimized_kwh": round(pt["optimized_kwh"] * scale, 0),
                "baseline_cum_pen": round(pt["baseline_cum_pen"] * scale, 0),
                "optimized_cum_pen": round(
                    max(pt["baseline_cum_pen"] * scale - float(current_forensic["desperdicio_total_pen"]) * (pt["day"] / 30.0), 0.0),
                    0,
                ),
            }
            for pt in forecast["series"]
        ]

    floor_comparison = _build_floor_comparison(pareto_circuits, has_september, night_mult=night_mult)
    business_areas = _build_business_areas(
        pareto_circuits,
        current_forensic,
        alum_share,
        scale=scale,
        night_mult=night_mult,
        peak_mult=peak_mult,
        react_mult=react_mult,
    )
    approved_map = load_approved_actions().get(resolved_site_id, {})
    savings_ledger = _build_savings_ledger(
        current_forensic,
        floor_comparison,
        alum_share,
        data_status,
        has_september,
        approved_map=approved_map,
    )

    top_action = savings_ledger[0] if savings_ledger else None
    proactive_decision = (
        {
            "action_id": top_action["action_id"],
            "title": top_action["title"],
            "area_name": top_action["area_name"],
            "monthly_savings_pen": top_action["monthly_savings_pen"],
            "annual_savings_pen": top_action["annual_savings_pen"],
            "why_now": top_action["event_impact_text"],
            "automation_control": top_action["automation_control"],
            "approved": top_action["approved"],
        }
        if top_action
        else None
    )

    # URL dinámica de plano (cero 404 en consola del navegador)
    plan_asset_url: str | None = None
    if custom_site and get_custom_plan_path(resolved_site_id):
        plan_asset_url = f"/api/sites/{resolved_site_id}/plan"
    elif resolved_site_id == "salaverry" and (settings.root_dir / "frontend" / "public" / "unifilar_salaverry.png").exists():
        plan_asset_url = "/unifilar_salaverry.png"

    circuit_profiles: dict[str, list[dict[str, float]]] = {}
    readings = settings.data_silver / "readings_15m.parquet"
    if resolved_site_id == "salaverry" and tele_ym == selected_ym and readings.is_file():
        rows = con.execute(
            """SELECT circuit_id, hr, ROUND(AVG(avg_kw), 2),
                      ROUND(SUM(kwh_15m_est * CASE WHEN is_hp THEN ? ELSE ? END), 2)
               FROM read_parquet(?) WHERE ym = ?
               GROUP BY circuit_id, hr ORDER BY circuit_id, hr""",
            [marginal_kwh_hp_pen(selected_inv, tc_val), kwh_hfp_pen, str(readings), selected_ym],
        ).fetchall()
        for circuit_id, hour, kw, cost_pen in rows:
            circuit_profiles.setdefault(circuit_id, []).append(
                {"hr": hour, "kw": kw, "cost_pen": cost_pen}
            )

    def _medallion_area(area_raw: str, cid: str) -> str:
        text = f"{area_raw} {cid}".lower()
        if any(tok in text for tok in ("ilumin", "alum", "td_a", "tda")):
            return "iluminacion"
        if any(tok in text for tok in ("climat", "hvac", "aire", "chiller", "umas", "bah", "tf_aa", "tfaa")):
            return "climatizacion"
        return area_raw.lower()

    # Regla 1 (Medallón): Anomalías +30 % por circuito/equipo frente al promedio del mes anterior
    circuit_anomalies_30pct: list[dict[str, Any]] = []
    prev_tele_row = con.execute(
        f"SELECT MAX(ym) FROM read_parquet('{pareto_p}') WHERE ym < ?", [tele_ym]
    ).fetchone()
    if prev_tele_row and prev_tele_row[0]:
        prev_tele_ym = prev_tele_row[0]
        prev_rows = con.execute(
            f"SELECT circuit_id, friendly_name, area_negocio, dwg_code, parent_id, total_kwh, avg_kw "
            f"FROM read_parquet('{pareto_p}') WHERE ym = ? AND level != 'overlap'",
            [prev_tele_ym],
        ).fetchall()
        curr_30_input = [
            {
                "circuit_id": c["circuit_id"],
                "circuit_code": c["dwg_code"],
                "friendly_name": c["friendly_name"],
                "area_id": _medallion_area(c["area_negocio"], c["circuit_id"]),
                "dwg_code": c["dwg_code"],
                "tablero": c["parent_id"] or "Tablero General",
                "consumption": round(c["avg_kw"] * scale, 2),
                "energy_kwh": round(c["total_kwh"] * scale, 1),
                "est_impact_pen": round(c["est_cost_pen"] * scale, 2),
            }
            for c in pareto_circuits
        ]
        prev_30_input = [
            {
                "circuit_id": r[0],
                "circuit_code": r[3],
                "friendly_name": r[1],
                "area_id": _medallion_area(r[2], r[0]),
                "dwg_code": r[3],
                "tablero": r[4] or "Tablero General",
                "consumption": round(float(r[6]) * scale, 2),
                "energy_kwh": round(float(r[5]) * scale, 1),
            }
            for r in prev_rows
        ]
        circuit_anomalies_30pct, anom_30 = _compute_circuit_anomalies_30pct(
            curr_30_input, prev_30_input, tele_ym, prev_tele_ym, unit="kW"
        )
        seen_ids = {a["anomaly_id"] for a in anomalies}
        for item in anom_30:
            if item["anomaly_id"] not in seen_ids:
                anomalies.append(item)

    # Regla 2 (Medallón): Consumo Fantasma / Nocturno (23:00 a 07:00) en S/ y US$
    tele_curr = _month_telemetry(selected_ym)
    night_circuits_med = [
        {
            "circuit_id": c["circuit_id"],
            "circuit_code": c["dwg_code"],
            "friendly_name": c["friendly_name"],
            "area_id": _medallion_area(c["area_negocio"], c["circuit_id"]),
            "energy_kwh": round(c["total_kwh"] * scale, 1),
            "night_kwh": round(c["night_kwh"] * night_mult, 1),
            "night_avg_kw": round(c["night_avg_kw"] * night_mult, 2),
        }
        for c in pareto_circuits
    ]
    closed_doors_analysis = _compute_closed_doors_analysis(
        night_circuits_med,
        tc_val,
        kwh_hfp_pen,
        float(tele_curr["total_night_kwh"]) * night_mult,
        float(current_forensic["evitable_night_kwh"]) * night_mult,
        float(current_forensic["desperdicio_nocturno_pen"]),
    )

    # Regla 3 (Medallón): Pico simultáneo en Hora Punta (18:00 a 23:00) entre los 18 dispositivos
    peak_hp_raw = None
    if readings.is_file():
        peak_rows = con.execute(
            """
            WITH hp AS (
                SELECT ts15,
                       SUM(CASE WHEN circuit_id IN ('tg_tr2_hvac', 'tg_tr1_alum', 'tge_tr1') THEN avg_kw ELSE 0 END) AS site_kw
                FROM read_parquet(?)
                WHERE ym = ? AND is_hp
                GROUP BY ts15
            ),
            max_hp AS (
                SELECT ts15 AS peak_ts, site_kw AS peak_kw
                FROM hp
                ORDER BY site_kw DESC, ts15 ASC
                LIMIT 1
            )
            SELECT STRFTIME(m.peak_ts, '%Y-%m-%d %H:%M'), ROUND(m.peak_kw, 2),
                   s.circuit_id, s.friendly_name, s.area_negocio, s.dwg_code, ROUND(s.avg_kw, 2),
                   s.level
            FROM max_hp m
            JOIN read_parquet(?) s ON s.ts15 = m.peak_ts
            WHERE s.avg_kw > 0 AND s.level != 'overlap' AND s.level != 'main'
            ORDER BY s.avg_kw DESC
            """,
            [str(readings), tele_ym, str(readings)],
        ).fetchall()
        if peak_rows:
            p_ts, p_kw = peak_rows[0][0], float(peak_rows[0][1])
            subcircuits = [r for r in peak_rows if r[7] == "subcircuit"]
            chosen = subcircuits or peak_rows
            peak_hp_raw = {
                "peak_kw": p_kw,
                "peak_timestamp": p_ts,
                "devices": [
                    {
                        "circuit_code": r[2],
                        "friendly_name": r[3],
                        "area_id": _medallion_area(r[4], r[2]),
                        "kw": float(r[6]),
                        "share_pct": round(100.0 * float(r[6]) / p_kw, 1) if p_kw > 0 else 0.0,
                    }
                    for r in chosen
                ],
            }
    pareto_meta = {
        c["circuit_id"]: {
            "circuit_id": c["circuit_id"],
            "raw_code": c["dwg_code"],
            "friendly_name": c["friendly_name"],
            "area_id": _medallion_area(c["area_negocio"], c["circuit_id"]),
        }
        for c in pareto_circuits
    }
    peak_demand_hp = _compute_peak_demand_hp(
        peak_hp_raw, pareto_meta, current_forensic, selected_inv, contracted_kw, tc_val, scale=peak_mult
    )

    available_sites = [
        {
            "site_id": sid,
            "name": cfg["name"],
            "data_status": cfg["data_status"],
            "is_simulated": cfg["is_simulated"],
            "archetype_label": "Formato Estándar",
        }
        for sid, cfg in SIMULATED_SITES_CATALOG.items()
    ] + [
        {
            "site_id": cs["site_id"],
            "name": cs["name"],
            "data_status": cs["source_badge"],
            "is_simulated": False,
            "archetype_label": cs.get("archetype_label", "Formato Estándar"),
        }
        for cs in custom_sites
    ]

    return {
        "empty_state": False,
        "site_id": resolved_site_id,
        "data_status": data_status,
        "is_simulated": is_sim,
        "plan_asset_url": plan_asset_url,
        "proactive_decision": proactive_decision,
        "available_sites": available_sites,
        "site": site_meta,
        "exchange_rate": tc_val,
        "selected_month": selected_ym,
        "active_months": [{"ym": i["ym"], "label": _month_label(i["ym"], i.get("label"))} for i in invoices],
        "has_september": has_september,
        "current_kpis": current_forensic,
        "monthly_forensic": monthly_forensic,
        "hourly_profile": hourly_profile,
        "circuit_profiles": circuit_profiles,
        "telemetry_month": tele_ym,
        "pareto_circuits": pareto_circuits,
        "anomalies": anomalies,
        "forecast_30d": forecast,
        "business_areas": business_areas,
        "floor_comparison": floor_comparison,
        "savings_ledger": savings_ledger,
        "circuit_anomalies_30pct": circuit_anomalies_30pct,
        "closed_doors_analysis": closed_doors_analysis,
        "peak_demand_hp": peak_demand_hp,
    }


def _owned_portfolio(sites: list[dict], tc: float, month: str | None) -> dict:
    average = round(sum(site["recoverable_waste_monthly_pen"] for site in sites) / len(sites), 2) if sites else 0
    projection = compute_chain_projection(average, 300, len(sites))
    return {
        "empty_state": not sites, "available_sites": [
            {"site_id": site["site_id"], "name": site["name"], "data_status": site["data_status"],
             "is_simulated": False, "archetype_label": site["format"]} for site in sites
        ],
        "month": month or "", "month_label": month or "Último recibo por sede", "exchange_rate": tc,
        "disclaimer": "Importes según recibo. Las oportunidades de ahorro son estimaciones por validar.",
        "portfolio_kpis": {
            "audited_sites": len(sites), "simulated_preview_sites": 0, "chain_scale_reference": 300,
            "reference_monthly_waste_pen": average, "reference_annual_savings_pen": round(average * 12, 2),
            "projected_300_annual_savings_pen": projection["annual_savings_pen"],
            "projected_300_low_pen": projection["annual_range_low_pen"],
            "projected_300_high_pen": projection["annual_range_high_pen"], "archetype_mix": projection["archetype_mix"],
        },
        "sites": sites,
    }


def get_portfolio_summary(tc: float | None = None, month: str | None = None, *,
                          owner_id: str | None = None) -> dict[str, Any]:
    """Devuelve ranking multi-sede con separación estricta entre sedes AUDITADAS y SIMULADAS."""
    tc_val = round(tc if tc and tc > 0 else settings.DEFAULT_EXCHANGE_RATE_PEN, 4)
    if owner_id is not None:
        sites = []
        for site in storage.list_sites(owner_id):
            invoices = [row["payload"] for row in storage.invoices(owner_id, site["site_id"])]
            replay = (historical_replay.view(owner_id, site["site_id"])
                      if not telemetry_publisher.uses_dataset(site) and site["site_id"] not in telemetry_publisher.configured_sites()
                      else None)
            published = replay or telemetry_publisher.site_history(site)
            if published:
                invoices = historical_replay.visible_invoices(invoices, published["closed"])
            selected = next((row for row in invoices if row["ym"] == month), invoices[-1] if invoices else {})
            current = _reference_breakdown(selected, invoices[0] if invoices else {}, tc_val)
            bill = current["total_bill_pen"]
            waste = current["desperdicio_total_pen"]
            sites.append({
                "site_id": site["site_id"], "name": site["name"], "city": "",
                "format": ARCHETYPE_BENCHMARKS[site["archetype"]]["label"], "data_status": site.get("data_status", PROJECTION_STATUS),
                "is_simulated": False, "monthly_bill_pen": bill, "recoverable_waste_monthly_pen": waste,
                "recoverable_waste_annual_pen": round(waste * 12, 2), "night_waste_pen": current["desperdicio_nocturno_pen"],
                "peak_waste_pen": current["desperdicio_picos_hp_pen"], "reactive_waste_pen": current["desperdicio_reactiva_pen"],
                "waste_pct_of_bill": round(100 * waste / bill, 1) if bill else 0,
                "covered_pct": current["covered_pct"], "top_issue": "Oportunidades por validar",
            })
        sites.sort(key=lambda row: -row["recoverable_waste_monthly_pen"])
        return _owned_portfolio(sites, tc_val, month)
    base_dash = get_dashboard_payload(tc=tc, month=month, site_id="salaverry")
    if base_dash["empty_state"]:
        return _owned_portfolio([], tc_val, month)
    base_k = base_dash["current_kpis"]
    custom_sites = load_custom_sites()
    sites = []

    for sid, cfg in SIMULATED_SITES_CATALOG.items():
        if not cfg["is_simulated"]:
            bill = float(base_k["total_bill_pen"])
            waste = float(base_k["desperdicio_total_pen"])
            night_w = float(base_k["desperdicio_nocturno_pen"])
            peak_w = float(base_k["desperdicio_picos_hp_pen"])
            react_w = float(base_k["desperdicio_reactiva_pen"])
            cov = float(base_k["covered_pct"])
        else:
            bill = round(float(base_k["total_bill_pen"]) * float(cfg["scale"]), 2)
            night_w = round(float(base_k["desperdicio_nocturno_pen"]) * float(cfg["night_mult"]), 2)
            peak_w = round(float(base_k["desperdicio_picos_hp_pen"]) * float(cfg["peak_mult"]), 2)
            react_w = round(float(base_k["desperdicio_reactiva_pen"]) * float(cfg["react_mult"]), 2)
            waste = round(night_w + peak_w + react_w, 2)
            cov = 84.0

        sites.append(
            {
                "site_id": sid,
                "name": cfg["name"],
                "city": cfg["city"],
                "format": cfg["format"],
                "data_status": cfg["data_status"],
                "is_simulated": cfg["is_simulated"],
                "monthly_bill_pen": bill,
                "recoverable_waste_monthly_pen": waste,
                "recoverable_waste_annual_pen": round(waste * 12, 2),
                "night_waste_pen": night_w,
                "peak_waste_pen": peak_w,
                "reactive_waste_pen": react_w,
                "waste_pct_of_bill": round((waste / bill) * 100.0, 1) if bill else 0.0,
                "covered_pct": cov,
                "top_issue": cfg["top_issue"],
            }
        )

    for cs in custom_sites:
        scale = float(cs["scale_vs_salaverry"])
        bill = float(cs["total_pen"])
        night_w = round(float(base_k["desperdicio_nocturno_pen"]) * scale, 2)
        peak_w = round(float(base_k["desperdicio_picos_hp_pen"]) * scale, 2)
        react_w = float(cs["reactive_pen"])
        waste = round(night_w + peak_w + react_w, 2)
        sites.append(
            {
                "site_id": cs["site_id"],
                "name": cs["name"],
                "city": cs["district"],
                "format": cs.get("archetype_label", "Formato Estándar"),
                "data_status": cs["source_badge"],
                "is_simulated": False,
                "monthly_bill_pen": bill,
                "recoverable_waste_monthly_pen": waste,
                "recoverable_waste_annual_pen": round(waste * 12, 2),
                "night_waste_pen": night_w,
                "peak_waste_pen": peak_w,
                "reactive_waste_pen": react_w,
                "waste_pct_of_bill": round((waste / bill) * 100.0, 1) if bill else 0.0,
                "covered_pct": 84.0 if cs.get("has_plan") else 78.0,
                "top_issue": f"Incorporada desde recibo {cs['supplier']} ({cs['month_label']})",
            }
        )

    sites.sort(key=lambda s: (-s["recoverable_waste_monthly_pen"], 0 if not s["is_simulated"] else 1))
    salaverry_waste = float(base_k["desperdicio_total_pen"])
    audited_count = 1 + len(custom_sites)
    chain_300 = compute_chain_projection(
        monthly_savings_1_site=salaverry_waste,
        num_sites=300,
        audited_sites_count=audited_count,
    )
    return {
        "empty_state": False,
        "available_sites": base_dash["available_sites"],
        "month": base_dash["selected_month"],
        "month_label": base_k["label"],
        "exchange_rate": base_dash["exchange_rate"],
        "disclaimer": (
            "Sede Salaverry y las sedes incorporadas por recibo muestran cifras AUDITADAS. "
            "Las 5 sedes de referencia son perfiles MODELADOS según formato de tienda hasta cargar sus recibos reales."
        ),
        "portfolio_kpis": {
            "audited_sites": audited_count,
            "simulated_preview_sites": len(SIMULATED_SITES_CATALOG) - 1,
            "chain_scale_reference": 300,
            "reference_monthly_waste_pen": round(salaverry_waste, 2),
            "reference_annual_savings_pen": round(salaverry_waste * 12, 2),
            "projected_300_annual_savings_pen": chain_300["annual_savings_pen"],
            "projected_300_low_pen": chain_300["annual_range_low_pen"],
            "projected_300_high_pen": chain_300["annual_range_high_pen"],
            "archetype_mix": chain_300["archetype_mix"],
        },
        "sites": sites,
    }
