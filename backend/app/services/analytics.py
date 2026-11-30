"""Motor analítico sobre la capa Gold (DuckDB/Parquet) y facturas Kallpa activas.

Implementa:
  - Auditoría Forense "Efecto Mercado vs. Efecto Desperdicio"
  - Cobertura transparente de sub-medición (~83.8% medido / ~16.2% resto de sede)
  - Perfil 24h (Puertas Cerradas 00-06h vs Hora Punta 18-23h)
  - Pareto de circuitos en Soles e incidencias Puntuales vs Sistémicas
  - Forecasting diario de cierre a 30 días
"""

from __future__ import annotations

import json
import sys
from datetime import timedelta
from pathlib import Path
from typing import Any

import duckdb

from app.core.config import settings
from app.services.custom_sites import (
    get_custom_plan_path,
    get_custom_site,
    load_approved_actions,
    load_custom_sites,
)

if str(settings.root_dir) not in sys.path:
    sys.path.insert(0, str(settings.root_dir))

from pipelines.parse_kallpa_pdf import (  # noqa: E402
    marginal_kw_hp_pen,
    marginal_kwh_hfp_pen,
    marginal_kwh_hp_pen,
)


def load_active_invoices() -> list[dict[str, Any]]:
    path = settings.data_gold / "invoices_active.json"
    if not path.exists():
        return []
    invoices = json.loads(path.read_text(encoding="utf-8"))
    invoices.sort(key=lambda x: x["ym"])
    return invoices


