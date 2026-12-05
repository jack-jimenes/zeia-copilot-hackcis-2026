import gzip
import io
import json
import sys
from pathlib import Path

import ezdxf

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.unifilar import import_unifilar  # noqa: E402


def analyze(doc, **kwargs):
    stream = io.StringIO()
    doc.write(stream)
    return import_unifilar(stream.getvalue().encode(), ".dxf", **kwargs)[0]


def label(model, text, x, y, *, layer="0", rotation=0):
    return model.add_text(text, dxfattribs={"insert": (x, y), "height": 1, "layer": layer, "rotation": rotation})


def test_feeder_matrices_join_normal_and_emergency_power_by_column():
    doc = ezdxf.new()
    doc.layers.new("CUADRO_ALIM", dxfattribs={"color": 1})
    model = doc.modelspace()
    label(model, "TG-TR1 (TIENDA)", 0, 100)
    label(model, "TGE-TR1 EMERGENCIA", 500, 100)

    for text, x, y in (("ALIMENTADOR N°", 0, 30), ("TABLERO", 0, 26), ("POT. (Fuerza kW)", 0, 24),
                       ("POT. TOTAL (Kw)", 0, 22), ("CORRIENTE (A)", 0, 18),
                       ("POT. TOTAL (Kw)", 500, 22), ("CORRIENTE (A)", 500, 18)):
        label(model, text, x, y, layer="CUADRO_ALIM")
    for x, number, board, kw, amps in ((20, "1", "TD-A1", "86", "150"), (32, "2", "TD-A2", "0", "0"),
                                       (520, "1E", "TDE-A1", "17,14", "36.16"), (532, "2E", "TDE-A2", "-", "42.71")):
        for text, dx, y in ((number, 0, 30), (board, 0, 26), (kw, .3, 21.6), (amps, .6, 17.6)):
            label(model, text, x + dx, y, layer="CUADRO_ALIM")
    label(model, "993", 20, 24, layer="CUADRO_ALIM")

    topology = analyze(doc)
    executive = topology["executive"]
    codes = {board["id"]: board["codigo"] for board in executive["tableros"]}
    routes = {(codes[route["tablero_id"]], route["codigo"], codes[route["tablero_destino_id"]]): route["capacidad_plano"]
              for route in executive["conexiones_identificadas"]}
    assert routes == {
        ("TG-TR1", "Línea 1", "TD-A1"): {"potencia_kw": 86.0, "corriente_a": 150.0},
        ("TG-TR1", "Línea 2", "TD-A2"): {"potencia_kw": 0.0, "corriente_a": 0.0},
        ("TGE-TR1", "Línea 1E", "TDE-A1"): {"potencia_kw": 17.14, "corriente_a": 36.16},
        ("TGE-TR1", "Línea 2E", "TDE-A2"): {"corriente_a": 42.71},
    }
    emergency = next(outlet for outlet in topology["outlets"] if outlet["code"] == "Línea 1E")
    assert "17,14" in {ref["text"] for ref in emergency["evidence"]}


def test_closed_frames_and_power_headings_disambiguate_tightly_spaced_vertical_circuits():
    doc = ezdxf.new()
    model = doc.modelspace()
    doc.linetypes.new("PUNTEADO", dxfattribs={"pattern": [1.0, .5, -.5]})
    for x, code in ((0, "TD-F TABLERO FUERZA NORMAL"), (17, "TD-FE")):
        corners = [(x, 0), (x + 14, 0), (x + 14, 40), (x, 40)]
        style = {"linetype": "PUNTEADO"}
        if x == 0:
            model.add_lwpolyline(corners, close=True, dxfattribs=style)
        else:
            for start, end in zip(corners, corners[1:] + corners[:1]):
                model.add_line(start, end, dxfattribs=style)
        label(model, code, x + 2, 38)
    label(model, "TD-F3", 400, 38)
    label(model, "C.I. (kW) = 12", 401, 44)
    label(model, "M.D. (kW) = 10", 401, 41)
    for x, code, load, switch in ((7, "C1", "LETRERO LUMINOSO", "2x25A"), (8.4, "C2", "SECAMANOS", "2x20A"),
                                  (24, "C1", "PUNTO FUERZA", "2x32A"),
                                  (407, "C1-1F1", "LETRERO LUMINOSO", "2x25A"),
                                  (409, "C1-1F2", "SECAMANOS", "2x20A")):
        label(model, switch, x + .15, 28)
        label(model, code, x, 23)
        label(model, "3x4mm2", x + .2, 9, rotation=90)
        label(model, load, x, 7, rotation=90)

    executive = analyze(doc)["executive"]
    boards = {board["id"]: board["codigo"] for board in executive["tableros"]}
    assert {(boards[route["tablero_id"]], route["codigo"], route["datos_tecnicos"]["llave"]["texto"])
            for route in executive["conexiones_identificadas"]} == {
        ("TD-F", "C-1", "2x25A"), ("TD-F", "C-2", "2x20A"), ("TD-FE", "C-1", "2x32A"),
        ("TD-F3", "C1-1F1", "2x25A"), ("TD-F3", "C1-1F2", "2x20A"),
    }
    assert not executive["por_revisar"]


