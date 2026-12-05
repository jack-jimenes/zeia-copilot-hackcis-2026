"""Analítica de los recibos y las mediciones de cada sede."""

from __future__ import annotations

import hashlib
import json
import sys
from calendar import monthrange
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import duckdb

from app.core.config import settings
from app.services.custom_sites import ARCHETYPE_BENCHMARKS
from app.services.storage import SiteNotFound, storage
from app.services.iot_stream import LIVE_STATUS, iot_status
from app.services import anomalies, bill, historical_replay, projection, spend, telemetry_publisher
from app.services.history_ingest import daily_series
from app.services.pdf_ingest import refresh_invoices

if str(settings.root_dir) not in sys.path:
    sys.path.insert(0, str(settings.root_dir))

from pipelines.parse_kallpa_pdf import (  # noqa: E402
    marginal_kw_hp_pen,
    marginal_kwh_hfp_pen,
    marginal_kwh_hp_pen,
)

PROJECTION_STATUS = "PROYECCIÓN · POR VALIDAR"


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


_SHORT_MONTHS = ("Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul", "Ago", "Sep", "Oct", "Nov", "Dic")


def _month_label(ym: str, fallback: str | None = None) -> str:
    if ym and len(ym) == 7 and ym[4] == "-" and ym[:4].isdigit() and ym[5:7].isdigit():
        month_num = int(ym[5:7])
        if 1 <= month_num <= 12:
            return f"{_SHORT_MONTHS[month_num - 1]} {ym[:4]}"
    return fallback or ym


def _reference_breakdown(invoice: dict, base: dict, tc: float) -> dict:
    """Lo que dice el recibo, sin supuestos: total, precios, efecto de precio y recargo por reactiva.

    Lo evitable de noche y de potencia solo se cuantifica con telemetría (ver `_apply_history`).
    """
    usd = invoice.get("total_usd", 0)
    pen = invoice.get("total_pen", 0)
    total = bill.total_pen(invoice, tc)
    base_total = bill.total_pen(base, tc)
    energy = invoice.get("medidor_kwh", 0)
    priced = "brg_factor" in invoice
    reactive_charge = invoice.get("reactiva_pen_con_igv", 0) + invoice.get("reactive_usd", 0) * tc
    energy_price = (marginal_kwh_hfp_pen(invoice, tc) if priced
                    else ((total - reactive_charge) / energy if energy else 0))
    peak_price = marginal_kw_hp_pen(invoice, tc) if priced else 0
    reactive = round(min(max(reactive_charge, 0), total), 2)
    market, market_lines = spend.price_effect(invoice, base, tc) if invoice.get("ym") != base.get("ym") else (0.0, [])
    return {
        "ym": invoice.get("ym", ""), "label": _month_label(invoice.get("ym", ""), invoice.get("label", "")),
        "total_usd": usd, "total_pen_raw": pen, "total_bill_pen": total, "base_bill_pen": base_total,
        "base_ym": base.get("ym"),
        "base_operativa_pen": round(max(total - max(market, 0) - reactive, 0), 2),
        "delta_vs_apr_pen": round(total - base_total, 2), "efecto_mercado_pen": round(market, 2),
        "efecto_mercado_detalle": market_lines,
        "efecto_volumen_y_otros_pen": round(total - base_total - market, 2), "desperdicio_total_pen": reactive,
        "desperdicio_nocturno_pen": 0.0, "desperdicio_nocturno_usd": 0.0,
        "desperdicio_picos_hp_pen": 0.0, "desperdicio_reactiva_pen": reactive,
        "reactive_billed_kvarh": invoice.get("reactiva_kvarh"),
        "reactive_billed_pen": invoice.get("reactiva_pen_con_igv"),
        "evitable_night_kwh": 0.0, "recoverable_peak_kw": 0.0,
        "kwh_hfp_pen": round(energy_price, 4), "kwh_hp_pen": round(marginal_kwh_hp_pen(invoice, tc), 4) if priced else round(energy_price, 4),
        "kw_hp_pen": peak_price, "rate_basis": "marginal" if priced else "promedio",
        "pu_tabla_usd_mwh": invoice.get("pu_tabla_usd_mwh", 0),
        "pu_efectivo_hp_usd_mwh": invoice.get("pu_efectivo_hp_usd_mwh", 0),
        "pu_efectivo_hfp_usd_mwh": invoice.get("pu_efectivo_hfp_usd_mwh", 0),
        "demanda_coincidente_kw": invoice.get("demanda_coincidente_kw", 0),
        "demanda_max_hp_kw": invoice.get("demanda_max_hp_kw", 0),
        "factor_carga": invoice.get("factor_carga", 0), "medidor_kwh": energy,
        "sum3_kwh": 0, "covered_pct": 0, "unmetered_pct": 100 if energy else 0, "unmetered_kwh": energy,
        "estimated": bool(invoice.get("estimated")),
        "extraction_ok": (all(check.get("ok") is not False for check in invoice["validation"])
                          if invoice.get("validation") else None),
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
            excess_kwh = (curr_val - prev_avg) * (row["covered_hours"] / 24 if unit == "kWh/día" else 1)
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
                "wasted_kwh": round(excess_kwh, 1),
                "est_impact_pen": round(excess_kwh * row["energy_price"], 2) if row.get("energy_price") else None,
                "title": f"{name} superó el umbral +30 % (+{variacion} %)",
                "business_summary": msg,
                "action_steps": f"Auditar horario de operación y carga conectada en {name} ({dwg_code}).",
            })
    alerts.sort(key=lambda item: -item["variacion_pct"])
    anomalies.sort(key=lambda item: -item["metric_kw"])
    return alerts, anomalies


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