def load_topology() -> dict[str, Any]:
    path = settings.docs_dir / "topology_map.json"
    return json.loads(path.read_text(encoding="utf-8"))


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

    # Descontamos ~5 kW de iluminación de seguridad/vigilancia legítima (5 kW * 7h * 30d = 1,050 kWh)
    evitable_night_kwh = max(tele["night_avoidable_kwh"] - 1050.0, 0.0)
    desperdicio_nocturno_pen = round(evitable_night_kwh * kwh_hfp_pen, 2)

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
        "top_issue": "Luces encendidas en Piso 2 (00–07 h) y picos simultáneos de aire central",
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

    stabilized = _sub("td_fe", "Fuerza Estabilizada, Cajas y TI", equip_bill_mult)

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
            "plain_headline": "Consumo continuo con tienda cerrada (12:00 a.m. – 7:00 a.m.)",
            "plain_diagnosis": "Piso 2 concentra la mayor carga nocturna de luminarias activas fuera de horario comercial, dejando margen inmediato de recorte.",
            "plain_strategy": "Programar apagado automático desde las 10:15 p.m. dejando solo el circuito mínimo de seguridad y vigilancia.",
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
            "equipment_list": [stabilized] if stabilized else [],
        },
        {
            "area_id": "no_medido",
            "name": "Otros equipos sin medidor individual",
            "subtitle": "Diferencia transparente contra medidor principal de facturación",
            "cost_pen": unmetered_cost,
            "share_pct": round(unmetered_cost / total_bill * 100.0, 1),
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
    for area in areas:
        equipment = area["equipment_list"]
        total = round(sum(item["cost_pen"] for item in equipment), 2)
        budget = area["cost_pen"]
        if total > budget:
            remaining = budget
            for item in equipment:
                item["cost_pen"] = round(min(remaining, item["cost_pen"] * budget / total), 2)
                remaining = round(remaining - item["cost_pen"], 2)
        subtotal = sum(item["cost_pen"] for item in equipment)
        remainder = round(budget - subtotal, 2)
        if equipment and 0 < remainder <= 0.01:
            largest = max(equipment, key=lambda item: item["cost_pen"])
            largest["cost_pen"] = round(largest["cost_pen"] + remainder, 2)
        elif equipment and remainder > 0:
            equipment.append({
                "id": f"{area['area_id']}-resto",
                "name": "Resto sin desglose",
                "cost_pen": remainder,
                "night_avg_kw": 0.0,
                "status": "ok",
                "technical_ref": area["technical_ref"],
            })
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
            "tariff_badge": "Energía fuera de horario (00–07 h)",
            "event_impact_text": f"~S/ {illum_pen / 30:,.0f} por noche desperdiciados · {floor_kw} kW continuos en {floor_label}",
            "automation_control": "Encendido/apagado programado 10:15 p.m.–7:00 a.m. conservando solo luces de vigilancia",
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
            "tariff_badge": "Energía fuera de horario (00–07 h)",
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


def get_dashboard_payload(
    tc: float | None = None,
    month: str | None = None,
    site_id: str = "salaverry",
) -> dict[str, Any]:
    tc_val = round(tc if tc and tc > 0 else settings.DEFAULT_EXCHANGE_RATE_PEN, 4)
    invoices = load_active_invoices()
    if not invoices:
        raise RuntimeError("No hay facturas activas en data/gold/invoices_active.json")

    custom_site = get_custom_site(site_id)
    reference_month = custom_site["year_month"] if custom_site else month
    base_inv = invoices[0]  # Abril 2026
    selected_inv = next((i for i in invoices if i["ym"] == reference_month), invoices[-1])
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
            "zone": "Puertas Cerradas" if int(r[0]) <= 6 else ("Hora Punta" if 18 <= int(r[0]) <= 22 else "Operación"),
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

    topology = load_topology()
    catalog = {node["id"]: node for node in topology["nodes"]}
    pareto_circuits = []
    for r in pareto_rows:
        node = catalog.get(r[0], {})
        total_kwh = float(r[6])
        night_kwh = float(r[10])
        est_cost_pen = round(total_kwh * kwh_hfp_pen, 2)
        est_night_pen = round(night_kwh * kwh_hfp_pen, 2)
        pareto_circuits.append(
            {
                "circuit_id": r[0],
                "friendly_name": node.get("friendly_name", r[1]),
                "area_negocio": node.get("area_negocio", r[2]),
                "parent_id": r[3],
                "level": r[4],
                "dwg_code": node.get("dwg_code", r[5]),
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
    # Descontar ~1,050 kWh de seguridad/TI base y prorratear el desperdicio nocturno real del mes
    total_evitable_ref = max(alum_night_kwh - 1050.0, 0.0) + max(tge_night_kwh * 0.5, 0.0)
    if total_evitable_ref > 0:
        alum_share = max(alum_night_kwh - 1050.0, 0.0) / total_evitable_ref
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

    site_meta = dict(topology["site"])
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
        if str(custom_site.get("plan_filename_saved", "")).lower().endswith(".pdf"):
            plan_asset_url += "?format=pdf"
    elif resolved_site_id == "salaverry" and settings.salaverry_plan.is_file():
        plan_asset_url = "/api/sites/salaverry/plan"

    circuit_profiles: dict[str, list[dict[str, float]]] = {}
    if resolved_site_id == "salaverry" and tele_ym == selected_ym:
        readings = str(settings.data_silver / "readings_15m.parquet")
        rows = con.execute(
            """SELECT circuit_id, hr, ROUND(AVG(avg_kw), 2),
                      ROUND(SUM(kwh_15m_est * CASE WHEN is_hp THEN ? ELSE ? END), 2)
               FROM read_parquet(?) WHERE ym = ?
               GROUP BY circuit_id, hr ORDER BY circuit_id, hr""",
            [marginal_kwh_hp_pen(selected_inv, tc_val), kwh_hfp_pen, readings, selected_ym],
        ).fetchall()
        for circuit_id, hour, kw, cost_pen in rows:
            circuit_profiles.setdefault(circuit_id, []).append(
                {"hr": hour, "kw": kw, "cost_pen": cost_pen}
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

    visible_month = custom_site["year_month"] if custom_site else selected_ym
    visible_months = [{"ym": i["ym"], "label": i["label"]} for i in invoices]
    if custom_site:
        current_forensic = {
            **current_forensic, "ym": visible_month, "label": custom_site["month_label"],
            "covered_pct": 0.0, "unmetered_pct": 100.0,
        }
        monthly_forensic = [current_forensic]
        visible_months = [{"ym": visible_month, "label": custom_site["month_label"]}]

    return {
        "site_id": resolved_site_id,
        "data_status": data_status,
        "is_simulated": is_sim,
        "demo_tools_enabled": settings.demo_tools_enabled,
        "plan_asset_url": plan_asset_url,
        "proactive_decision": proactive_decision,
        "available_sites": available_sites,
        "site": site_meta,
        "exchange_rate": tc_val,
        "selected_month": visible_month,
        "active_months": visible_months,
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
    }


def get_portfolio_summary(tc: float | None = None, month: str | None = None) -> dict[str, Any]:
    """Devuelve ranking multi-sede con separación estricta entre sedes AUDITADAS y SIMULADAS."""
    base_dash = get_dashboard_payload(tc=tc, month=month, site_id="salaverry")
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
                "covered_pct": 0.0,
                "top_issue": f"Incorporada desde recibo {cs['supplier']} ({cs['month_label']})",
            }
        )

    sites.sort(key=lambda s: (-s["recoverable_waste_monthly_pen"], 0 if not s["is_simulated"] else 1))
    salaverry_waste = float(base_k["desperdicio_total_pen"])
    audited_count = 1
    chain_300 = compute_chain_projection(
        monthly_savings_1_site=salaverry_waste,
        num_sites=300,
        audited_sites_count=audited_count,
    )
    return {
        "month": base_dash["selected_month"],
        "month_label": base_k["label"],
        "exchange_rate": base_dash["exchange_rate"],
        "disclaimer": (
            "Salaverry cuenta con telemetría. En sedes incorporadas, el ahorro se estima a partir del recibo y del modelo de referencia. "
            "Las 5 sedes de referencia son perfiles MODELADOS según formato de tienda hasta cargar sus recibos reales."
        ),
        "portfolio_kpis": {
            "audited_sites": audited_count,
            "simulated_preview_sites": len(SIMULATED_SITES_CATALOG) - 1,
            "chain_scale_reference": 300,
            "salaverry_monthly_waste_pen": round(salaverry_waste, 2),
            "salaverry_annual_savings_pen": round(salaverry_waste * 12, 2),
            "projected_300_annual_savings_pen": chain_300["annual_savings_pen"],
            "projected_300_low_pen": chain_300["annual_range_low_pen"],
            "projected_300_high_pen": chain_300["annual_range_high_pen"],
            "archetype_mix": chain_300["archetype_mix"],
        },
        "sites": sites,
    }


def get_peak_guard_replay(
    episode: str = "2026-07-25",
    tc: float | None = None,
    site_id: str = "salaverry",
) -> dict[str, Any]:
    """Genera el replay 15-min real de episodios de coincidencia de aires centrales en horario crítico."""
    tc_val = round(tc if tc and tc > 0 else settings.DEFAULT_EXCHANGE_RATE_PEN, 4)
    invoices = load_active_invoices()
    has_september = any(i["ym"] == "2026-09" for i in invoices)

    allowed = {
        "2026-07-25": "25 de Julio 2026 (6:15–6:45 p.m.)",
        "2026-07-03": "03 de Julio 2026 (6:30–8:15 p.m.)",
    }
    if has_september:
        allowed["2026-09-15"] = "15 de Setiembre 2026 (6:45–7:30 p.m.)"

    ep_date = episode if episode in allowed else "2026-07-25"

    custom_site = get_custom_site(site_id)
    if custom_site:
        scale = float(custom_site["scale_vs_salaverry"])
        peak_mult = scale
        site_name = str(custom_site["name"])
    else:
        cfg = SIMULATED_SITES_CATALOG.get(site_id, SIMULATED_SITES_CATALOG["salaverry"])
        scale = float(cfg["scale"])
        peak_mult = float(cfg["peak_mult"])
        site_name = str(cfg["name"])

    all_path = settings.data_bronze / "invoices_all.json"
    all_invs = json.loads(all_path.read_text(encoding="utf-8")) if all_path.exists() else invoices
    target_ym = "2026-09" if ep_date == "2026-09-15" else "2026-07"
    ref_inv = next((i for i in all_invs if i["ym"] == target_ym), invoices[-1])
    kw_hp_pen = marginal_kw_hp_pen(ref_inv, tc_val, include_vad=False)

    con = _con()
    silver_p = str(settings.data_silver / "readings_15m.parquet").replace("'", "''")
    rows = con.execute(
        f"""
        SELECT
            STRFTIME(ts15, '%H:%M') AS hhmm,
            ROUND(SUM(CASE WHEN circuit_id IN ('tg_tr2_hvac','tg_tr1_alum','tge_tr1') THEN avg_kw ELSE 0 END), 1) AS sum3_kw,
            ROUND(SUM(CASE WHEN circuit_id = 'tg_tr2_hvac' THEN avg_kw ELSE 0 END), 1) AS hvac_kw,
            ROUND(SUM(CASE WHEN circuit_id = 'chiller_1' THEN avg_kw ELSE 0 END), 1) AS ch1_kw,
            ROUND(SUM(CASE WHEN circuit_id = 'chiller_2' THEN avg_kw ELSE 0 END), 1) AS ch2_kw,
            ROUND(SUM(CASE WHEN circuit_id = 'tg_tr1_alum' THEN avg_kw ELSE 0 END), 1) AS alum_kw
        FROM read_parquet('{silver_p}')
        WHERE fecha = DATE '{ep_date}' AND hr BETWEEN 17 AND 20
        GROUP BY ts15
        ORDER BY ts15
        """
    ).fetchall()

    cap_kw = round((415.0 if ep_date == "2026-09-15" else 465.0) * scale, 1)
    ch1_min = 60.0 if ep_date == "2026-09-15" else 80.0
    series = []
    max_real_hp = 0.0
    max_guard_hp = 0.0
    for r in rows:
        hhmm = r[0]
        sum3 = round(float(r[1]) * scale, 1)
        hvac = round(float(r[2]) * scale, 1)
        ch1 = round(float(r[3]) * scale, 1)
        ch2 = round(float(r[4]) * scale, 1)
        alum = round(float(r[5]) * scale, 1)
        is_hp_slot = "18:00" <= hhmm <= "20:45"
        if is_hp_slot and sum3 > cap_kw and float(r[3]) > ch1_min and float(r[4]) > 40:
            guarded = round(min(sum3 - max(ch2 * 0.72, sum3 - cap_kw), cap_kw), 1)
        else:
            guarded = sum3
        if is_hp_slot:
            max_real_hp = max(max_real_hp, sum3)
            max_guard_hp = max(max_guard_hp, guarded)
        series.append(
            {
                "hhmm": hhmm,
                "sum3_kw": sum3,
                "peak_guard_kw": guarded,
                "hvac_kw": hvac,
                "ch1_kw": ch1,
                "ch2_kw": ch2,
                "alum_kw": alum,
            }
        )

    kw_shaved = round(max(max_real_hp - max_guard_hp, 0.0) * (peak_mult / max(scale, 0.01)), 1)
    savings_pen = round(kw_shaved * kw_hp_pen, 2)

    if ep_date == "2026-07-25":
        timeline = [
            {"time": "18:02", "stage": "Detección", "detail": f"Aire central 1 en alta carga en {site_name} justo antes del arranque simultáneo del equipo 2."},
            {"time": "18:05", "stage": "Predicción", "detail": f"Zeia proyecta cruce de la meta operativa ({cap_kw:.0f} kW) en la ventana crítica 6:15–6:45 p.m."},
            {"time": "18:08", "stage": "Control Automático", "detail": "Escalonamiento automático del segundo aire central manteniendo el confort en tienda."},
            {"time": "18:30", "stage": "Ahorro estimado", "detail": f"El escenario reduciría el pico de {max_real_hp:.1f} a {max_guard_hp:.1f} kW. Impacto estimado: S/ {savings_pen:,.0f}."},
        ]
    elif ep_date == "2026-07-03":
        timeline = [
            {"time": "18:15", "stage": "Detección", "detail": f"Los dos aires centrales de {site_name} operan en paralelo antes del pico nocturno."},
            {"time": "18:20", "stage": "Predicción", "detail": f"La sede escala por encima del límite eficiente de {cap_kw:.0f} kW."},
            {"time": "18:22", "stage": "Control Automático", "detail": "Turnado automático del segundo enfriador por 30 minutos sin afectar a los clientes."},
            {"time": "20:00", "stage": "Ahorro estimado", "detail": f"El escenario reduciría el pico de {max_real_hp:.1f} a {max_guard_hp:.1f} kW. Impacto estimado: S/ {savings_pen:,.0f}."},
        ]
    else:
        timeline = [
            {"time": "18:45", "stage": "Detección", "detail": f"Segundo enfriador en {site_name} entra en paralelo durante el horario tarifario caro."},
            {"time": "19:00", "stage": "Predicción", "detail": f"Rampa alcanza {max_real_hp:.1f} kW por encima de la meta eficiente de {cap_kw:.0f} kW en setiembre."},
            {"time": "19:05", "stage": "Control Automático", "detail": "Zeia regula secuencialmente la climatización por bloques de 15 minutos."},
            {"time": "19:30", "stage": "Ahorro Logrado", "detail": f"Pico reducido a {max_guard_hp:.1f} kW (-{kw_shaved} kW): S/ {savings_pen:,.0f} recuperados en la factura de setiembre."},
        ]

    return {
        "site_id": site_id,
        "episode": ep_date,
        "title": allowed[ep_date],
        "available_episodes": [{"id": k, "title": v} for k, v in allowed.items()],
        "cap_kw": cap_kw,
        "peak_real_kw": round(max_real_hp, 1),
        "peak_guarded_kw": round(max_guard_hp, 1),
        "kw_shaved": kw_shaved,
        "kw_hp_pen": kw_hp_pen,
        "savings_pen": savings_pen,
        "timeline": timeline,
        "series": series,
    }
