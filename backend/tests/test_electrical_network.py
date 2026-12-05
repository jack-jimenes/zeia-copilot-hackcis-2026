import io
import json
import os
import sys
from pathlib import Path

import ezdxf
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.agents import network_answers  # noqa: E402
from app.services.electrical_network import energy_balance, map_measurements, path_to  # noqa: E402
from app.services.unifilar import import_unifilar  # noqa: E402


def _text(model, text, x, y, height=1.5, layer="0"):
    model.add_text(text, dxfattribs={"insert": (x, y), "height": height, "layer": layer})


def _plan():
    """Unifilar mínimo con media tensión, dos tableros generales, transferencia y medidores dibujados."""
    doc = ezdxf.new()
    model = doc.modelspace()
    _text(model, "DIAGRAMA UNIFILAR EN MEDIA TENSION 22.9 kV", 900, 900)
    _text(model, "CELDA DE TRANSFORMACION TR-1, 630kVA, 22.9/0.40-0.23kV.", 900, 880)
    _text(model, "CELDA DE TRANSFORMACION TR-2, 1250kVA, 22.9/0.46kV.", 900, 870)
    _text(model, "GRUPO ELECTROGENO", 600, 800)
    _text(model, "300kW-PRIME", 600, 797)
    _text(model, "E.M.", 615, 780)
    _text(model, "TABLERO ELECTRICO TG-E", 650, 770)

    # TG-TR1 con su medidor en la acometida y un cuadro de alimentadores.
    _text(model, "C.I.(kW) = 672.08", 0, 111)
    _text(model, "TG-TR1", 0, 100, 2.16)
    _text(model, "I.G.", 40, 99)
    _text(model, "3X1600A", 40, 97)
    _text(model, "E.M.", 60, 85)
    _text(model, "(PM 820)", 70, 85)
    _text(model, "1250/5A", 40, 82)
    for text, y in (("ALIMENTADOR N°", 30), ("TABLERO", 26), ("POT. TOTAL (Kw)", 22)):
        _text(model, text, 0, y, layer="CUADRO_ALIM")
    for x, number, board, kw in ((20, "1", "TD-A1", "86"), (32, "2", "TD-A2", "40")):
        for text, y in ((number, 30), (board, 26), (kw, 21.6)):
            _text(model, text, x, y, layer="CUADRO_ALIM")

    _text(model, "TTA-TR1", 300, 200, 2.16)
    _text(model, "TRANSFERENCIA AUTOMATICO(*)", 300, 195)

    _text(model, "TGE-TR1", 500, 100, 2.16)
    _text(model, "E.M.", 560, 85)
    _text(model, "630/ 5A", 545, 82)
    for text, y in (("POT. TOTAL (Kw)", 22),):
        _text(model, text, 500, y, layer="CUADRO_ALIM")
    for x, number, board, kw in ((520, "1E", "TDE-A1", "17"), (532, "2E", "TD-FE", "10")):
        for text, y in ((number, 30), (board, 26), (kw, 21.6)):
            _text(model, text, x, y, layer="CUADRO_ALIM")
    stream = io.StringIO()
    doc.write(stream)
    return import_unifilar(stream.getvalue().encode(), ".dxf")[0]["red_electrica"]


@pytest.fixture(scope="module")
def network():
    return _plan()


def test_network_reads_sources_transfer_and_drawn_meters(network):
    sources = {source["id"]: source for source in network["fuentes"]}
    assert sources["tr1"]["kva"] == 630 and sources["tr2"]["kva"] == 1250
    assert sources["ge"]["kw"] == 300
    boards = {board["id"]: board for board in network["tableros"]}
    assert boards["tgtr1"]["alimentado_por"] == "tr1"
    assert boards["ttatr1"]["alimentado_por"] == "tgtr1"
    assert boards["tgetr1"]["alimentado_por"] == "ttatr1"
    assert boards["tda2"]["alimentado_por"] == "tgtr1"
    assert path_to(network, "tdfe") == ["red", "tr1", "tgtr1", "ttatr1", "tgetr1", "tdfe"]
    meters = {meter["elemento"]: meter for meter in network["medidores_plano"]}
    assert meters["tgtr1"]["equipo"] == "PM 820"
    assert meters["tgtr1"]["transformador_corriente"] == "1250/5 A"
    assert meters["tgtr1"]["interruptor_general"] == "3x1600 A"
    assert meters["tgetr1"]["transformador_corriente"] == "630/5 A"
    assert "ge" in meters


