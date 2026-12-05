"""Simulador en vivo de Peak Shaving, Apagado Nocturno, Reactiva y Escalado Multi-Sede."""

from __future__ import annotations

from typing import Any

from app.services.analytics import compute_chain_projection, get_dashboard_payload, reference_forecast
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
    data = dashboard if dashboard is not None else get_dashboard_payload(tc, month, site_id, owner_id=owner_id)
    if data["empty_state"]:
        raise SiteNotFound
    return _simulate_owned(data, peak_shaving_kw, night_reduction_pct, reactive_fix_pct, num_sites)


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
