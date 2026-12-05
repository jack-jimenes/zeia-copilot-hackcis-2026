"""Anomalías sobre la telemetría de 15 minutos y lectura de recibos sin supuestos."""

from __future__ import annotations

import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.services import anomalies, bill  # noqa: E402
from app.services.history_ingest import process_history_csv  # noqa: E402
from app.services.pdf_ingest import _extract_generic, _number  # noqa: E402
from pipelines.parse_kallpa_pdf import validate_amounts  # noqa: E402

NAMES = {"tda1": {"friendly_name": "Iluminación piso 1", "raw_code": "TD-A1"},
         "tda2": {"friendly_name": "Tomacorrientes piso 2", "raw_code": "TD-A2"}}
RATES = {"2026-09": {"hp": 0.5, "hfp": 0.3, "kw_hp": 40.0, "source_ym": "2026-09"}}
LIGHTS_ON = datetime(2026, 9, 22, 1)        # martes, 01:00–03:00: iluminación encendida de madrugada
PEAK_START = datetime(2026, 9, 24, 19, 30)  # jueves, 19:30–21:30: tomacorrientes en hora punta
COINCIDENT = datetime(2026, 9, 24, 20, 15)  # demanda coincidente impresa en el recibo (fin del intervalo 20:00)


@pytest.fixture(scope="module")
def data():
    extra = {("TD-A1", LIGHTS_ON + timedelta(minutes=15 * i)): 20 for i in range(8)}
    extra.update({("TD-A2", PEAK_START + timedelta(minutes=15 * i)): 30 for i in range(8)})
    rows = ["Fecha,Hora,Punto de Medicion,kW"]
    stamp = datetime(2026, 7, 20)
    while stamp < datetime(2026, 9, 25):
        for code, day_kw in (("TD-A1", 10), ("TD-A2", 6)):
            kw = (day_kw if 8 <= stamp.hour < 18 else 2) + 0.1 * ((stamp.day + stamp.hour) % 3)
            rows.append(f"{stamp:%Y-%m-%d,%H:%M},{code},{extra.get((code, stamp), kw)}")
        stamp += timedelta(minutes=15)
    _, parquet, _, _ = process_history_csv("\n".join(rows).encode(), [], [])
    return anomalies._load(parquet)


def by_circuit(report: dict) -> dict:
    return {row["circuit_code"]: row for row in report["events"] if row["kind"] == "exceso"}


def test_event_crossing_month_end_allocates_energy_and_tariff_by_interval(data):
    start = datetime(2026, 5, 31, 23, 45)
    flags = [("tda1", start + i * timedelta(minutes=15), 42, 2, 6) for i in range(3)]
    rates = {ym: {"hp": rate, "hfp": rate, "source_ym": ym} for ym, rate in (("2026-05", 0.4), ("2026-06", 0.6))}
    for month, kwh, pen in (("2026-05", 10, 4), ("2026-06", 20, 12)):
        report = anomalies.report({**data, "flags": flags}, month=month, cutoff=None, names=NAMES, rates=rates, coincident={})
        event, = report["events"]
        assert event["excess_kwh"] == kwh and event["impact_pen"] == pen


def test_events_say_when_where_and_impact(data):
    report = anomalies.report(data, month="2026-09", cutoff=None, names=NAMES, rates=RATES,
                              coincident={"2026-09": COINCIDENT})
    events = by_circuit(report)
    assert set(events) == {"TD-A1", "TD-A2"}
    assert report["annual_highlights"]["2026"]["circuit_code"] == "TD-A2"

    night = events["TD-A1"]
    assert (night["start"], night["end"]) == ("2026-09-22T01:00:00", "2026-09-22T03:00:00")
    assert night["band"] == "nocturno" and night["floor_number"] == 1
    assert night["expected_kw"] == pytest.approx(2.1, abs=0.15)
    # ~18 kW de exceso durante 2 horas, al precio fuera de punta del recibo.
    assert night["excess_kwh"] == pytest.approx(36, abs=1)
    assert night["impact_pen"] == pytest.approx(night["excess_kwh"] * 0.3, abs=0.05)
    assert night["demand_pen"] == 0 and not night["ongoing"]
    assert "martes 22 de septiembre entre 01:00 y 03:00" in night["summary"]

    peak = events["TD-A2"]
    assert peak["band"] == "hora_punta"
    # Cubre el intervalo de la demanda coincidente: suma el cargo de potencia de ese exceso.
    assert peak["coincident_hit_kw"] == pytest.approx(27.9, abs=0.2)
    assert peak["demand_pen"] == pytest.approx(peak["coincident_hit_kw"] * 40, abs=0.5)
    assert peak["impact_pen"] == pytest.approx(peak["excess_kwh"] * 0.5 + peak["demand_pen"], abs=0.05)

    month = report["months"][-1]
    assert month["events"] == 2 and month["priced"]
    assert month["impact_pen"] == pytest.approx(night["impact_pen"] + peak["impact_pen"], abs=0.02)