_DAILY_CACHE: dict[tuple[str, str], dict[str, list[dict]]] = {}


def _tariff_rates(invoices: list[dict], months: dict, tc: float) -> dict[str, dict]:
    """Precio por kWh (hora punta / fuera de punta) y por kW de cada mes: el recibo del mes o el último anterior."""
    rates = {}
    billed = {row["ym"] for row in invoices if not row.get("estimated")}
    real = [row for row in invoices if not row.get("estimated")]
    for ym in sorted(set(months) | billed):
        tariff = projection.tariff_for(real, ym, months, tc, exact=ym in billed)
        if not tariff.get("priced"):
            continue
        rates[ym] = {"hp": tariff["hp_rate_pen"], "hfp": tariff["hfp_rate_pen"], "kw_hp": tariff["kw_hp_pen"],
                     "source_ym": tariff["source_ym"], "basis": "marginal" if tariff["detailed"] else "promedio"}
    return rates


def _telemetry_context(site: dict, summary: dict, stream: dict | None, invoices: list[dict],
                       circuits: list[dict], tc: float) -> dict:
    """Fuente de lecturas de 15 minutos y corte vigente: reproducción, flujo publicado o histórico cargado."""
    source = (stream or {}).get("source")
    if source:
        key, revision = source["key"], source["revision"]
        cutoff = None if stream.get("closed") else source["cutoff"]
    else:
        key = site.get("silver_parquet_path")
        stamp = {ym: values.get("site") for ym, values in sorted(summary.get("months", {}).items())}
        revision = hashlib.sha256(json.dumps(stamp, sort_keys=True, default=str).encode()).hexdigest()
        cutoff = None
    names = {row["normalized_code"]: {"raw_code": row.get("raw_code", row["normalized_code"]),
                                      "friendly_name": row.get("friendly_name", row["normalized_code"]),
                                      "area_id": row.get("area_id", "")} for row in circuits}
    return {"data": anomalies.analysis(key, revision), "cutoff": cutoff, "live": cutoff is not None, "names": names,
            "rates": _tariff_rates(invoices, summary.get("months", {}), tc),
            "coincident": anomalies.coincident_stamps(invoices)}


