"""Proyección del mes en curso y del siguiente a partir de la telemetría.

La telemetría manda: lo medido día a día más el patrón por día de semana de las últimas semanas.
El recibo solo aporta la tarifa vigente (precios, cargos fijos, factor de cobertura) y, cuando llega,
sirve para conciliar lo proyectado contra lo facturado.
"""

from __future__ import annotations

import math
import sys
from calendar import monthrange
from datetime import date
from statistics import mean, pstdev
from typing import Any

from app.core.config import settings

if str(settings.root_dir) not in sys.path:
    sys.path.insert(0, str(settings.root_dir))

from pipelines.parse_kallpa_pdf import (  # noqa: E402
    marginal_kw_hp_pen,
    marginal_kwh_hfp_pen,
    marginal_kwh_hp_pen,
)

DAY_INTERVALS = 96
PROFILE_DAYS = 56
MIN_DAY_INTERVALS = 48
Z90 = 1.2816
REACTIVE_FREE_RATIO = 0.30  # En Perú se factura la reactiva que excede el 30 % de la energía activa.
MIDMONTH_DAY = 15
_SHORT_MONTHS = ("Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul", "Ago", "Sep", "Oct", "Nov", "Dic")
_DETAILED_KEYS = ("brg_factor", "pu_efectivo_hp_usd_mwh", "pu_efectivo_hfp_usd_mwh", "peajes_var_pen_kwh",
                "fise_ler_pen_kwh", "potencia_pu_usd_kw", "peaje_principal_pu_pen_kw", "hp_mwh", "hfp_mwh")


def month_label(ym: str) -> str:
    return f"{_SHORT_MONTHS[int(ym[5:7]) - 1]} {ym[:4]}"


def next_ym(ym: str) -> str:
    year, month = int(ym[:4]), int(ym[5:7])
    return f"{year + month // 12}-{month % 12 + 1:02d}"


def _month_dates(ym: str) -> list[date]:
    year, month = int(ym[:4]), int(ym[5:7])
    return [date(year, month, day) for day in range(1, monthrange(year, month)[1] + 1)]


def _total_pen(invoice: dict, tc: float) -> float:
    return float(invoice.get("total_pen") or 0) + float(invoice.get("total_usd") or 0) * tc


def _reactive_pen(invoice: dict, tc: float) -> float:
    return float(invoice.get("reactiva_pen_con_igv") or 0) + float(invoice.get("reactive_usd") or 0) * tc


def _valid_invoice(invoice: dict, tc: float) -> bool:
    return float(invoice.get("medidor_kwh") or 0) > 0 and _total_pen(invoice, tc) > 0


def _monthly_equivalent_kwh(site_stats: dict | None, ym: str) -> float:
    """kWh medidos llevados al mes completo, solo si hay al menos una semana de lecturas."""
    if not site_stats:
        return 0.0
    hours = float(site_stats.get("covered_hours") or 0)
    if hours < 24 * 7:
        return 0.0
    return float(site_stats.get("energy_kwh") or 0) * len(_month_dates(ym)) * 24 / hours


