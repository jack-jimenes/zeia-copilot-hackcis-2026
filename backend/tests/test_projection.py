"""Proyección del mes en curso y del siguiente desde la telemetría; el recibo aporta tarifa y concilia."""

from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services import projection  # noqa: E402


def months_from(start: date, end: date, kwh=lambda day: 240.0, kvarh=lambda day: 0.0, last_intervals=96) -> dict:
    months: dict = {}
    day = start
    while day <= end:
        intervals = last_intervals if day == end else 96
        energy = kwh(day) * intervals / 96
        month = months.setdefault(day.strftime("%Y-%m"), {"days": [], "site": {"energy_kwh": 0.0, "covered_hours": 0.0,
                                                                              "reactive_kvarh": 0.0}})
        month["days"].append({"date": day.isoformat(), "dow": day.isoweekday(), "energy_kwh": energy,
                              "hp_kwh": energy * 5 / 24, "night_kwh": energy * 8 / 24, "reactive_kvarh": kvarh(day),
                              "peak_kw": energy / 24, "peak_hp_kw": energy / 24, "intervals": intervals})
        month["site"]["energy_kwh"] += energy
        month["site"]["reactive_kvarh"] += kvarh(day)
        month["site"]["covered_hours"] += intervals / 4
        day += timedelta(days=1)
    return months


AUGUST = {"ym": "2026-08", "label": "Agosto 2026", "total_pen": 7440.0, "total_usd": 0.0, "medidor_kwh": 14880.0}


def test_pre_month_forecast_stays_fixed_as_actuals_arrive():
    history = months_from(date(2026, 8, 1), date(2026, 9, 30), kwh=lambda day: 180 if day.month == 8 else 220)
    for day in history["2026-08"]["days"]:
        day.update(sampled_kwh=200, sampled_intervals=96)
    aug = projection.build_outlook(history, [AUGUST], "2026-08", 3.75, latest=False)["next_meter_forecast"]
    assert aug["expected_kwh"] == 6000 and aug["observed_kwh"] is None
    sept = projection.meter_forecast(history, "2026-09")
    assert sept["expected_kwh"] == aug["expected_kwh"]
    assert sept["observed_kwh"] == 6600 and sept["diff_kwh"] == 600
    history["2026-09"]["days"] = history["2026-09"]["days"][:10]
    partial = projection.meter_forecast(history, "2026-09")
    assert partial["expected_kwh"] == 6000 and partial["observed_kwh"] == 2200 and partial["diff_kwh"] is None


def test_in_progress_month_projects_close_and_next_month_from_telemetry():
    months = months_from(date(2026, 8, 1), date(2026, 9, 10))
    outlook = projection.build_outlook(months, [AUGUST], "2026-09", 3.75, latest=True)
    assert outlook["status"] == "EN_CURSO"
    # El recibo de agosto solo aporta la tarifa (S/ 0.50/kWh) y la cobertura (medido 7 440 kWh → facturado 14 880).
    assert outlook["tariff"]["source_ym"] == "2026-08" and outlook["tariff"]["coverage_factor"] == pytest.approx(2)
    current = outlook["current"]
    assert current["as_of"] == "2026-09-10" and current["days_measured"] == 10 and not current["complete"]
    assert current["actual"]["kwh"] == pytest.approx(4800) and current["actual"]["cost_pen"] == pytest.approx(2400)
    assert current["kwh"] == pytest.approx(14400) and current["cost_pen"] == pytest.approx(7200)
    assert current["low_pen"] == current["high_pen"] == pytest.approx(7200)
    assert [row["kind"] for row in current["daily"]].count("actual") == 10
    following = outlook["next"]
    assert following["ym"] == "2026-10" and following["days_measured"] == 0
    assert following["cost_pen"] == pytest.approx(31 * 240 * 2 * 0.5)
    assert outlook["reconciliation"] is None