def test_notes_stay_out_of_the_analysis_and_reserves_stay_out_of_review():
    doc = ezdxf.new()
    model = doc.modelspace()
    notes = ["ESPECIFICACIONES TÉCNICAS BOMBAS", "NOTAS GENERALES ILUMINACIÓN", "12.- BOMBAS", "a) TOMAS",
             "LEYENDA DE ALUMBRADO", "GABINETES DE VOZ Y RED DE DATOS", "TUBERÍAS Y BANDEJAS PARA BOMBAS",
             "EL CONTRATISTA SUMINISTRARÁ CLIMATIZACIÓN", "ILUMINACIÓN " + "x" * 75]
    for index, note in enumerate(notes):
        label(model, note, index * 3, 20, rotation=90)
    model.add_mtext("NOTAS GENERALES\\PBOMBAS DEL SEGUNDO PISO", dxfattribs={"insert": (60, 20), "char_height": 1})
    label(model, "RESERVA", 24, 20, rotation=90)
    label(model, "ILUMINACIÓN DE LA TIENDA", 26, 20, rotation=90)
    archives = []

    topology = analyze(doc, save_evidence=archives.append)
    executive = topology["executive"]
    assert len(topology["inventory"]) == 0
    assert [row["texto"] for row in executive["por_revisar"]] == ["ILUMINACIÓN DE LA TIENDA"]
    assert executive["metricas_auditoria"]["circuitos_reserva"] == 1
    assert executive["metricas_auditoria"]["reservas_sin_tablero"] == 1
    assert executive["metricas_auditoria"]["textos_extraidos"] == 2
    assert notes[0] in {row["text"] for row in json.loads(gzip.decompress(archives[0]))["textos"]}


def test_ambiguous_circuit_keeps_its_nearest_board_and_load():
    doc = ezdxf.new()
    model = doc.modelspace()
    model.add_lwpolyline([(0, 0), (25, 0), (25, 40), (0, 40)], close=True)
    label(model, "TD-F", 2, 38)
    label(model, "TD-A1", 30, 22)
    label(model, "C-5", 17, 23)
    label(model, "C-6", 17, 23)
    label(model, "TOMAS OFICINAS", 17, 7, rotation=90)
    label(model, "C-7 TOMAS DE SALA", 15, 9)
    result = analyze(doc)
    outlet, = [route for route in result["outlets"] if route["code"] == "C-7"]
    assert outlet["status"] == "label" and outlet["confidence"] == "medium"
    assert next(board for board in result["boards"] if board["id"] == outlet["board_id"])["code"] == "TD-F"
    executive = result["executive"]
    inferred, = [route for route in executive["conexiones_identificadas"] if route["codigo"] == "Línea por confirmar"]
    assert inferred["status"] == "label" and inferred["confidence"] == "medium"
    assert inferred["tablero_id"] == next(board["id"] for board in executive["tableros"] if board["codigo"] == "TD-F")


def test_riser_maps_split_level_titles_and_inherits_floor_to_internal_loads():
    doc = ezdxf.new()
    model = doc.modelspace()
    for title, x, y in (("ESQUEMA DE MONTANTES", 20, 250), ("CUARTO PISO ESTACIONAMIENTOS", 0, 300),
                        ("QUINTO PISO", 0, 330), ("CUARTO DE ASCENSORES", 12, 352), ("6° PISO", 12, 348),
                        ("AZOTEA 7° PISO", 60, 375), ("TD-ES", 40, 298), ("TDE-ES", 60, 298),
                        ("TDF-BH", 25, 350), ("AA-01", 70, 374), ("TD-LEJANO", 600, 300)):
        label(model, title, x, y)
    model.add_lwpolyline([(500, 0), (520, 0), (520, 40), (500, 40)], close=True)
    label(model, "TD-ES", 502, 38)
    label(model, "TABLERO TOMACORRIENTES CUARTO PISO", 502, 35)
    label(model, "C1", 507, 23)
    label(model, "2x25A", 507, 28)
    label(model, "TOMAS OFICINAS ADMINISTRATIVAS", 507, 7, rotation=90)

    executive = analyze(doc)["executive"]
    floors = {floor["id"]: floor for floor in executive["pisos"]}
    for level, expected in (("nivel:4", {"TD-ES", "TDE-ES"}), ("nivel:6", {"TDF-BH"}), ("nivel:100", {"AA-01"})):
        assert {board["codigo"] for board in floors[level]["tableros"]} == expected
    assert floors["nivel:4"]["detalle"] == "Estacionamientos"
    assert floors["nivel:6"]["detalle"] == "Cuarto de ascensores"
    assert floors["nivel:100"]["detalle"] == "Piso 7"
    assert "nivel:7" not in floors
    route, = executive["conexiones_identificadas"]
    assert route["pisos_ids"] == ["nivel:4"]
    assert len(route["areas_ids"]) == 1
    affected = [area for area in floors["nivel:4"]["areas"] if area["id"] in route["areas_ids"]]
    assert [area["ambiente"] for area in affected] == ["Oficinas"]


