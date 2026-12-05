import os
import sys
from pathlib import Path
from types import SimpleNamespace

import ezdxf
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.agents import network_answers  # noqa: E402
from app.services.plan_sections import _load_table, embedded_objects, reconcile, sections  # noqa: E402


def _row(text, x=0.0, y=0.0, space="Model"):
    return SimpleNamespace(text=text, x=x, y=y, space=space, definition=False)


class _Sheet:
    """Hoja mínima con la interfaz de xlrd que usa el lector de cuadros de cargas."""

    def __init__(self, rows):
        width = max(len(row) for row in rows)
        self._rows = [row + [""] * (width - len(row)) for row in rows]
        self.nrows = len(rows)

    def row_values(self, index):
        return self._rows[index]


def test_sections_are_ranked_by_usefulness_for_energy():
    found = sections([_row("DIAGRAMA UNIFILAR"), _row("%%UTABLERO ELÉCTRICO TG-TR1"), _row("CUADRO DE CAJAS"),
                      _row("DETALLE DE BANDEJA DE ENERGIA"), _row("LEYENDA DE COMUNICACIONES Y SERVICIOS"),
                      _row("NOTAS GENERALES:"), _row("(VER NOTA 2 ADJUNTO)"), _row("CUADRO DE CARGAS TD-T1")])
    kinds = {item["titulo"]: (item["tipo"], item["relevancia"]) for item in found}
    assert kinds["DIAGRAMA UNIFILAR"] == ("unifilar", "alta")
    assert kinds["TABLERO ELÉCTRICO TG-TR1"] == ("tablero", "alta")
    assert kinds["CUADRO DE CARGAS TD-T1"] == ("cuadro_cargas", "alta")
    assert kinds["NOTAS GENERALES"] == ("notas", "media")
    assert kinds["CUADRO DE CAJAS"][1] == kinds["DETALLE DE BANDEJA DE ENERGIA"][1] == "baja"
    assert kinds["LEYENDA DE COMUNICACIONES Y SERVICIOS"] == ("comunicaciones", "baja")
    assert "(VER NOTA 2 ADJUNTO)" not in kinds
    assert found[0]["relevancia"] == "alta" and found[-1]["relevancia"] == "baja"


def test_load_table_reads_feeders_after_the_title_only():
    sheet = _Sheet([
        ["", "4.0", "37.0", "3-1x4mm2 LSOH"],
        ["", "CUADRO DE CARGAS TG-TR1"],
        ["", "Tablero", "Carga"],
        ["", "SISTEMA NORMAL"],
        [1.0, "TD-A1 (1° PISO)", 93327.0, 1.0, 93327.0],
        [10.0, "RESERVA", 0.0],
        ["", "SISTEMA EMERGENCIA"],
        ["1E", "TFD-AAE", 48290.0, 1.0, 48290.0],
        ["", "TOTAL", 1.0],
        [2.0, "NO DEBE LEERSE", 5.0],
    ])
    rows = _load_table(sheet)
    assert [(row["item"], row["sistema"], row["codigo"], row["carga_instalada_kw"]) for row in rows] == [
        ("1", "normal", "tda1", 93.33), ("10", "normal", "reserva", 0.0), ("1E", "emergencia", "tfdaae", 48.29)]