def test_measurements_map_to_plan_and_balance_flags_nested_general_board(network):
    points = [{"code": "tgtr1", "name": "Llave general TG-TR1"}, {"code": "tgetr1", "name": "Llave General TGE-TR1"},
              {"code": "tda1", "name": "Tablero TD-A1 (Alumbrado Primer Piso)"}, {"code": "tda2", "name": "TD-A2"},
              {"code": "ttatr1normal", "name": "Red normal"}, {"code": "tdfe", "name": "Tablero TD-FE"},
              {"code": "xyz", "name": "Punto desconocido"}]
    mapping = {item["punto"]: item for item in map_measurements(network, points)}
    assert mapping["tgtr1"]["rol"] == "principal"
    assert mapping["tgetr1"]["rol"] == "general de emergencia"
    assert mapping["ttatr1normal"]["tipo"] == "entrada_normal"
    assert mapping["tdfe"]["ruta"][-1] == "TD-FE"
    assert mapping["xyz"]["rol"] == "sin ubicar"

    result = energy_balance(network, list(mapping.values()),
                            {"tgtr1": 100.0, "tgetr1": 30.0, "tda1": 20.0, "tda2": 25.0, "ttatr1normal": 29.0, "tdfe": 6.0})
    balances = {item["tablero"]: item for item in result["balances"]}
    assert balances["tgtr1"]["salidas_medidas_kwh"] == 74.0 and balances["tgtr1"]["estado"] == "parcial"
    assert result["puntos_raiz"] == ["tgtr1"]
    assert result["total_sede_kwh"] == 100.0
    assert {item["tablero"] for item in result["contenidos_en_otro_medidor"]} == {"tgetr1", "ttatr1"}


def test_copilot_answers_unifilar_questions_from_the_plan(network):
    data = {"red_electrica": network, "invoices": [],
            "catalog": [{"normalized_code": "tgtr1", "friendly_name": "Llave general TG-TR1"},
                        {"normalized_code": "tgetr1", "friendly_name": "Tablero General Estabilizado"}],
            "history": {"2026-05": {"circuits": {"tgtr1": {"energy_kwh": 100.0}, "tgetr1": {"energy_kwh": 30.0}}}}}
    assert network_answers.asks_network("¿Cuáles son los puntos principales de medición?")
    meters = network_answers.answer("¿Cuáles son los puntos principales de medición?", data, [], "2026-05")
    assert "PM 820" in meters["text"] and "no se debe sumar aparte" in meters["text"]
    path = network_answers.answer("¿De dónde se alimenta el TGE-TR1?", data, [], "2026-05")
    assert "TR-1 (630 kVA) → TG-TR1 → TTA-TR1 → TGE-TR1" in path["text"]
    balance = network_answers.answer("¿Cuadra el balance de mayo?", data, ["2026-05"], "2026-05")
    assert "TGE-TR1 ya está incluido en TG-TR1" in balance["text"]


REAL_PLAN = Path(os.environ.get("ZEIA_UNIFILAR_DXF", Path.home() / "Downloads" / "Diagrama unifilar.dxf"))


@pytest.mark.skipif(not REAL_PLAN.is_file(), reason="El unifilar privado de Salaverry no está en este equipo.")
def test_salaverry_unifilar_reference():
    topology, _ = import_unifilar(REAL_PLAN.read_bytes(), ".dxf")
    network = topology["red_electrica"]
    boards = {board["id"]: board for board in network["tableros"]}
    feeders = {feeder["id"]: feeder for feeder in network["alimentadores"]}
    expected_tgtr2 = {"c1": "tdfch", "c2": "tdfch", "c3": "tfbahp", "c4": "tfbahs", "c5": "tfumas1",
                      "c6": "tfumas2", "c7": "tfvm", "c8": "subtdtgtr2"}
    assert {key: feeders[f"tgtr2:{key}"]["destino"] for key in expected_tgtr2} == expected_tgtr2
    expected_tgtr1 = {"linea1": "tda1", "linea2": "tda2", "linea3": "tdt1", "linea4": "tda4", "linea5": "tda3",
                      "linea6": "tdt2", "linea7": "tdt3", "linea8": "tdtfin"}
    assert {key: feeders[f"tgtr1:{key}"]["destino"] for key in expected_tgtr1} == expected_tgtr1
    assert feeders["tgetr1:linea10e"]["destino"] == "tdfe"
    assert boards["tgtr1"]["alimentado_por"] == "tr1" and boards["tgtr2"]["alimentado_por"] == "tr2"
    assert boards["tgetr1"]["alimentado_por"] == "ttatr1" and boards["ttatr1"]["alimentado_por"] == "tgtr1"
    meters = {meter["elemento"]: meter for meter in network["medidores_plano"]}
    assert (meters["tgtr1"]["equipo"], meters["tgtr1"]["transformador_corriente"]) == ("PM 820", "1250/5 A")
    assert (meters["tgtr2"]["equipo"], meters["tgtr2"]["transformador_corriente"]) == ("PM 820", "2000/5 A")
    assert meters["tgetr1"]["transformador_corriente"] == "630/5 A"