def tariff_for(invoices: list[dict], month: str, months: dict, tc: float, *, strict: bool = False,
               exact: bool = False) -> dict:
    """Tarifa vigente: la del último recibo anterior al mes (o del mismo mes si no hay anterior y no es estricto).

    Con `exact`, la del recibo del propio mes: sirve para separar el efecto precio en la conciliación.
    """
    valid = [row for row in invoices if _valid_invoice(row, tc)]
    source = None if exact else next((row for row in reversed(valid) if row["ym"] < month), None)
    if source is None and (exact or not strict):
        source = next((row for row in reversed(valid) if row["ym"] == month), None)
    if source is None:
        # Sin recibo no hay precio: la proyección queda en kWh y los montos en cero, marcados como sin tarifa.
        return {"source_ym": None, "source_label": None, "detailed": False, "priced": False, "hp_rate_pen": 0.0,
                "hfp_rate_pen": 0.0, "kw_hp_pen": 0.0, "fixed_pen": 0.0, "reactive_rate_pen": None,
                "reactive_flat_pen": 0.0, "coverage_factor": 1.0, "invoice": None}
    total = _total_pen(source, tc)
    reactive = _reactive_pen(source, tc)
    billed_kwh = float(source["medidor_kwh"])
    detailed = all(key in source for key in _DETAILED_KEYS)
    if detailed:
        hp_rate = marginal_kwh_hp_pen(source, tc)
        hfp_rate = marginal_kwh_hfp_pen(source, tc)
        kw_rate = marginal_kw_hp_pen(source, tc, include_vad=False)
        energy = source["hp_mwh"] * 1000 * hp_rate + source["hfp_mwh"] * 1000 * hfp_rate
        demand = float(source.get("demanda_coincidente_kw") or 0) * kw_rate
        fixed = max(total - energy - demand - reactive, 0.0)
    else:
        hp_rate = hfp_rate = max(total - reactive, 0.0) / billed_kwh
        kw_rate, fixed = 0.0, 0.0
    measured = _monthly_equivalent_kwh(months.get(source["ym"], {}).get("site"), source["ym"])
    coverage = billed_kwh / measured if measured > 0 else 1.0
    coverage = coverage if 0.5 <= coverage <= 5 else 1.0
    # La reactiva se proyecta como S/ por kVArh de exceso medido: así se calibra también la sub-medición de kVAr.
    reactive_rate = None
    if reactive > 0 and measured > 0:
        stats = months[source["ym"]]["site"]
        scale = len(_month_dates(source["ym"])) * 24 / float(stats["covered_hours"])
        excess = max(float(stats.get("reactive_kvarh") or 0) - REACTIVE_FREE_RATIO * float(stats["energy_kwh"]), 0)
        excess *= scale * coverage
        reactive_rate = reactive / excess if excess > 0 else None
    return {
        "source_ym": source["ym"], "source_label": month_label(source["ym"]), "detailed": detailed, "priced": True,
        "hp_rate_pen": hp_rate, "hfp_rate_pen": hfp_rate, "kw_hp_pen": kw_rate, "fixed_pen": fixed,
        "reactive_rate_pen": reactive_rate, "reactive_flat_pen": reactive, "coverage_factor": coverage, "invoice": source,
    }


def _all_days(months: dict) -> list[dict]:
    return sorted((day for values in months.values() for day in values.get("days", [])), key=lambda row: row["date"])


def _normalized(day: dict) -> dict:
    scale = DAY_INTERVALS / max(int(day.get("intervals") or DAY_INTERVALS), 1)
    return {key: float(day.get(key) or 0) * scale for key in ("energy_kwh", "hp_kwh", "night_kwh", "reactive_kvarh")}