def test_live_cutoff_only_sees_the_past_and_flags_ongoing(data):
    cutoff = PEAK_START + timedelta(hours=1)
    report = anomalies.report(data, month="2026-09", cutoff=cutoff, names=NAMES, rates=RATES, coincident={}, live=True)
    events = by_circuit(report)
    ongoing = events["TD-A2"]
    assert ongoing["ongoing"] and ongoing["end"] == cutoff.isoformat()
    assert ongoing["excess_kwh"] == pytest.approx(27.9, abs=0.5)
    assert report["as_of"] == cutoff.isoformat()
    alerts = anomalies.latest_alerts(report)
    assert [alert["kind"] for alert in alerts] == ["anomaly"]
    assert alerts[0]["event_id"] == ongoing["event_id"] and "Tomacorrientes piso 2" in alerts[0]["title"]

    # Antes del evento no hay nada que reportar en ese circuito.
    earlier = anomalies.report(data, month="2026-09", cutoff=PEAK_START, names=NAMES, rates=RATES, coincident={},
                               live=True)
    assert "TD-A2" not in by_circuit(earlier) and anomalies.latest_alerts(earlier) == []


def test_without_receipt_impact_stays_unpriced(data):
    report = anomalies.report(data, month="2026-09", cutoff=None, names=NAMES, rates={}, coincident={})
    assert all(row["impact_pen"] is None and row["excess_kwh"] > 0 for row in report["events"])
    assert report["months"][-1]["priced"] is False


def test_night_waste_is_measured_against_the_best_nights(data):
    waste = anomalies.night_waste(data, "2026-09", None, NAMES, RATES["2026-09"])
    lights = next(row for row in waste["circuits"] if row["circuit_code"] == "TD-A1")
    assert lights["best_night_kw"] == pytest.approx(2.09, abs=0.05)
    assert lights["avoidable_kwh"] > 30 and lights["avoidable_pen"] == pytest.approx(lights["avoidable_kwh"] * 0.3, abs=0.05)
    assert anomalies.night_waste(data, "2026-09", None, NAMES, None)["avoidable_pen"] is None


def test_coincident_stamp_must_fall_in_the_billed_month():
    stamps = anomalies.coincident_stamps([
        {"ym": "2026-09", "demanda_coincidente_ts": "15/09/2026 19:00"},
        {"ym": "2026-08", "demanda_coincidente_ts": "02/09/2026 19:00"},
        {"ym": "2026-07", "demanda_coincidente_ts": "15/07/2026 19:00", "estimated": True},
    ])
    assert stamps == {"2026-09": datetime(2026, 9, 15, 19)}


def test_generic_receipt_needs_its_period_and_reads_decimals():
    with pytest.raises(ValueError, match="mes facturado"):
        _extract_generic("Total a pagar: S/ 1,250.00\nConsumo 2,000 kWh")
    payload = _extract_generic("Periodo: Septiembre 2026\nConsumo del mes: 13.290 kWh\nTotal a pagar: S/ 1.250,50")
    assert payload["ym"] == "2026-09" and payload["total_pen"] == 1250.5
    # Un único punto se lee como decimal; nunca se multiplica el consumo por mil.
    assert payload["medidor_kwh"] == 13.29
    assert _number("0,125") == 0.125 and _number("1,250") == 1250 and _number("12.500.000") == 12_500_000


def test_kallpa_amounts_must_reconcile():
    invoice = {"ym": "2026-09", "label": "Septiembre 2026", "subtotal_usd": 100.0, "subtotal_energia_usd": 70.0,
               "subtotal_potencia_usd": 30.0, "igv_usd": 18.0, "total_usd": 118.0, "total_pen": 50.0,
               "total_peajes_pen": 40.0, "fose_total_pen": 5.0, "ler_total_pen": 3.0, "fise_total_pen": 2.0,
               "energia_brg_mwh": 10.0, "hp_mwh": 2.0, "hfp_mwh": 8.0, "demanda_max_hp_ts": "15/09/2026 19:00",
               "demanda_max_hfp_ts": "10/09/2026 12:00", "demanda_coincidente_ts": "15/09/2026 19:00"}
    assert all(check["ok"] for check in validate_amounts(invoice))
    broken = {**invoice, "total_usd": 130.0, "demanda_coincidente_ts": "15/10/2026 19:00"}
    failed = {check["check"] for check in validate_amounts(broken) if check["ok"] is False}
    assert failed == {"total_usd", "periodo"}


def test_generic_bill_breakdown_only_splits_what_is_printed():
    breakdown = bill.bill_breakdown({"ym": "2026-09", "total_pen": 1000.0, "total_usd": 0.0,
                                     "reactiva_pen_con_igv": 80.0, "format": "generico"}, 3.75)
    lines = {line["key"]: line["pen"] for line in breakdown["lines"]}
    assert lines == {"reactiva": 80.0, "resto": 920.0}
    assert bill.bill_breakdown({"ym": "2026-10", "total_pen": 900.0, "estimated": True}, 3.75) is None