def test_riser_bands_stop_at_the_slabs_and_split_shared_rows_by_column():
    from types import SimpleNamespace

    from app.services.cad_executive import _floor_at, _montante_y_bands

    def mark(x, y):
        return SimpleNamespace(x=x, y=y, height=2)

    bands = [(mark(0, 10), "nivel:1"), (mark(0, 70), "nivel:2"), (mark(0, 130), "nivel:3"),
             (mark(140, 190), "nivel:100"), (mark(60, 194), "nivel:6")]
    slabs = [(-2, 220, y) for y in (5, 65, 125, 185)]
    neighbour = [(400, 700, 100)]  # Esquema de otro tablero dibujado a la misma altura que el montante.
    band = _montante_y_bands(bands, slabs + neighbour)
    assert band["x_max"] < 400
    assert _floor_at(band, 100, 90) == "nivel:2"
    assert _floor_at(band, 500, 90) is None
    assert _floor_at(band, 130, 200) == "nivel:100" and _floor_at(band, 50, 200) == "nivel:6"


def test_loose_labels_resolve_from_title_block_riser_column_named_board_and_network():
    from types import SimpleNamespace

    from app.services.cad_executive import (
        _board_below, _board_named, _declared_floor_near, _in_title_block, _network_target,
    )

    def text(value, x, y, height=1.5, space="Model"):
        return SimpleNamespace(text=value, x=x, y=y, height=height, space=space)

    # El subtítulo de la lámina junto a PLANO:/ESCALA: no es una carga.
    fields = [text("PLANO:", 10, 10.1, 0.1), text("ESCALA:", 10.2, 10.05, 0.1)]
    assert _in_title_block(text("ALUMBRADO", 10.1, 10, 0.1), fields)
    assert not _in_title_block(text("ALUMBRADO", 90, 10, 0.1), fields)

    # Rótulos del montante: emergencia al tablero de emergencia al pie de su columna, el resto al normal.
    boards = [(text("TD-ES", 60, 286, 2.5), "TD-ES"), (text("TDE-ES", 99, 286, 2.5), "TDE-ES"),
              (text("TD-A3", 65, 230, 2.5), "TD-A3")]
    assert _board_below(text("LUCES EMERGENCIA", 113, 413), boards)[1] == "TDE-ES"
    assert _board_below(text("ALUMBRADO", 43, 415), boards)[1] == "TD-ES"
    assert _board_below(text("ALUMBRADO", 43, 200), boards) is None
    rows = [text("TOMACORRIENTES 4TO. PISO", 40, 293), text("ALUMBRADO", 40, 296)]
    assert _declared_floor_near(rows[1], rows) == 4

    canonical = {"tgtr1": {"id": "b1", "codigo": "TG-TR1"}, "tfasc1": {"id": "b2", "codigo": "TF-ASC1"},
                 "tfasc2": {"id": "b3", "codigo": "TF-ASC2"}, "tgtr2": {"id": "b4", "codigo": "TG-TR2"}}
    assert _board_named("ALUMB. ASC. 1", canonical)["codigo"] == "TF-ASC1"
    assert _board_named("ASCENSOR 2", canonical)["codigo"] == "TF-ASC2"
    assert _board_named("ALUMBRADO", canonical) is None

    # Una salida sin destino toma el subtablero que la red eléctrica dedujo, aunque solo la red lo conozca.
    network = {"tableros": [{"id": "subtdtgtr2", "codigo": "SUBTD-TG-TR2", "nombre": "Subtablero"}],
               "alimentadores": [{"tablero_origen": "tgtr2", "codigo": "C-8", "destino": "subtdtgtr2",
                                  "regla": "Única salida libre."}]}
    target, rule = _network_target(network, canonical["tgtr2"], "C-8", canonical)
    assert target["codigo"] == "SUBTD-TG-TR2" and rule == "Única salida libre." and "subtdtgtr2" in canonical
    assert _network_target(network, canonical["tgtr2"], "C-9", canonical) is None


def test_executive_keeps_loads_with_incomplete_coordinates_for_review():
    from app.services.cad_executive import build_executive
    from app.services.cad_extraction import CadText
    from app.services.unifilar import _BOARD

    def row(handle, name, y):
        return CadText(handle, name, 40, y, 0, "0", 0, None, 1.5, "TEXT", "Model", handle, (), False)

    rows = [row("1", "TD-ES", 286), row("2", "ALUMBRADO", 296), row("3", "6° PISO", None),
            row("4", "4° PISO", 298), row("5", "BOMBAS", None)]
    executive = build_executive({"boards": [], "outlets": [], "inventory": []}, rows, [], _BOARD, {})

    route, = executive["conexiones_identificadas"]
    assert route["pisos_ids"] == ["nivel:4"]
    pending, = executive["por_revisar"]
    assert pending["texto"] == "BOMBAS"
    assert pending["coordenadas"] == {"x": 40, "y": None}