def test_partial_last_day_and_weekday_pattern():
    weekend = lambda day: 480.0 if day.isoweekday() >= 6 else 240.0  # noqa: E731
    months = months_from(date(2026, 8, 1), date(2026, 9, 10), kwh=weekend, last_intervals=48)
    current = projection.project(months, [AUGUST], "2026-09", 3.75)
    expected = sum(weekend(date(2026, 9, day)) for day in range(1, 31))
    coverage = 14880 / sum(weekend(date(2026, 8, day)) for day in range(1, 32))
    assert current["kwh"] == pytest.approx(expected * coverage)
    assert current["daily"][9]["kind"] == "partial"


def test_reactive_charge_uses_peruvian_30pct_rule():
    months = months_from(date(2026, 8, 1), date(2026, 9, 10), kvarh=lambda day: 120.0)
    invoice = {**AUGUST, "total_pen": 7440.0 + 300.0, "reactiva_pen_con_igv": 300.0, "reactiva_kvarh": 31 * 48 * 2}
    current = projection.project(months, [invoice], "2026-09", 3.75)
    # (120 − 0.30 × 240) × 30 días × cobertura 2; tarifa 300 / 2 976 kVArh.
    assert current["reactive_excess_kvarh"] == pytest.approx(48 * 30 * 2)
    assert current["reactive_pen"] == pytest.approx(48 * 30 * 2 * 300 / (31 * 48 * 2), abs=0.01)


def test_closed_month_reconciles_against_receipt_with_previous_tariff():
    months = months_from(date(2026, 8, 1), date(2026, 9, 30))
    september = {"ym": "2026-09", "label": "Setiembre 2026", "total_pen": 7500.0, "total_usd": 0.0, "medidor_kwh": 14400.0}
    outlook = projection.build_outlook(months, [AUGUST, september], "2026-09", 3.75, latest=True)
    assert outlook["status"] == "CONCILIADO" and outlook["tariff"]["source_ym"] == "2026-08"
    rec = outlook["reconciliation"]
    assert rec["estimated_pen"] == pytest.approx(7200) and rec["invoice_pen"] == 7500
    assert rec["diff_pct"] == pytest.approx(-4.0) and rec["midmonth_projected_pen"] == pytest.approx(7200)
    # Con la tarifa del propio recibo el consumo cuadra: toda la diferencia es efecto precio.
    assert rec["consumption_diff_pct"] == pytest.approx(0) and rec["price_effect_pen"] == pytest.approx(300)
    assert outlook["next"]["ym"] == "2026-10"


def test_forecast_starts_after_last_reading_and_crosses_months():
    months = months_from(date(2026, 8, 1), date(2026, 9, 10))
    outlook = projection.build_outlook(months, [AUGUST], "2026-09", 3.75, latest=True)
    forecast = projection.forecast_from_outlook(outlook, 300.0)
    assert forecast["start_date"] == "2026-09-11" and len(forecast["series"]) == 30
    assert forecast["series"][-1]["date"] == "2026-10-10"
    assert forecast["projected_30d_pen"] == pytest.approx(30 * 240)
    assert forecast["optimized_30d_pen"] == pytest.approx(30 * 240 - 300)


def test_estimated_invoice_carries_measured_volumes():
    months = months_from(date(2026, 8, 1), date(2026, 9, 10))
    outlook = projection.build_outlook(months, [AUGUST], "2026-09", 3.75, latest=True)
    invoice = projection.estimated_invoice(outlook, [AUGUST])
    assert invoice["estimated"] and invoice["total_pen"] == pytest.approx(7200)
    assert invoice["night_kwh"] == pytest.approx(14400 / 3)
    assert projection.build_outlook({}, [AUGUST], "2026-09", 3.75, latest=True) is None


