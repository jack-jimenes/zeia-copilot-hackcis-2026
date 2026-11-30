"""Simulador en vivo de Peak Shaving, Apagado Nocturno, Reactiva y Escalado Multi-Sede."""

from __future__ import annotations

from typing import Any

from app.core.config import settings
from app.services.analytics import (
    SIMULATED_SITES_CATALOG,
    _month_telemetry,
    compute_chain_projection,
    compute_forecast_30d,
    compute_forensic_breakdown,
    get_dashboard_payload,
    load_active_invoices,
    reference_forecast,
)
from app.services.custom_sites import get_custom_site, load_custom_sites
from app.services.storage import SiteNotFound


def run_simulation(
    tc: float | None = None,
    month: str | None = None,
    peak_shaving_kw: float = 45.0,
    night_reduction_pct: float = 75.0,
    reactive_fix_pct: float = 100.0,
    num_sites: int = 1,
    site_id: str | None = None,
    *,
    owner_id: str | None = None,
    dashboard: dict[str, Any] | None = None,
) -> dict[str, Any]:
    tc_val = round(tc if tc and tc > 0 else settings.DEFAULT_EXCHANGE_RATE_PEN, 4)
    if owner_id is not None or dashboard is not None:
        data = dashboard if dashboard is not None else get_dashboard_payload(tc_val, month, site_id, owner_id=owner_id)
        if data["empty_state"]:
            raise SiteNotFound
        return _simulate_owned(data, peak_shaving_kw, night_reduction_pct, reactive_fix_pct, num_sites)
    site_id = site_id or "salaverry"
    invoices = load_active_invoices()
    base_inv = invoices[0]
    selected_inv = next((i for i in invoices if i["ym"] == month), invoices[-1])
    tele = _month_telemetry(selected_inv["ym"])
    forensic = compute_forensic_breakdown(selected_inv, base_inv, tele, tc_val)

    custom_site = get_custom_site(site_id)
    custom_sites = load_custom_sites()
    if custom_site:
        scale = float(custom_site["scale_vs_salaverry"])
        night_mult = scale
        peak_mult = scale
        base_react = float(forensic["desperdicio_reactiva_pen"]) or 1.0
        react_mult = max(float(custom_site["reactive_pen"]) / base_react, scale * 0.85)
        site_bill = float(custom_site["total_pen"]) if selected_inv["ym"] == invoices[-1]["ym"] else round(forensic["total_bill_pen"] * scale, 2)
        site_name = str(custom_site["name"])
    else:
        cfg = SIMULATED_SITES_CATALOG.get(site_id, SIMULATED_SITES_CATALOG["salaverry"])
        scale = float(cfg["scale"])
        night_mult = float(cfg["night_mult"])
        peak_mult = float(cfg["peak_mult"])
        react_mult = float(cfg["react_mult"])
        site_bill = round(forensic["total_bill_pen"] * scale, 2)
        site_name = str(cfg["name"])

    # Ahorro por recorte de pico nocturno (escalado por sede activa)
    peak_savings_pen = round(max(peak_shaving_kw, 0.0) * forensic["kw_hp_pen"] * peak_mult, 2)

    # Ahorro por eliminación de desperdicio con tienda cerrada
    night_savings_pen = round(
        forensic["evitable_night_kwh"] * (max(min(night_reduction_pct, 100.0), 0.0) / 100.0) * forensic["kwh_hfp_pen"] * night_mult,
        2,
    )

    # Ahorro por corrección de multa mensual por energía mal aprovechada
    reactive_savings_pen = round(
        forensic["desperdicio_reactiva_pen"] * (max(min(reactive_fix_pct, 100.0), 0.0) / 100.0) * react_mult,
        2,
    )

    monthly_savings_1_site = round(peak_savings_pen + night_savings_pen + reactive_savings_pen, 2)
    annual_savings_1_site = round(monthly_savings_1_site * 12.0, 2)

    sites = max(int(num_sites), 1)
    audited_count = 1 + len(custom_sites)
    chain_proj = compute_chain_projection(
        monthly_savings_1_site=monthly_savings_1_site,
        num_sites=sites,
        audited_sites_count=audited_count,
    )
    annual_savings_multi = chain_proj["annual_savings_pen"]
    monthly_savings_multi = round(annual_savings_multi / 12.0, 2)

    new_bill_pen = round(max(site_bill - monthly_savings_1_site, 0.0), 2)
    reduction_pct = round(
        (monthly_savings_1_site / site_bill) * 100.0 if site_bill else 0.0,
        1,
    )

    co2_factor = 0.22
    kwh_saved_month_1 = forensic["evitable_night_kwh"] * (night_reduction_pct / 100.0) * night_mult
    effective_site_factor = annual_savings_multi / max(annual_savings_1_site, 1.0)
    co2_tons_year_multi = round((kwh_saved_month_1 * 12.0 * effective_site_factor * co2_factor) / 1000.0, 1)

    capex_per_site = 14500.0
    payback_months = round(capex_per_site / monthly_savings_1_site, 1) if monthly_savings_1_site > 0 else None

    forecast = compute_forecast_30d(
        invoices=invoices,
        tc=tc_val,
        peak_shaving_kw=peak_shaving_kw,
        night_reduction_pct=night_reduction_pct,
        reactive_fix_pct=reactive_fix_pct,
        target_monthly_savings_pen=monthly_savings_1_site,
    )
    if site_id != "salaverry":
        forecast["projected_30d_pen"] = round(site_bill, 2)
        forecast["optimized_30d_pen"] = round(max(site_bill - monthly_savings_1_site, 0.0), 2)
        forecast["projected_savings_30d_pen"] = round(monthly_savings_1_site, 2)
        forecast["series"] = [
            {
                **pt,
                "baseline_kwh": round(pt["baseline_kwh"] * scale, 0),
                "optimized_kwh": round(pt["optimized_kwh"] * scale, 0),
                "baseline_cum_pen": round(pt["baseline_cum_pen"] * scale, 0),
                "optimized_cum_pen": round(
                    max(pt["baseline_cum_pen"] * scale - monthly_savings_1_site * (pt["day"] / 30.0), 0.0),
                    0,
                ),
            }
            for pt in forecast["series"]
        ]

    return {
        "site_id": site_id,
        "site_name": site_name,
        "ym": selected_inv["ym"],
        "label": selected_inv["label"],
        "exchange_rate": tc_val,
        "assumptions": {
            "badge": "PROYECCION_POR_VALIDAR",
            "capex_per_site_pen": capex_per_site,
            "co2_factor_kg_kwh": co2_factor,
            "note": "Proyección segmentada por tamaño de local (Grande, Estándar y Compacto) sujeta a validación en piloto.",
        },
        "inputs": {
            "peak_shaving_kw": peak_shaving_kw,
            "night_reduction_pct": night_reduction_pct,
            "reactive_fix_pct": reactive_fix_pct,
            "num_sites": sites,
            "site_id": site_id,
        },
        "breakdown_1_site": {
            "peak_savings_pen": peak_savings_pen,
            "night_savings_pen": night_savings_pen,
            "reactive_savings_pen": reactive_savings_pen,
            "monthly_savings_pen": monthly_savings_1_site,
            "annual_savings_pen": annual_savings_1_site,
            "current_bill_pen": site_bill,
            "simulated_bill_pen": new_bill_pen,
            "reduction_pct": reduction_pct,
            "payback_months": payback_months,
        },
        "multi_site": {
            "num_sites": sites,
            "audited_sites_count": chain_proj["audited_sites_count"],
            "modeled_sites_count": chain_proj["modeled_sites_count"],
            "monthly_savings_pen": monthly_savings_multi,
            "annual_savings_pen": annual_savings_multi,
            "annual_range_low_pen": chain_proj["annual_range_low_pen"],
            "annual_range_high_pen": chain_proj["annual_range_high_pen"],
            "archetype_mix": chain_proj["archetype_mix"],
            "co2_tons_year": co2_tons_year_multi,
        },
        "forecast_30d": forecast,
    }