def test_reconcile_prefers_the_drawing_and_flags_template_from_another_site():
    network = {"tableros": [{"id": "tgtr1", "codigo": "TG-TR1", "tipo": "general", "alimentado_por": "tr1"},
                            {"id": "tgetr1", "codigo": "TGE-TR1", "tipo": "general_emergencia", "alimentado_por": "ttatr1"},
                            {"id": "tda1", "codigo": "TD-A1", "tipo": "distribucion", "alimentado_por": "tgtr1"},
                            {"id": "tdfaae", "codigo": "TDF-AAE", "tipo": "distribucion", "alimentado_por": "tgetr1"},
                            {"id": "tdffe", "codigo": "TDF-FE", "tipo": "distribucion", "alimentado_por": None}],
               "alimentadores": [{"tablero_origen": "tgtr1", "codigo": "Línea 1", "destino": "tda1",
                                  "capacidad_plano": {"potencia_kw": 86.0}},
                                 {"tablero_origen": "tgetr1", "codigo": "Línea 7E", "destino": "tdfaae",
                                  "capacidad_plano": {"potencia_kw": 47.0}}]}
    table = {"hoja": "CC_TG-TR1", "filas": [
        {"item": "1", "sistema": "normal", "nombre": "TD-A1 (1° PISO)", "codigo": "tda1", "carga_instalada_kw": 93.33},
        {"item": "1E", "sistema": "emergencia", "nombre": "TFD-AAE", "codigo": "tfdaae", "carga_instalada_kw": 48.29},
        {"item": "8E", "sistema": "emergencia", "nombre": "TDF-FE", "codigo": "tdffe", "carga_instalada_kw": 74.2},
        {"item": "9", "sistema": "normal", "nombre": "CARGADOR BATERIA", "codigo": "cargadorbateria", "carga_instalada_kw": 5.0}]}
    book = {"guardado": "2014-04-29", "hojas": 37, "cuadros_por_tablero": {"tgtr1": table}, "detalle_por_tablero": [],
            "encabezado": {"ubicacion": "CENTRO COMERCIAL SAN BORJA", "fecha": "JUNIO 2012"}}
    result = reconcile(network, [{"libro": book}, {"libro": {**book, "guardado": "2012-07-03"}}], "multitienda salaverry")
    states = {item["destino"]: item for item in result["comparacion"]}
    assert states["TD-A1 (1° PISO)"]["estado"] == "difiere" and states["TD-A1 (1° PISO)"]["diferencia_pct"] == 8.5
    assert states["TFD-AAE"]["estado"] == "coincide" and "TDF-AAE" in states["TFD-AAE"]["nota"]
    assert states["TDF-FE"]["estado"] == "origen sugerido"
    assert states["CARGADOR BATERIA"]["estado"] == "solo en la memoria"
    assert any("SAN BORJA" in warning for warning in result["advertencias"])
    assert any("JUNIO 2012" in warning for warning in result["advertencias"])
    assert any("2 copias" in warning for warning in result["advertencias"])


def test_plan_without_pasted_objects_has_empty_inventory():
    assert embedded_objects(ezdxf.new()) == []


def test_copilot_routes_questions_about_the_pasted_excel():
    assert network_answers.asks_network("¿Coincide la memoria de cálculo con el dibujo?")
    assert network_answers.asks_network("¿Qué contiene el plano además del unifilar?")
    assert not network_answers.asks_network("¿Cuánto consumió el tablero general en junio?")


REAL_PLAN = Path(os.environ.get("ZEIA_UNIFILAR_DXF", Path.home() / "Downloads" / "Diagrama unifilar.dxf"))


@pytest.mark.skipif(not REAL_PLAN.is_file(), reason="El unifilar privado de Salaverry no está en este equipo.")
def test_salaverry_plan_index_reads_the_embedded_load_workbook():
    from app.services.unifilar import import_unifilar

    plan = import_unifilar(REAL_PLAN.read_bytes(), ".dxf")[0]["red_electrica"]["plano"]
    assert plan["resumen_objetos"] == {"imagen": 9, "excel": 3}
    assert {item["hoja_visible"] for item in plan["objetos_pegados"] if item["tipo"] == "excel"} == {
        "CC_TG-TR1 (27-06-12)", "CC_TG-TR2(27-06-12)", "RESUMEN(27-06-12)"}
    titles = {item["titulo"]: item["relevancia"] for item in plan["secciones"]}
    assert titles["CUADRO DE CAJAS"] == "baja" and titles["ESQUEMA DE MONTANTE GENERAL"] == "alta"
    memory = plan["memoria_calculo"]
    assert memory["guardado"] == "2014-04-29"
    rows = {item["destino"]: item for item in memory["comparacion"]}
    assert rows["TD-A2(2° PISO)"]["estado"] == "coincide" and rows["TD-A2(2° PISO)"]["kw_plano"] == 86.0
    assert rows["TFD-AAE"]["salida_plano"] == "Línea 7E"
    assert any("SAN BORJA" in warning for warning in memory["advertencias"])