def _profile(pool: list[dict], months: dict, before: str) -> dict | None:
    """Patrón esperado por día de semana (media y desviación) más el pico esperado en Hora Punta."""
    full = [day for day in pool if int(day.get("intervals") or 0) >= MIN_DAY_INTERVALS]
    if full:
        rows = [(int(day["dow"]), _normalized(day)) for day in full]
        overall = {key: mean(values[key] for _, values in rows) for key in rows[0][1]}
        overall_std = pstdev([values["energy_kwh"] for _, values in rows]) if len(rows) > 1 else 0.0
        by_dow = {}
        for dow in range(1, 8):
            same = [values for weekday, values in rows if weekday == dow]
            if same:
                by_dow[dow] = {key: mean(values[key] for values in same) for key in overall}
                by_dow[dow]["std"] = pstdev([values["energy_kwh"] for values in same]) if len(same) > 1 else overall_std
        peaks = sorted(float(day.get("peak_hp_kw") or 0) for day in full)
        p90 = peaks[min(len(peaks) - 1, math.ceil(0.9 * len(peaks)) - 1)]
        return {"by_dow": by_dow, "overall": {**overall, "std": overall_std}, "peak_hp_p90": p90,
                "peak_hp_max": peaks[-1], "basis": "dias", "sample_days": len(full)}
    # Históricos sin resumen diario: promedio del último mes medido.
    previous = [ym for ym in sorted(months) if ym <= before and months[ym].get("site")]
    if not previous:
        return None
    stats = months[previous[-1]]["site"]
    hours = float(stats.get("covered_hours") or 0)
    if hours <= 0:
        return None
    daily = float(stats["energy_kwh"]) * 24 / hours
    hp_share = sum(row.get("energy_kwh", 0) for row in months[previous[-1]].get("hours", []) if 18 <= row["hr"] <= 22)
    hp_share = hp_share / float(stats["energy_kwh"]) if stats.get("energy_kwh") else 5 / 24
    overall = {"energy_kwh": daily, "hp_kwh": daily * hp_share, "night_kwh": float(stats.get("night_kwh") or 0) * 24 / hours,
               "reactive_kvarh": float(stats.get("reactive_kvarh") or 0) * 24 / hours, "std": 0.0}
    peak = float((months[previous[-1]].get("peak_hp") or {}).get("peak_kw") or stats.get("peak_kw") or 0)
    return {"by_dow": {}, "overall": overall, "peak_hp_p90": peak, "peak_hp_max": peak, "basis": "mensual",
            "sample_days": 0}


def _expected(profile: dict, day: date) -> dict:
    return profile["by_dow"].get(day.isoweekday(), profile["overall"])


def _close(ym: str, actual_days: list[dict], profile: dict, tariff: dict) -> dict:
    """Cierre del mes: lo medido más lo esperado para los días (o fracciones de día) que faltan."""
    dates = _month_dates(ym)
    cov = tariff["coverage_factor"]
    measured = {day["date"]: day for day in actual_days}
    totals = {"energy_kwh": 0.0, "hp_kwh": 0.0, "night_kwh": 0.0, "reactive_kvarh": 0.0}
    variance, daily, actual_kwh = 0.0, [], 0.0
    actual_peak = max((float(day.get("peak_hp_kw") or 0) for day in actual_days), default=0.0)
    for day in dates:
        key = day.isoformat()
        values = dict.fromkeys(totals, 0.0)
        kind = "projected"
        fraction = 1.0
        if key in measured:
            row = measured[key]
            for name in values:
                values[name] = float(row.get(name) or 0)
            actual_kwh += values["energy_kwh"]
            fraction = max(0.0, 1 - int(row.get("intervals") or DAY_INTERVALS) / DAY_INTERVALS)
            kind = "actual" if fraction == 0 else "partial"
        if fraction > 0:
            expected = _expected(profile, day)
            for name in values:
                values[name] += expected[name] * fraction
            variance += (expected["std"] * fraction) ** 2
        for name in values:
            totals[name] += values[name]
        energy_pen = cov * (values["hp_kwh"] * tariff["hp_rate_pen"]
                            + (values["energy_kwh"] - values["hp_kwh"]) * tariff["hfp_rate_pen"])
        daily.append({"date": key, "ym": ym, "kind": kind, "kwh": round(values["energy_kwh"] * cov, 2),
                      "energy_pen": energy_pen})
    remaining = any(row["kind"] != "actual" for row in daily)
    demand_kw = max(actual_peak, profile["peak_hp_p90"]) if remaining else actual_peak
    demand_low = actual_peak if actual_peak > 0 else profile["peak_hp_p90"]
    demand_high = max(actual_peak, profile["peak_hp_max"]) if remaining else actual_peak
    kw_rate = tariff["kw_hp_pen"]
    kvarh_excess = max(totals["reactive_kvarh"] - REACTIVE_FREE_RATIO * totals["energy_kwh"], 0) * cov
    if tariff["reactive_rate_pen"] and totals["reactive_kvarh"] > 0:
        reactive_pen = kvarh_excess * tariff["reactive_rate_pen"]
    else:
        reactive_pen = tariff["reactive_flat_pen"]
    energy_pen = sum(row["energy_pen"] for row in daily)
    demand_pen = demand_kw * cov * kw_rate
    overhead = tariff["fixed_pen"] + demand_pen + reactive_pen
    cumulative = 0.0
    blended = (tariff["hp_rate_pen"] + tariff["hfp_rate_pen"]) / 2 * cov
    for row in daily:
        cumulative += row["energy_pen"] + overhead / len(dates)
        row["cum_pen"] = round(cumulative, 2)
        row["energy_pen"] = round(row["energy_pen"], 2)
    sigma = math.sqrt(variance) * blended
    cost = energy_pen + overhead
    actual_rows = [row for row in daily if row["kind"] == "actual"]
    return {
        "ym": ym, "label": month_label(ym), "days_in_month": len(dates),
        "days_measured": len(measured), "as_of": max(measured) if measured else None,
        "complete": not remaining,
        "actual": {"kwh": round(actual_kwh * cov, 2),
                   "cost_pen": actual_rows[-1]["cum_pen"] if actual_rows else 0.0},
        "kwh": round(totals["energy_kwh"] * cov, 2), "hp_kwh": round(totals["hp_kwh"] * cov, 2),
        "night_kwh": round(totals["night_kwh"] * cov, 2),
        "cost_pen": round(cost, 2),
        "low_pen": round(max(cost - Z90 * sigma - (demand_kw - demand_low) * cov * kw_rate, 0), 2),
        "high_pen": round(cost + Z90 * sigma + (demand_high - demand_kw) * cov * kw_rate, 2),
        "energy_pen": round(energy_pen, 2), "demand_kw": round(demand_kw * cov, 2), "demand_pen": round(demand_pen, 2),
        "fixed_pen": round(tariff["fixed_pen"], 2), "reactive_pen": round(reactive_pen, 2),
        "reactive_excess_kvarh": round(kvarh_excess, 2),
        "daily": daily,
    }