def test_month_without_receipt_compares_same_weekdays_with_current_tariff():
    weekend = lambda day: 480.0 if day.isoweekday() >= 6 else (264.0 if day.month == 9 else 240.0)  # noqa: E731
    months = months_from(date(2026, 8, 1), date(2026, 9, 15), kwh=weekend, last_intervals=48)
    outlook = projection.build_outlook(months, [AUGUST], "2026-09", 3.75, latest=True)
    progress = projection.month_progress(months, "2026-09", outlook["tariff"])
    # El 15 tiene medio día de lecturas: solo cuentan del 1 al 14 (10 días laborables y 4 de fin de semana).
    assert progress["days"] == 14 and progress["first_day"] == "2026-09-01" and progress["last_day"] == "2026-09-14"
    assert progress["previous_month"] == "2026-08"
    assert progress["baseline_kwh"] == pytest.approx(10 * 240 + 4 * 480)
    assert progress["kwh"] == pytest.approx(10 * 264 + 4 * 480)
    assert progress["delta_kwh"] == pytest.approx(240) and progress["delta_pct"] == pytest.approx(5.6)
    assert progress["hp_delta_kwh"] == pytest.approx(50) and progress["hfp_delta_kwh"] == pytest.approx(190)
    assert progress["night_delta_pct"] == pytest.approx(5.6)
    # Recibo de agosto sin detalle: S/ 0.50 por kWh y cobertura facturado / medido.
    coverage = 14880 / (21 * 240 + 10 * 480)
    assert progress["delta_pen"] == pytest.approx(240 * coverage * 0.5, abs=0.05)
    assert progress["tariff_source_ym"] == "2026-08"
    assert progress["hp_delta_pen"] + progress["hfp_delta_pen"] == pytest.approx(progress["delta_pen"], abs=0.01)


def test_month_progress_needs_a_week_and_lists_equipment_that_changed():
    months = months_from(date(2026, 8, 1), date(2026, 9, 5))
    assert projection.month_progress(months, "2026-09", {"priced": False}) is None
    months = months_from(date(2026, 8, 1), date(2026, 9, 14))
    months["2026-08"]["circuits"] = {
        "chiller2": {"energy_kwh": 100 * 31, "covered_hours": 744},
        "chiller1": {"energy_kwh": 200 * 31, "covered_hours": 744},
        "tgtr2": {"energy_kwh": 900 * 31, "covered_hours": 744},
        "tda1": {"energy_kwh": 50 * 31, "covered_hours": 744},
    }
    months["2026-09"]["circuits"] = {
        "chiller2": {"energy_kwh": 150 * 14, "covered_hours": 336},
        "chiller1": {"energy_kwh": 120 * 14, "covered_hours": 336},
        "tgtr2": {"energy_kwh": 1500 * 14, "covered_hours": 336},
        "tda1": {"energy_kwh": 52 * 14, "covered_hours": 336},
    }
    catalogue = [{"normalized_code": "chiller2", "friendly_name": "Chiller 2", "area_id": "climatizacion", "parent_code": "tgtr2"},
                 {"normalized_code": "chiller1", "friendly_name": "Chiller 1", "area_id": "climatizacion", "parent_code": "tgtr2"},
                 {"normalized_code": "tgtr2", "friendly_name": "Tablero General"},
                 {"normalized_code": "tda1", "friendly_name": "Alumbrado Piso 1"}]
    progress = projection.month_progress(months, "2026-09", {"priced": False}, catalogue)
    # Sin tarifa no hay soles; el tablero que agrupa a los chillers y los cambios menores al 10 % no se listan.
    assert progress["delta_pen"] is None and progress["hp_delta_pen"] is None and progress["tariff_source_ym"] is None
    assert [row["circuit_id"] for row in progress["circuits"]] == ["chiller1", "chiller2"]
    assert progress["circuits"][0]["delta_kwh_day"] == pytest.approx(-80) and progress["circuits"][1]["delta_pct"] == pytest.approx(50)
    assert projection.previous_ym("2026-01") == "2025-12" and projection.previous_ym("2026-09") == "2026-08"