def _with_daily_history(site: dict, months: dict, skip: set[str]) -> dict:
    """Completa el resumen diario de históricos cargados antes de que existiera, leyendo el silver una vez."""
    missing = [ym for ym, values in months.items() if values.get("site") and ym not in skip
               and (not values.get("days") or "sampled_kwh" not in values["days"][0])]
    path = site.get("silver_parquet_path")
    if not missing or not path:
        return months
    stamp = json.dumps({ym: values.get("site") for ym, values in sorted(months.items())}, sort_keys=True)
    key = (path, stamp)
    if key not in _DAILY_CACHE:
        content = storage.get_asset(path)
        if not content:
            return months
        with TemporaryDirectory() as folder, duckdb.connect() as con:
            file = Path(folder) / "silver.parquet"
            file.write_bytes(content)
            con.execute("CREATE TEMP TABLE silver AS SELECT * FROM read_parquet(?)", [str(file)])
            _DAILY_CACHE.clear()
            _DAILY_CACHE[key] = daily_series(con)
    days = _DAILY_CACHE[key]
    return {ym: ({**values, "days": days[ym]} if ym in missing and ym in days else values) for ym, values in months.items()}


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
    # Los recibos leídos con una versión anterior del lector se releen desde su PDF original.
    invoices = [row["payload"] for row in refresh_invoices(storage.invoices(owner, resolved))] if site else []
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
    if not month and (periods or invoice_periods):
        month = max(periods | invoice_periods)
    historical_only = bool(site and month and month not in invoice_periods)
    billed = list(invoices)
    outlook = None
    september_months = [period for period in sorted(periods) if period.endswith("-09") and period[:4] + "-08" in periods]
    if site and (month in periods or september_months):
        months_with_days = _with_daily_history(site, summary.get("months", {}),
                                               {historical_replay.MONTH} if published else set())
    else:
        months_with_days = {}
    if site and month in periods:
        outlook = projection.build_outlook(months_with_days, billed, month, tc,
                                           latest=month == max(periods | invoice_periods, default=None))
    if historical_only:
        # Sin recibo, el mes se analiza con un recibo estimado a partir de la telemetría y la tarifa vigente.
        estimated = projection.estimated_invoice(outlook, billed) or {"ym": month, "label": _month_label(month)}
        invoices = sorted([*invoices, estimated], key=lambda row: row["ym"])
    dashboard = _reference_dashboard(site, invoices, storage.approvals(owner, resolved) if site else {},
                                    _available_sites(sites), tc, month)
    dashboard["month_outlook"] = outlook
    comparisons = {period: bill.monthly_change(billed, period, tc) for period in sorted(invoice_periods)}
    increases = {}
    for period, comparison in comparisons.items():
        if not comparison or comparison["previous_month"][:4] != period[:4] or comparison["bill_delta"] <= 0:
            continue
        year = period[:4]
        if year not in increases or comparison["bill_delta"] > increases[year]["bill_delta"]:
            increases[year] = {**comparison, "month": period}
    september_forecasts = {}
    for period in september_months:
        forecast = projection.meter_forecast(months_with_days, period)
        if forecast and forecast["through_month"] == period[:4] + "-08":
            september_forecasts[period[:4]] = forecast
    dashboard["annual_findings"] = {"bill_increases": increases, "september_forecasts": september_forecasts}
    dashboard["monthly_change"] = comparisons.get(dashboard["selected_month"])
    change = dashboard["monthly_change"]
    if change:
        history = summary.get("months", {})
        old = history.get(change["previous_month"], {})
        new = history.get(dashboard["selected_month"], {})
        # Comparar potencia media evita atribuir a la operación la distinta duración de los meses.
        def night_average(period: dict) -> float | None:
            stats = period.get("site", {})
            hours = stats.get("night_hours") or 0
            return stats["night_kwh"] / hours if hours >= 7 * 8 and stats.get("night_kwh") is not None else None

        before, after = night_average(old), night_average(new)
        if before is not None and after is not None and old.get("circuits", {}).keys() == new.get("circuits", {}).keys():
            change["night_kw_delta"] = round(after - before, 1)
    if outlook:
        current_kpis = dashboard["current_kpis"]
        forecast = projection.forecast_from_outlook(outlook, current_kpis["desperdicio_total_pen"],
                                                    current_kpis["evitable_night_kwh"])
        if forecast:
            dashboard["forecast_30d"] = forecast
    if settings.ADMIN_USER_IDS.strip():
        dashboard["managed_onboarding"] = True
    if include_agent_data:
        dashboard["agent_data"] = {
            "invoices": billed,
            "outlook": outlook,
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
        telemetry = _telemetry_context(site, summary, replay or published, billed, circuits, tc)
        telemetry["approvals"] = storage.approvals(owner, resolved)
        _apply_history(dashboard, site, floors, circuits=circuits, invoices=invoices, partial_replay=partial_replay,
                       telemetry=telemetry)
        if historical_only and outlook and outlook["status"] != "SIN_LECTURAS":
            # Sin recibo, el cambio frente al mes anterior se explica con lo medido día a día.
            dashboard["month_progress"] = projection.month_progress(
                months_with_days, dashboard["selected_month"], outlook["tariff"], circuits)
        live = replay["status"] if replay else iot_status(owner, resolved, verify_owner=False)
        if (replay or published) and live.get("is_live"):
            # En vivo, las alertas son las anomalías en curso al último corte, con el mismo método del panel.
            live = {**live, "active_alerts": anomalies.latest_alerts(dashboard.get("anomaly_report"))}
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
    telemetry: dict | None = None,
) -> None:
    """Sobre el recibo, agrega lo medido: perfil, reparto por áreas, noches, demanda coincidente y anomalías."""
    month = dashboard["selected_month"]
    all_months = site.get("history_summary", {}).get("months", {})
    summary = all_months.get(month)
    dashboard["data_status"] = site.get("data_status", PROJECTION_STATUS)
    dashboard["floors"] = [public_floor(row, site["site_id"], month) for row in floors if row.get("floor_number")]
    telemetry = telemetry or {}
    data, names = telemetry.get("data"), telemetry.get("names", {})
    rates, cutoff = telemetry.get("rates") or {}, telemetry.get("cutoff")
    report = anomalies.report(data, month=month, cutoff=cutoff, names=names, rates=rates,
                              coincident=telemetry.get("coincident", {}), live=bool(telemetry.get("live")))
    dashboard["anomaly_report"] = report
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

    tc = float(dashboard.get("exchange_rate") or settings.DEFAULT_EXCHANGE_RATE_PEN)
    rate = rates.get(month)
    energy_price = rate["hfp"] if rate else 0.0
    kw_hp_pen = rate["kw_hp"] if rate else 0.0
    rate_note = (f"Precios del recibo de {_month_label(rate['source_ym'])}"
                 + (" (costo promedio por kWh)" if rate.get("basis") == "promedio" else "")) if rate else "Sin recibo con tarifa"

    catalogue_parents = {row.get("parent_code") for row in (circuits or []) if row.get("parent_code")}
    circuits_meta = {
        row["normalized_code"]: {
            "circuit_id": row["normalized_code"], "raw_code": row.get("raw_code", row["normalized_code"]),
            "friendly_name": row.get("friendly_name", row["normalized_code"]), "area_id": row.get("area_id", ""),
        }
        for row in (circuits or [])
    }

    # Regla +30 %: consumo diario de cada circuito frente al mes anterior.
    prev_ym = (date.fromisoformat(month + "-01") - timedelta(days=1)).isoformat()[:7]
    if all_months.get(prev_ym, {}).get("circuits"):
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
                hours = c_stats.get("covered_hours", site_hrs)
                if use_daily and not hours:
                    continue
                rows.append({
                    "circuit_id": code, "circuit_code": meta.get("raw_code", code),
                    "friendly_name": meta.get("friendly_name", code), "area_id": meta.get("area_id", ""),
                    "dwg_code": meta.get("raw_code", code),
                    "consumption": (c_kwh / hours) * 24.0 if use_daily else c_kwh,
                    "covered_hours": hours, "energy_price": energy_price,
                })
            return rows

        alerts_30, anom_30 = _compute_circuit_anomalies_30pct(
            _circuit_rows(summary, curr_hours), _circuit_rows(prev_summary, prev_hours), month, prev_ym, unit=unit,
        )
        dashboard["circuit_anomalies_30pct"] = alerts_30
        dashboard["anomalies"].extend(anom_30)

    # Noches: lo consumido sobre las noches más eficientes de cada circuito.
    night = anomalies.night_waste(data, month, cutoff, names, rate) if data else None
    closed_doors = spend.closed_doors(night, stats, energy_price, tc)
    dashboard["closed_doors_analysis"] = closed_doors
    kpis["evitable_night_kwh"] = closed_doors["evitable_night_kwh"]
    kpis["desperdicio_nocturno_pen"] = closed_doors["cost_pen"]
    kpis["desperdicio_nocturno_usd"] = closed_doors["cost_usd"]

    # Hora punta: pico medido del mes y, con el recibo, la carga en el intervalo de la demanda coincidente.
    peak_hp_raw = summary.get("peak_hp")
    if peak_hp_raw is None and not partial_replay and site.get("silver_parquet_path"):
        parquet_bytes = storage.get_asset(site["silver_parquet_path"])
        if parquet_bytes:
            peak_hp_raw = _peak_hp_from_silver_bytes(parquet_bytes, month)
    selected_inv = next((inv for inv in (invoices or []) if inv.get("ym") == month), None)
    stamp = telemetry.get("coincident", {}).get(month)
    coincident = anomalies.coincident_load(data, stamp, names) if data and stamp and (cutoff is None or stamp <= cutoff) else None
    peak = spend.peak_section(peak_hp_raw, circuits_meta, coincident, selected_inv, kw_hp_pen, tc)
    dashboard["peak_demand_hp"] = peak
    kpis["recoverable_peak_kw"] = peak["recoverable_peak_kw"]
    kpis["desperdicio_picos_hp_pen"] = peak["recoverable_peak_pen"]
    if peak["devices"]:
        top_names = ", ".join(f"{d['friendly_name']} ({d['kw']:,.1f} kW)" for d in peak["devices"][:3])
        dashboard["anomalies"].append({
            "anomaly_id": f"PICO_HP_{month.replace('-', '')}", "ym": month,
            "event_date": peak["peak_timestamp"] or month, "category": "PICO_HORA_PUNTA", "billing_scope": "MENSUAL",
            "severity": "ALTA" if peak["recoverable_peak_pen"] > 0 else "MEDIA",
            "circuit_id": peak["devices"][0]["circuit_id"], "friendly_name": top_names,
            "dwg_code": ", ".join(d["circuit_code"] for d in peak["devices"][:3]),
            "tablero": "Hora punta (18:00 a 23:00)", "time_window": "18:00 - 23:00 (hora punta)",
            "metric_kw": peak["peak_kw"], "wasted_kwh": 0.0, "est_impact_pen": peak["recoverable_peak_pen"],
            "title": f"Pico medido en hora punta: {peak['peak_kw']:,.1f} kW",
            "business_summary": (f"El pico medido en hora punta fue {peak['peak_kw']:,.1f} kW "
                                 f"({peak['peak_timestamp'] or month}), con {top_names}. {peak['basis']}"),
            "action_steps": "Escalonar el arranque de los equipos de mayor carga durante 18:00–23:00.",
        })

    # Reactiva: el recargo es del recibo; la telemetría solo señala dónde se origina.
    reactive_pen = float(kpis.get("desperdicio_reactiva_pen") or 0)
    reactive_top = spend.reactive_sources(summary.get("circuits", {}), circuits_meta, catalogue_parents)
    kpis["reactive_sources"] = reactive_top
    kpis["desperdicio_total_pen"] = round(closed_doors["cost_pen"] + peak["recoverable_peak_pen"] + reactive_pen, 2)
    dashboard["savings_ledger"] = spend.ledger(
        night=night, peak=peak, reactive_pen=reactive_pen, reactive_kvarh=kpis.get("reactive_billed_kvarh"),
        reactive_top=reactive_top, approvals=telemetry.get("approvals", {}), data_status=dashboard["data_status"],
        rate_note=rate_note,
    )
    ledger = dashboard["savings_ledger"]
    dashboard["proactive_decision"] = ({**ledger[0], "why_now": ledger[0]["event_impact_text"]} if ledger else None)
    savings_by_area: dict[str, float] = {}
    for item in ledger:
        savings_by_area[item["area_id"]] = savings_by_area.get(item["area_id"], 0.0) + item["monthly_savings_pen"]
    areas = spend.measured_areas(summary, kpis["total_bill_pen"], kpis["covered_pct"], savings_by_area)
    if areas:
        dashboard["business_areas"] = areas