def project(months: dict, invoices: list[dict], ym: str, tc: float, *,
            cutoff: str | None = None, strict_tariff: bool = False, own_tariff: bool = False) -> dict | None:
    """Cierre de `ym` usando solo lecturas hasta `cutoff` (fecha ISO incluida) y el patrón previo."""
    days = [day for day in _all_days(months) if cutoff is None or day["date"] <= cutoff]
    actual = [day for day in days if day["date"][:7] == ym]
    last = actual[-1]["date"] if actual else f"{ym}-00"
    pool = [day for day in days if day["date"] <= last][-PROFILE_DAYS:]
    profile = _profile(pool, months, ym)
    if profile is None:
        return None
    tariff = tariff_for(invoices, ym, months, tc, strict=strict_tariff, exact=own_tariff)
    result = _close(ym, actual, profile, tariff)
    result["profile_basis"] = profile["basis"]
    result["profile_days"] = profile["sample_days"]
    return result


def _public_tariff(tariff: dict) -> dict:
    return {key: round(value, 4) if isinstance(value, float) else value
            for key, value in tariff.items() if key != "invoice"}


def meter_forecast(months: dict, ym: str) -> dict | None:
    """Pronóstico previo al inicio del mes y contraste sobre los mismos medidores, sin ajustar al recibo."""
    prior = {period: values for period, values in months.items() if period < ym}
    if not prior:
        return None
    days = [day for day in _all_days(prior) if day.get("sampled_intervals", day["intervals"]) >= MIN_DAY_INTERVALS][-PROFILE_DAYS:]
    if not days:
        return None

    def full_day(day: dict) -> float:
        return day.get("sampled_kwh", day["energy_kwh"]) * DAY_INTERVALS / day.get("sampled_intervals", day["intervals"])

    typical = mean(full_day(day) for day in days)
    by_weekday = {dow: mean(full_day(day) for day in days if day["dow"] == dow) for dow in {day["dow"] for day in days}}
    dates = _month_dates(ym)
    expected = round(sum(by_weekday.get(day.isoweekday(), typical) for day in dates), 2)
    readings = months.get(ym, {}).get("days", [])
    complete = len(readings) == len(dates) and all(day["intervals"] == DAY_INTERVALS for day in readings)
    actual = round(sum(row["energy_kwh"] for row in readings), 2) if readings else None
    last_day = days[-1]["date"]
    return {"month": ym, "through_month": last_day[:7], "through_day": last_day, "expected_kwh": expected,
            "observed_kwh": actual, "days_observed": len(readings), "complete": complete,
            "diff_kwh": round(actual - expected, 2) if complete else None}


