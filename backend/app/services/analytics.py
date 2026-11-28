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

if str(settings.root_dir) not in sys.path:
    sys.path.insert(0, str(settings.root_dir))

from pipelines.parse_kallpa_pdf import (  # noqa: E402
    marginal_kw_hp_pen,
    marginal_kwh_hfp_pen,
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


def get_dashboard_payload(tc: float | None = None, month: str | None = None) -> dict[str, Any]:
    tc_val = round(tc if tc and tc > 0 else settings.DEFAULT_EXCHANGE_RATE_PEN, 4)
    invoices = load_active_invoices()
    if not invoices:
        raise RuntimeError("No hay facturas activas en data/gold/invoices_active.json")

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

    forecast = compute_forecast_30d(invoices, tc_val)

    return {
        "site": load_topology()["site"],
        "exchange_rate": tc_val,
        "selected_month": selected_ym,
        "active_months": [{"ym": i["ym"], "label": i["label"]} for i in invoices],
        "has_september": has_september,
        "current_kpis": current_forensic,
        "monthly_forensic": monthly_forensic,
        "hourly_profile": hourly_profile,
        "pareto_circuits": pareto_circuits,
        "anomalies": anomalies,
        "forecast_30d": forecast,
    }


def get_peak_guard_replay(
    episode: str = "2026-07-25",
    tc: float | None = None,
) -> dict[str, Any]:
    """Genera el replay 15-min real de un episodio de arranque simultáneo de Chillers."""
    tc_val = round(tc if tc and tc > 0 else settings.DEFAULT_EXCHANGE_RATE_PEN, 4)
    allowed = {"2026-07-25": "25 de Julio 2026 (18:15–18:45 h)", "2026-07-03": "03 de Julio 2026 (18:30–20:15 h)"}
    ep_date = episode if episode in allowed else "2026-07-25"

    invoices = load_active_invoices()
    # Usar factura de Julio si existe en bronze/all para valorar el episodio real de Julio
    all_path = settings.data_bronze / "invoices_all.json"
    all_invs = json.loads(all_path.read_text(encoding="utf-8")) if all_path.exists() else invoices
    jul_inv = next((i for i in all_invs if i["ym"] == "2026-07"), invoices[-1])
    kw_hp_pen = marginal_kw_hp_pen(jul_inv, tc_val, include_vad=False)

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

    cap_kw = 465.0
    series = []
    max_real_hp = 0.0
    max_guard_hp = 0.0
    for r in rows:
        hhmm, sum3, hvac, ch1, ch2, alum = r[0], float(r[1]), float(r[2]), float(r[3]), float(r[4]), float(r[5])
        is_hp_slot = "18:00" <= hhmm <= "20:45"
        # En Hora Punta (18:00-20:45), Peak-Guard escalona Chiller 2 si SUM3 supera 465 kW
        if is_hp_slot and sum3 > cap_kw and ch1 > 80 and ch2 > 40:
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

    kw_shaved = round(max(max_real_hp - max_guard_hp, 0.0), 1)
    savings_pen = round(kw_shaved * kw_hp_pen, 2)

    timeline = (
        [
            {"time": "18:02", "stage": "Detección", "detail": "Sensor Chiller 1 en 149.4 kW y arranque detectado en Chiller 2."},
            {"time": "18:05", "stage": "Predicción", "detail": "Agente proyecta cruce sobre umbral 465 kW en bloque 18:15–18:45."},
            {"time": "18:08", "stage": "Acción Autónoma", "detail": "Escalonamiento CHILL2 + alerta preventiva al operador de tienda."},
            {"time": "18:30", "stage": "Impacto", "detail": f"Pico HP contenido en {max_guard_hp:.1f} kW (vs {max_real_hp:.1f} kW): S/ {savings_pen:,.0f} salvados."},
        ]
        if ep_date == "2026-07-25"
        else [
            {"time": "18:15", "stage": "Detección", "detail": "Chiller 1 (114 kW) + Chiller 2 (78 kW) operan juntos antes del pico."},
            {"time": "18:20", "stage": "Predicción", "detail": "Rampa hacia 519–527 kW en Hora Punta (lleva factura julio a 601 kW)."},
            {"time": "18:22", "stage": "Acción Autónoma", "detail": "Bloqueo secuencial de CHILL2 por 30 min manteniendo confort térmico."},
            {"time": "20:00", "stage": "Impacto", "detail": f"Pico HP contenido en {max_guard_hp:.1f} kW (vs {max_real_hp:.1f} kW): S/ {savings_pen:,.0f} salvados."},
        ]
    )

    return {
        "episode": ep_date,
        "title": allowed[ep_date],
        "cap_kw": cap_kw,
        "peak_real_kw": round(max_real_hp, 1),
        "peak_guarded_kw": round(max_guard_hp, 1),
        "kw_shaved": kw_shaved,
        "kw_hp_pen": kw_hp_pen,
        "savings_pen": savings_pen,
        "timeline": timeline,
        "series": series,
    }