def _reference_dashboard(site: dict, invoices: list[dict], approvals: dict, sites: list[dict],
                         tc: float, month: str | None) -> dict:
    """Vista del recibo. Sin telemetría no se reparte por áreas ni se inventa un perfil horario."""
    history = [_reference_breakdown(row, invoices[0], tc) for row in invoices]
    current = next((row for row in history if row["ym"] == month), history[-1] if history else _reference_breakdown({}, {}, tc))
    current_inv = next((row for row in invoices if row.get("ym") == current["ym"]), None)
    ledger = spend.ledger(
        night=None, peak={"recoverable_peak_pen": 0.0}, reactive_pen=current["desperdicio_reactiva_pen"],
        reactive_kvarh=current.get("reactive_billed_kvarh"), reactive_top=[], approvals=approvals,
        data_status=PROJECTION_STATUS if current["estimated"] else "RECIBO",
        rate_note="Monto impreso en el recibo",
    ) if site else []
    top = {**ledger[0], "why_now": ledger[0]["event_impact_text"]} if ledger else None
    site_id = site.get("site_id", "")
    return {
        "empty_state": not site, "available_sites": sites, "site_id": site_id, "data_status": PROJECTION_STATUS,
        "is_simulated": False, "plan_asset_url": f"/api/sites/{site_id}/plan" if site.get("plan_key") else None,
        "plan_type": site.get("plan_type"),
        "proactive_decision": top, "exchange_rate": tc, "selected_month": current["ym"],
        "site": {
            "client": "", "branch": site.get("name", ""),
            "supply_id": (current_inv or {}).get("suministro", ""), "utility": "",
            "brg": (current_inv or {}).get("brg", ""),
            "contracted_power_hp_kw": (current_inv or {}).get("potencia_contratada_kw"),
            "contracted_power_hfp_kw": (current_inv or {}).get("potencia_contratada_hfp_kw"),
            "peak_hours_window": "18–23 h", "operating_hours_window": "", "closed_doors_window": "23–07 h",
            "unmetered_share_note": "Sin telemetría por circuito, el recibo no se reparte por áreas.",
        },
        "active_months": [{"ym": row["ym"], "label": row["label"]} for row in history],
        "has_september": any(row["ym"] == "2026-09" for row in history), "current_kpis": current,
        "monthly_forensic": history, "hourly_profile": [], "circuit_profiles": {}, "pareto_circuits": [],
        "anomalies": [], "forecast_30d": reference_forecast(current, current["desperdicio_total_pen"], current["evitable_night_kwh"]),
        "business_areas": [], "floor_comparison": [], "savings_ledger": ledger,
        "bill_breakdown": bill.bill_breakdown(current_inv, tc),
        "floors": [],
        "has_invoice": bool(history),
        "circuit_anomalies_30pct": [],
        "closed_doors_analysis": spend.closed_doors(None, {}, current["kwh_hfp_pen"], tc),
        "peak_demand_hp": spend.peak_section(None, {}, None, current_inv, current["kw_hp_pen"], tc),
        "anomaly_report": None,
    }