def build_outlook(months: dict, invoices: list[dict], month: str, tc: float, *, latest: bool) -> dict | None:
    """Proyección del mes seleccionado, del mes siguiente (si es el período más reciente) y conciliación."""
    if not month:
        return None
    invoice = next((row for row in invoices if row["ym"] == month and _valid_invoice(row, tc)), None)
    current = project(months, invoices, month, tc, strict_tariff=invoice is not None)
    if current is None:
        return None
    tariff = tariff_for(invoices, month, months, tc, strict=invoice is not None)
    reconciliation = None
    if invoice is not None:
        billed = round(_total_pen(invoice, tc), 2)
        midmonth = project(months, invoices, month, tc, cutoff=f"{month}-{MIDMONTH_DAY:02d}", strict_tariff=True)
        repriced = project(months, invoices, month, tc, own_tariff=True)
        # Efecto precio: cuánto de la diferencia se explica solo por el cambio de tarifa del mes.
        price_effect = round(repriced["cost_pen"] - current["cost_pen"], 2) if repriced else None
        reconciliation = {
            "invoice_pen": billed, "estimated_pen": current["cost_pen"],
            "diff_pen": round(current["cost_pen"] - billed, 2),
            "diff_pct": round(100 * (current["cost_pen"] - billed) / billed, 1) if billed else None,
            "price_effect_pen": price_effect,
            "consumption_diff_pct": round(100 * (repriced["cost_pen"] - billed) / billed, 1) if repriced and billed else None,
            "midmonth_projected_pen": midmonth["cost_pen"] if midmonth else None,
            "midmonth_diff_pct": round(100 * (midmonth["cost_pen"] - billed) / billed, 1) if midmonth and billed else None,
            "tariff_source_ym": tariff["source_ym"],
        }
    following = None
    if latest:
        target = next_ym(month)
        following = project(months, invoices, target, tc)
    if invoice is not None:
        status = "CONCILIADO"
    elif current["days_measured"] == 0:
        status = "SIN_LECTURAS"
    elif current["complete"]:
        status = "CERRADO_RECIBO_PENDIENTE"
    else:
        status = "EN_CURSO"
    visible = {ym: values for ym, values in months.items() if ym <= month}
    return {"status": status, "month": month, "tariff": _public_tariff(tariff), "current": current,
            "meter_forecast": meter_forecast(visible, month), "next_meter_forecast": meter_forecast(visible, next_ym(month)),
            "next": following, "reconciliation": reconciliation}