def test_grounded_narration_rejects_numbers_outside_the_plan_facts(network):
    from app.agents import model_agent

    data = {"red_electrica": network, "catalog": [{"normalized_code": "tgtr1", "friendly_name": "Llave general TG-TR1"}],
            "history": {"2026-05": {"circuits": {"tgtr1": {"energy_kwh": 1234.0}}}, "2026-06": {}}}
    facts = network_answers.facts(data, [], "2026-06")
    assert facts["balance"]["periodo"] == "mayo de 2026"
    assert any(meter["equipo"] == "PM 820" for meter in facts["medidores_dibujados"])
    assert not any("evidencia" in json.dumps(item) for item in facts["tableros_con_origen"])
    ok = "**TG-TR1** registró 1,234 kWh en mayo de 2026; lo alimenta TR-1 de 630 kVA con TC 1250/5 A."
    assert model_agent.grounded(ok, facts, "¿Cuánto midió TG-TR1?")
    assert model_agent.grounded("La cobertura es 99,0 % en TG-TR1.", {"pct": 99.0}, "")
    assert not model_agent.grounded("TG-TR1 consumió 9,876 kWh.", facts, "¿Cuánto midió TG-TR1?")


def test_network_questions_skip_planner_and_fall_back_to_server_reading(network, monkeypatch):
    from app.agents import model_agent, orchestrator

    data = {"red_electrica": network, "invoices": [], "catalog": [], "history": {}}
    dashboard = {"agent_data": data, "selected_month": "2026-05", "site_id": "s"}
    monkeypatch.setattr(model_agent, "decide", lambda *args, **kwargs: pytest.fail("no debe planificar"))
    monkeypatch.setattr(model_agent, "narrate_network", lambda question, facts, draft: ("Respuesta redactada.", "m"))
    result = orchestrator.chat_executive("¿De dónde se alimenta el TGE-TR1?", dashboard)
    assert result["answer"] == "Respuesta redactada." and result["mode"] == "gemini_grounded"
    monkeypatch.setattr(model_agent, "narrate_network", lambda question, facts, draft: None)
    result = orchestrator.chat_executive("¿De dónde se alimenta el TGE-TR1?", dashboard)
    assert "TR-1 (630 kVA) → TG-TR1 → TTA-TR1 → TGE-TR1" in result["answer"]


@pytest.mark.parametrize("question, expected", [
    ("¿De dónde se alimenta el chiller 1?", True),
    ("¿Cuadra el balance de energía en julio?", True),
    ("¿Cuáles son los puntos principales de medición?", True),
    ("¿Qué medidor tiene TG-TR1?", True),
    ("¿Qué eventos registró el panel principal este mes?", False),
    ("¿Qué anomalías tuvo el tablero general en junio?", False),
    ("¿Cuánto consumió el chiller conectado a TG-TR2?", False),
    ("¿Cuál es el balance de la factura?", False),
])
def test_only_structure_questions_go_to_the_unifilar(question, expected):
    assert network_answers.asks_network(question) is expected


def test_measurement_contract_states_aliases_and_unmetered_energy(network):
    data = {"red_electrica": network, "invoices": [],
            "catalog": [{"normalized_code": "tgtr1", "friendly_name": "Llave general TG-TR1", "raw_code": "TG-TR1"},
                        {"normalized_code": "tda1", "friendly_name": "Iluminación",
                         "raw_code": "Tablero TD-A1 (Alumbrado Primer Piso)"},
                        {"normalized_code": "ttatr1emergencia", "friendly_name": "Red de emergencia",
                         "raw_code": "TTA-TR1 Red de emergencia"},
                        {"normalized_code": "extra", "friendly_name": "Tablero TD-A2 auxiliar", "raw_code": "TD-A2 aux"},
                        {"normalized_code": "xyz", "friendly_name": "Punto desconocido", "raw_code": "XYZ"}],
            "history": {"2026-05": {"circuits": {"tgtr1": {"energy_kwh": 100.0}, "tda1": {"energy_kwh": 30.0}}}}}
    contract = network_answers.measurement_contract(data, [], "2026-05")
    nodes = {node["meter_id"]: node for node in contract["nodes"]}
    assert nodes["tgtr1"]["mapping_status"] == "confirmed" and "PM 820" in nodes["tgtr1"]["verification_note"]
    assert {"tablero general", "llave general"} <= set(nodes["tgtr1"]["aliases"])
    assert {"alumbrado", "piso 1"} <= set(nodes["tda1"]["aliases"])
    assert "grupo electrógeno" in nodes["ttatr1emergencia"]["aliases"]
    assert nodes["extra"]["mapping_status"] == "doubtful"
    assert nodes["xyz"]["mapping_status"] == "unconfirmed"
    assert contract["validation_summary"] == {
        "points": 5, "confirmed": 3, "doubtful": 1, "unconfirmed": 1, "meters_in_plan": 3,
        "points_with_drawn_meter": 1, "unmetered_pct": 70.0, "period": "mayo de 2026"}
    board = next(item for item in contract["unmetered_loads"]["boards"] if item["board"] == "TG-TR1")
    assert board["unmetered_kwh"] == 70 and "TD-A2" in " ".join(board["outputs_without_meter"])
    assert any(meter["model"] == "PM 820" and meter["meter_id"] == "tgtr1" for meter in contract["meters"])