def get_dashboard_payload(
    tc: float | None = None,
    month: str | None = None,
    site_id: str | None = None,
    *,
    owner_id: str | None = None,
    include_agent_data: bool = False,
) -> dict[str, Any]:
    tc_val = round(tc if tc and tc > 0 else settings.DEFAULT_EXCHANGE_RATE_PEN, 4)
    if owner_id is None:
        return _reference_dashboard({}, [], {}, [], tc_val, month)
    return _owned_dashboard(owner_id, site_id, tc_val, month, include_agent_data)


def _owned_portfolio(sites: list[dict], tc: float, month: str | None) -> dict:
    savings = [site["recoverable_waste_monthly_pen"] for site in sites if site["monthly_bill_pen"] is not None]
    average = round(sum(savings) / len(savings), 2) if savings else None
    projection = compute_chain_projection(average, 300, len(savings)) if average is not None else {}
    return {
        "empty_state": not sites, "available_sites": [
            {"site_id": site["site_id"], "name": site["name"], "data_status": site["data_status"],
             "is_simulated": False, "archetype_label": site["format"]} for site in sites
        ],
        "month": month or "", "month_label": month or "Último recibo por sede", "exchange_rate": tc,
        "disclaimer": "Importes según recibo. Las oportunidades de ahorro son estimaciones por validar.",
        "portfolio_kpis": {
            "audited_sites": len(savings), "simulated_preview_sites": 0, "chain_scale_reference": 300,
            "reference_monthly_waste_pen": average, "reference_annual_savings_pen": round(average * 12, 2) if savings else None,
            "projected_300_annual_savings_pen": projection.get("annual_savings_pen"),
            "projected_300_low_pen": projection.get("annual_range_low_pen"),
            "projected_300_high_pen": projection.get("annual_range_high_pen"), "archetype_mix": projection.get("archetype_mix", []),
        },
        "sites": sites,
    }