def forecast_from_outlook(outlook: dict, savings_pen: float, kwh_saved: float = 0.0) -> dict | None:
    """Próximos 30 días desde el último corte medido (no desde el último recibo)."""
    future = [row for block in (outlook.get("current"), outlook.get("next")) if block
              for row in block["daily"] if row["kind"] != "actual"]
    if not future:
        return None
    blocks = {block["ym"]: block for block in (outlook.get("current"), outlook.get("next")) if block}
    future = future[:30]
    cumulative = 0.0
    series = []
    for index, row in enumerate(future, start=1):
        block = blocks[row["ym"]]
        overhead = (block["cost_pen"] - block["energy_pen"]) / block["days_in_month"]
        cumulative += row["energy_pen"] + overhead
        saved_kwh = kwh_saved / block["days_in_month"]
        series.append({
            "day": index, "date": row["date"], "baseline_kwh": row["kwh"],
            "optimized_kwh": round(max(row["kwh"] - saved_kwh, 0), 2),
            "baseline_cum_pen": round(cumulative, 2),
            "optimized_cum_pen": round(max(cumulative - savings_pen * index / 30, 0), 2),
        })
    savings = min(max(savings_pen, 0), cumulative)
    first = outlook["current"] if outlook["current"] and future[0]["ym"] == outlook["current"]["ym"] else outlook["next"]
    return {"base_ym": first["ym"], "base_label": first["label"], "start_date": future[0]["date"],
            "projected_30d_pen": round(cumulative, 2), "optimized_30d_pen": round(cumulative - savings, 2),
            "projected_savings_30d_pen": round(savings, 2), "series": series}


_PRICE_KEYS = ("brg_factor", "pu_efectivo_hp_usd_mwh", "pu_efectivo_hfp_usd_mwh", "pu_tabla_usd_mwh",
               "peajes_var_pen_kwh", "fise_ler_pen_kwh", "potencia_pu_usd_kw", "peaje_principal_pu_pen_kw",
               "vad_hp_pu_pen_kw", "potencia_contratada_kw")


def estimated_invoice(outlook: dict | None, invoices: list[dict]) -> dict | None:
    """Recibo estimado del mes sin factura, para que las sugerencias no dependan del recibo."""
    current = outlook.get("current") if outlook else None
    if not current or outlook["status"] == "CONCILIADO" or current["days_measured"] == 0:
        return None
    source = next((row for row in invoices if row["ym"] == outlook["tariff"]["source_ym"]), {})
    # Los precios unitarios se heredan del recibo de referencia; los volúmenes salen de la telemetría.
    prices = {key: source[key] for key in _PRICE_KEYS if key in source} if outlook["tariff"]["detailed"] else {}
    return {
        **prices,
        "ym": current["ym"], "label": current["label"], "total_pen": current["cost_pen"], "total_usd": 0.0,
        "medidor_kwh": current["kwh"], "night_kwh": current["night_kwh"],
        "reactiva_pen_con_igv": current["reactive_pen"], "reactiva_kvarh": current["reactive_excess_kvarh"],
        "demanda_coincidente_kw": current["demand_kw"],
        "hp_mwh": round(current["hp_kwh"] / 1000, 4), "hfp_mwh": round((current["kwh"] - current["hp_kwh"]) / 1000, 4),
        "estimated": True,
    }


MIN_PROGRESS_DAYS = 7
MIN_CIRCUIT_CHANGE_PCT = 10.0


def previous_ym(ym: str) -> str:
    year, month = int(ym[:4]), int(ym[5:7])
    return f"{year - (month == 1)}-{(month - 2) % 12 + 1:02d}"


def _pct(value: float, base: float) -> float | None:
    return round(100 * value / base, 1) if base else None


def _circuit_changes(months: dict, month: str, previous: str, catalogue: list[dict], limit: int = 3) -> list[dict]:
    """Equipos cuyo consumo diario promedio más cambió frente al mes anterior (sin tableros que agrupan a otros)."""
    parents = {row.get("parent_code") for row in catalogue if row.get("parent_code")}
    names = {row["normalized_code"]: row for row in catalogue}
    before = months.get(previous, {}).get("circuits", {})
    rows = []
    for code, stats in months.get(month, {}).get("circuits", {}).items():
        old = before.get(code)
        hours = float(stats.get("covered_hours") or 0)
        old_hours = float((old or {}).get("covered_hours") or 0)
        if code in parents or hours < 24 * MIN_PROGRESS_DAYS or old_hours < 24 * MIN_PROGRESS_DAYS:
            continue
        daily = float(stats.get("energy_kwh") or 0) * 24 / hours
        old_daily = float(old.get("energy_kwh") or 0) * 24 / old_hours
        change = _pct(daily - old_daily, old_daily)
        if max(daily, old_daily) < 1 or change is None or abs(change) < MIN_CIRCUIT_CHANGE_PCT:
            continue
        meta = names.get(code, {})
        rows.append({"circuit_id": code, "friendly_name": meta.get("friendly_name", code), "area_id": meta.get("area_id", ""),
                     "kwh_day": round(daily, 1), "previous_kwh_day": round(old_daily, 1),
                     "delta_kwh_day": round(daily - old_daily, 1), "delta_pct": change})
    return sorted(rows, key=lambda row: abs(row["delta_kwh_day"]), reverse=True)[:limit]


