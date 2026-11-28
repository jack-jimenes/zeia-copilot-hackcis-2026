"""Simulador en vivo de Peak Shaving, Apagado Nocturno, Reactiva y Escalado Multi-Sede."""

from __future__ import annotations

from typing import Any

from app.core.config import settings
from app.services.analytics import (
    _month_telemetry,
    compute_forecast_30d,
    compute_forensic_breakdown,
    load_active_invoices,
)


def run_simulation(
    tc: float | None = None,
    month: str | None = None,
    peak_shaving_kw: float = 45.0,
    night_reduction_pct: float = 75.0,
    reactive_fix_pct: float = 100.0,
    num_sites: int = 1,
) -> dict[str, Any]:
    tc_val = round(tc if tc and tc > 0 else settings.DEFAULT_EXCHANGE_RATE_PEN, 4)
    invoices = load_active_invoices()
    base_inv = invoices[0]
    selected_inv = next((i for i in invoices if i["ym"] == month), invoices[-1])
    tele = _month_telemetry(selected_inv["ym"])
    forensic = compute_forensic_breakdown(selected_inv, base_inv, tele, tc_val)

    # Ahorro por recorte de pico en Hora Punta (kW * costo marginal kW HP con IGV)
    peak_savings_pen = round(max(peak_shaving_kw, 0.0) * forensic["kw_hp_pen"], 2)

    # Ahorro por eliminación de desperdicio nocturno (kWh evitables * % slider * costo kWh HFP)
    night_savings_pen = round(
        forensic["evitable_night_kwh"] * (max(min(night_reduction_pct, 100.0), 0.0) / 100.0) * forensic["kwh_hfp_pen"],
        2,
    )

    # Ahorro por corrección de energía reactiva inductiva
    reactive_savings_pen = round(
        forensic["desperdicio_reactiva_pen"] * (max(min(reactive_fix_pct, 100.0), 0.0) / 100.0),
        2,
    )

    monthly_savings_1_site = round(peak_savings_pen + night_savings_pen + reactive_savings_pen, 2)
    annual_savings_1_site = round(monthly_savings_1_site * 12.0, 2)

    sites = max(int(num_sites), 1)
    monthly_savings_multi = round(monthly_savings_1_site * sites, 2)
    annual_savings_multi = round(annual_savings_1_site * sites, 2)

    new_bill_pen = round(max(forensic["total_bill_pen"] - monthly_savings_1_site, 0.0), 2)
    reduction_pct = round(
        (monthly_savings_1_site / forensic["total_bill_pen"]) * 100.0 if forensic["total_bill_pen"] else 0.0,
        1,
    )

    # CO2 evitado (factor oficial referencial SEIN Perú MINAM ~ 0.22 kg CO2 / kWh por matriz hidro+gas)
    co2_factor = 0.22
    kwh_saved_month_1 = forensic["evitable_night_kwh"] * (night_reduction_pct / 100.0)
    co2_tons_year_multi = round((kwh_saved_month_1 * 12.0 * sites * co2_factor) / 1000.0, 1)

    # Capex referencial (automatización de contactores + ajuste banco condensadores + controlador ~ S/ 14,500/sede — Por validar en piloto)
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

    return {
        "ym": selected_inv["ym"],
        "label": selected_inv["label"],
        "exchange_rate": tc_val,
        "assumptions": {
            "badge": "PROYECCION_POR_VALIDAR",
            "capex_per_site_pen": capex_per_site,
            "co2_factor_kg_kwh": co2_factor,
            "note": "Supuestos de ingeniería y escalamiento referenciales sujetos a validación en piloto.",
        },
        "inputs": {
            "peak_shaving_kw": peak_shaving_kw,
            "night_reduction_pct": night_reduction_pct,
            "reactive_fix_pct": reactive_fix_pct,
            "num_sites": sites,
        },
        "breakdown_1_site": {
            "peak_savings_pen": peak_savings_pen,
            "night_savings_pen": night_savings_pen,
            "reactive_savings_pen": reactive_savings_pen,
            "monthly_savings_pen": monthly_savings_1_site,
            "annual_savings_pen": annual_savings_1_site,
            "current_bill_pen": forensic["total_bill_pen"],
            "simulated_bill_pen": new_bill_pen,
            "reduction_pct": reduction_pct,
            "payback_months": payback_months,
        },
        "multi_site": {
            "num_sites": sites,
            "monthly_savings_pen": monthly_savings_multi,
            "annual_savings_pen": annual_savings_multi,
            "co2_tons_year": co2_tons_year_multi,
        },
        "forecast_30d": forecast,
    }