def get_portfolio_summary(tc: float | None = None, month: str | None = None, *,
                          owner_id: str | None = None) -> dict[str, Any]:
    """Compara los recibos visibles de las sedes del usuario."""
    tc_val = round(tc if tc and tc > 0 else settings.DEFAULT_EXCHANGE_RATE_PEN, 4)
    if owner_id is None:
        return _owned_portfolio([], tc_val, month)
    sites = []
    for site in storage.list_sites(owner_id):
        invoices = [row["payload"] for row in refresh_invoices(storage.invoices(owner_id, site["site_id"]))]
        replay = (historical_replay.view(owner_id, site["site_id"])
                  if not telemetry_publisher.uses_dataset(site) and site["site_id"] not in telemetry_publisher.configured_sites()
                  else None)
        published = replay or telemetry_publisher.site_history(site)
        if published:
            invoices = historical_replay.visible_invoices(invoices, published["closed"])
        candidates = [row for row in invoices if not month or row["ym"] == month]
        current = _reference_breakdown(candidates[-1], invoices[0], tc_val) if candidates else {}
        bill = current.get("total_bill_pen")
        waste = current.get("desperdicio_total_pen")
        sites.append({
            "site_id": site["site_id"], "name": site["name"], "city": "",
            "format": ARCHETYPE_BENCHMARKS[site["archetype"]]["label"], "data_status": "RECIBO" if current else "Sin recibo del período",
            "is_simulated": False, "monthly_bill_pen": bill, "recoverable_waste_monthly_pen": waste,
            "recoverable_waste_annual_pen": round(waste * 12, 2) if current else None,
            "night_waste_pen": current.get("desperdicio_nocturno_pen"), "peak_waste_pen": current.get("desperdicio_picos_hp_pen"),
            "reactive_waste_pen": current.get("desperdicio_reactiva_pen"),
            "waste_pct_of_bill": round(100 * waste / bill, 1) if bill else None,
            "covered_pct": current.get("covered_pct"), "top_issue": "Oportunidades por validar" if current else "—",
        })
    sites.sort(key=lambda row: (row["monthly_bill_pen"] is None, -(row["recoverable_waste_monthly_pen"] or 0)))
    return _owned_portfolio(sites, tc_val, month)