def month_progress(months: dict, month: str, tariff: dict, catalogue: list[dict] | None = None) -> dict | None:
    """Mes sin recibo: los días completos medidos frente a días equivalentes del mes anterior.

    Cada día se compara con el promedio del mismo día de la semana del mes anterior, para no medir un fin de
    semana contra un día laborable. El efecto en soles usa la tarifa vigente, así que solo refleja el consumo:
    el efecto del precio, la potencia y los demás cargos se separan cuando llega el recibo.
    """
    previous = previous_ym(month)

    def full_days(ym: str) -> list[dict]:
        days = months.get(ym, {}).get("days", [])
        return sorted((day for day in days if int(day.get("intervals") or 0) >= DAY_INTERVALS), key=lambda day: day["date"])

    current_days, previous_days = full_days(month), full_days(previous)
    if len(current_days) < MIN_PROGRESS_DAYS or len(previous_days) < MIN_PROGRESS_DAYS:
        return None
    keys = ("energy_kwh", "hp_kwh", "night_kwh")

    def average(days: list[dict]) -> dict:
        return {key: mean(float(day.get(key) or 0) for day in days) for key in keys}

    typical = average(previous_days)
    by_dow = {dow: average([day for day in previous_days if int(day["dow"]) == dow])
              for dow in {int(day["dow"]) for day in previous_days}}
    measured = {key: sum(float(day.get(key) or 0) for day in current_days) for key in keys}
    baseline = {key: sum(by_dow.get(int(day["dow"]), typical)[key] for day in current_days) for key in keys}
    hp = measured["hp_kwh"] - baseline["hp_kwh"]
    hfp = measured["energy_kwh"] - baseline["energy_kwh"] - hp
    priced = bool(tariff.get("priced"))
    coverage = float(tariff.get("coverage_factor") or 1.0)
    hp_pen = round(hp * coverage * float(tariff.get("hp_rate_pen") or 0), 2) if priced else None
    hfp_pen = round(hfp * coverage * float(tariff.get("hfp_rate_pen") or 0), 2) if priced else None
    delta = measured["energy_kwh"] - baseline["energy_kwh"]
    night = measured["night_kwh"] - baseline["night_kwh"]
    return {
        "month": month, "previous_month": previous, "days": len(current_days),
        "first_day": current_days[0]["date"], "last_day": current_days[-1]["date"],
        "kwh": round(measured["energy_kwh"], 2), "baseline_kwh": round(baseline["energy_kwh"], 2),
        "delta_kwh": round(delta, 2), "delta_pct": _pct(delta, baseline["energy_kwh"]),
        "hp_delta_kwh": round(hp, 2), "hfp_delta_kwh": round(hfp, 2),
        "night_delta_kwh": round(night, 2), "night_delta_pct": _pct(night, baseline["night_kwh"]),
        "hp_delta_pen": hp_pen, "hfp_delta_pen": hfp_pen,
        "delta_pen": round(hp_pen + hfp_pen, 2) if priced else None,
        "tariff_source_ym": tariff.get("source_ym") if priced else None,
        "circuits": _circuit_changes(months, month, previous, catalogue or []),
    }