def _simulate_owned(data: dict, peak_kw: float, night_pct: float, reactive_pct: float, num_sites: int) -> dict:
    current = data["current_kpis"]
    bill = current["total_bill_pen"]
    kwh_saved = current["evitable_night_kwh"] * night_pct / 100
    peak = round(min(peak_kw, current["recoverable_peak_kw"]) * current["kw_hp_pen"], 2)
    night = round(current["desperdicio_nocturno_pen"] * night_pct / 100, 2)
    reactive = round(current["desperdicio_reactiva_pen"] * reactive_pct / 100, 2)
    monthly = round(peak + night + reactive, 2)
    annual = round(monthly * 12, 2)
    chain = compute_chain_projection(monthly, num_sites, len(data["available_sites"]))
    capex = 14500.0
    co2_factor = 0.22
    multiplier = chain["annual_savings_pen"] / annual if annual else 0
    return {
        "site_id": data["site_id"], "site_name": data["site"]["branch"], "ym": current["ym"], "label": current["label"],
        "exchange_rate": data["exchange_rate"],
        "assumptions": {"badge": "PROYECCION_POR_VALIDAR", "capex_per_site_pen": capex,
                        "co2_factor_kg_kwh": co2_factor, "note": "Estimación a partir del recibo y el perfil de referencia."},
        "inputs": {"peak_shaving_kw": peak_kw, "night_reduction_pct": night_pct, "reactive_fix_pct": reactive_pct,
                   "num_sites": num_sites, "site_id": data["site_id"]},
        "breakdown_1_site": {
            "peak_savings_pen": peak, "night_savings_pen": night, "reactive_savings_pen": reactive,
            "monthly_savings_pen": monthly, "annual_savings_pen": annual, "current_bill_pen": bill,
            "simulated_bill_pen": round(max(bill - monthly, 0), 2), "reduction_pct": round(100 * monthly / bill, 1) if bill else 0,
            "payback_months": round(capex / monthly, 1) if monthly else None,
        },
        "multi_site": {**chain, "monthly_savings_pen": round(chain["annual_savings_pen"] / 12, 2),
                       "co2_tons_year": round(kwh_saved * multiplier * 12 * co2_factor / 1000, 1)},
        "forecast_30d": reference_forecast(current, monthly, kwh_saved),
    }
