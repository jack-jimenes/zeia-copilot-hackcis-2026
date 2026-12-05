"""Índice del plano: zonas por título, objetos pegados (Excel o imágenes) y memoria de cálculo incrustada.

El dibujo vectorial manda. Las tablas pegadas se leen celda por celda (sin OCR) y se concilian con el dibujo
por código de tablero; cuando difieren, se marca la diferencia en lugar de reemplazar el dato del plano.
"""
from __future__ import annotations

import io
import logging
import re
from datetime import datetime

from app.services.plan_extractor import _plain, normalize_code

logger = logging.getLogger(__name__)

_OLE_SIGNATURE = bytes.fromhex("D0CF11E0A1B11AE1")
_EXCEL_CLSIDS = {"00020820-0000-0000-C000-000000000046", "00020830-0000-0000-C000-000000000046",
                 "00020810-0000-0000-C000-000000000046"}
_CONTROL = re.compile(r"%%[uUoOcCdDpP]")

# (tipo, relevancia, patrón). El orden importa: comunicaciones antes que leyendas o especificaciones genéricas.
_SECTION_RULES = (
    ("comunicaciones", "baja", r"comunicacion|voz|data\b|seguridad|cctv|alarma|telefon|sonido"),
    ("unifilar", "alta", r"^diagrama unifilar"),
    ("tablero", "alta", r"^tablero electrico\b"),
    ("esquema_control", "media", r"^esquema de control"),
    ("esquema_electrico", "alta", r"^esquema (?:electrico|de montante)"),
    ("cuadro_cargas", "alta", r"^cuadro de (?:cargas|alimentadores|maxima demanda)"),
    ("cuadro_constructivo", "baja", r"^cuadro de (?:cajas|bandejas|tuberias|ductos|conductores|buzones)"),
    ("leyenda", "media", r"^(?:leyenda|simbologia)"),
    ("notas", "media", r"^notas?(?: generales)?\s*:?$"),
    ("especificaciones", "baja", r"^especificaciones"),
    ("detalle", "baja", r"^detalle"),
    ("otro_cuadro", "por revisar", r"^cuadro de"),
)
_READ_BY = {"unifilar": "red eléctrica", "tablero": "red eléctrica", "esquema_electrico": "red eléctrica",
            "cuadro_cargas": "cuadro de alimentadores"}


def _clean(text: str) -> str:
    return " ".join(_CONTROL.sub("", str(text)).split())


def sections(rows) -> list[dict]:
    """Títulos de zona del plano clasificados por su utilidad para energía y medición."""
    found: dict[tuple[str, str], dict] = {}
    for row in rows:
        if getattr(row, "definition", False) or row.x is None or row.y is None:
            continue
        text = _clean(row.text)
        plain = _plain(text).strip(" .:")
        if not text or len(text) > 90:
            continue
        for kind, relevance, pattern in _SECTION_RULES:
            if re.search(pattern, plain) and (kind == "comunicaciones" and re.match(
                    r"(?:leyenda|especificaciones|cuadro|detalle|sistema|esquema|diagrama)", plain) or kind != "comunicaciones"):
                key = (plain, row.space)
                if key not in found:
                    found[key] = {"titulo": text.rstrip(":"), "tipo": kind, "relevancia": relevance,
                                  "lectura": _READ_BY.get(kind, "registrada, sin interpretar"),
                                  "espacio": row.space, "x": round(float(row.x), 2), "y": round(float(row.y), 2)}
                break
    order = {"alta": 0, "media": 1, "por revisar": 2, "baja": 3}
    return sorted(found.values(), key=lambda item: (order[item["relevancia"]], item["tipo"], item["titulo"]))


# --- Objetos pegados ---------------------------------------------------------------------------------------

def _cell(value) -> str:
    if isinstance(value, float):
        return f"{value:g}"
    return _clean(value)


def _header(sheet) -> dict:
    """Obra, fecha y título que el libro declara en su encabezado."""
    result = {}
    for row in range(min(sheet.nrows, 120)):
        cells = [_cell(v) for v in sheet.row_values(row)]
        joined = " ".join(cell for cell in cells if cell)
        plain = _plain(joined)
        for key in ("obra", "ubicacion", "fecha", "cliente"):
            if key in result or not plain.startswith(key):
                continue
            filled = [c for c in cells if c]
            inline = re.match(r"^[^:]+:\s*(.+)$", filled[0]) if filled else None
            value = inline[1] if inline else next((c.lstrip(": ").strip() for c in filled[1:] if c.strip(": ")), "")
            result[key] = re.split(r"\s+(?:REVISI|VOLTAGE)", value)[0].strip()
        if "titulo" not in result and re.match(r"cuadro de cargas", plain):
            result["titulo"] = joined
    return result


_ITEM = re.compile(r"^\d{1,2}E?$")


def _load_table(sheet) -> list[dict]:
    """Filas de alimentadores de un cuadro de cargas: ítem, tablero o carga y potencias en kW."""
    rows, system, started = [], "normal", False
    for index in range(sheet.nrows):
        values = sheet.row_values(index)
        cells = [(col, value) for col, value in enumerate(values) if _cell(value)]
        if not cells:
            continue
        texts = [(col, _cell(value)) for col, value in cells if isinstance(value, str)]
        first = _plain(texts[0][1]) if texts else ""
        if not started:
            started = any(_plain(text).startswith("cuadro de cargas") for _, text in texts)
            continue
        if first.startswith("sistema emergencia"):
            system = "emergencia"
            continue
        if first.startswith("sistema normal"):
            system = "normal"
            continue
        if first.startswith(("total", "seleccion")):
            break
        item = None
        name_col = None
        for col, value in cells[:3]:
            text = _cell(value).upper()
            if item is None and _ITEM.fullmatch(text.replace(".0", "") if isinstance(value, float) else text):
                item = text.replace(".0", "") if isinstance(value, float) else text
                continue
            if item is not None and isinstance(value, str) and re.search(r"[A-Za-z]", value):
                name_col = col
                break
        if item is None or name_col is None:
            continue
        numbers = [value for col, value in cells if col > name_col and isinstance(value, float)]
        name = _cell(values[name_col])
        rows.append({"item": item, "sistema": system, "nombre": name,
                     "codigo": normalize_code(re.sub(r"\(.*", "", name)),
                     "carga_instalada_kw": round(numbers[0] / 1000, 2) if numbers else None,
                     "maxima_demanda_kw": round(numbers[2] / 1000, 2) if len(numbers) > 2 else None})
    return rows


def _workbook(data: bytes) -> dict | None:
    import olefile
    import xlrd

    ole = olefile.OleFileIO(io.BytesIO(data))
    if not ole.exists("Workbook"):
        return None
    book = xlrd.open_workbook(file_contents=ole.openstream("Workbook").read(), on_demand=True)
    meta = ole.get_metadata()
    saved = meta.last_saved_time if isinstance(meta.last_saved_time, datetime) else None
    active = next((sheet for sheet in book.sheets() if sheet.sheet_selected), book.sheet_by_index(0))
    tables, details = {}, []
    for sheet in book.sheets():
        header = _header(sheet)
        title = header.get("titulo", "")
        match = re.search(r"cuadro de cargas\s+([a-z]{2,4}\s*-\s*[a-z0-9]+)", _plain(title))
        if not match:
            continue
        board = normalize_code(match[1])
        table = _load_table(sheet)
        if len(table) >= 2:
            tables[board] = {"hoja": sheet.name, "filas": table}
        else:
            details.append({"hoja": sheet.name, "tablero": board, "titulo": title})
    return {"hojas": book.nsheets, "hoja_visible": active.name, "nombres_hojas": book.sheet_names(),
            "guardado": saved.date().isoformat() if saved else None, "encabezado": _header(active),
            "cuadros_por_tablero": tables, "detalle_por_tablero": details}


def embedded_objects(doc) -> list[dict]:
    """Clasifica cada objeto pegado por su clase OLE; los Excel se leen, las imágenes sólo se registran."""
    objects = []
    for layout in doc.layouts:
        for entity in layout.query("OLE2FRAME IMAGE"):
            box = entity.bbox() if entity.dxftype() == "OLE2FRAME" else None
            item = {"espacio": layout.name, "entidad": entity.dxftype(), "tipo": "desconocido"}
            if box and box.has_data:
                item["ancho"], item["alto"] = round(box.size.x, 1), round(box.size.y, 1)
                item["x"], item["y"] = round(box.extmin.x, 1), round(box.extmax.y, 1)
            if entity.dxftype() == "IMAGE":
                item["tipo"] = "imagen_vinculada"
                definition = entity.image_def
                item["archivo"] = definition.dxf.filename if definition else None
                objects.append(item)
                continue
            data = entity.binary_data()
            start = data.find(_OLE_SIGNATURE)
            if start < 0:
                objects.append(item)
                continue
            try:
                import olefile

                ole = olefile.OleFileIO(io.BytesIO(data[start:]))
                clsid = (ole.root.clsid or "").upper()
                compobj = ole.openstream("\x01CompObj").read() if ole.exists("\x01CompObj") else b""
                label = " ".join(s.decode("latin1") for s in re.findall(rb"[\x20-\x7e]{4,}", compobj))
                item["clase"] = label or clsid
                if clsid in _EXCEL_CLSIDS or ole.exists("Workbook"):
                    item["tipo"] = "excel"
                    workbook = _workbook(data[start:])
                    if workbook:
                        item["libro"] = workbook
                elif re.search(r"picture|bitmap|paint|image|metafile", label, re.I):
                    item["tipo"] = "imagen"
            except ImportError:
                item["tipo"] = "sin_lector"
            except Exception as exc:  # Un objeto dañado no debe impedir leer el resto del plano.
                logger.info("Objeto pegado ilegible: %s", type(exc).__name__)
                item["tipo"] = "ilegible"
            objects.append(item)
    return objects


# --- Conciliación con el dibujo ----------------------------------------------------------------------------

def _primary(objects: list[dict]) -> dict | None:
    """Une los cuadros de todas las copias del libro; para cada tablero manda la copia guardada más tarde."""
    books = sorted((item["libro"] for item in objects if item.get("libro") and item["libro"]["cuadros_por_tablero"]),
                   key=lambda book: book["guardado"] or "")
    if not books:
        return None
    merged = {**books[-1], "cuadros_por_tablero": {}, "detalle_por_tablero": []}
    for book in books:
        for board, table in book["cuadros_por_tablero"].items():
            merged["cuadros_por_tablero"][board] = {**table, "guardado": book["guardado"]}
    details = {d["tablero"]: d for book in books for d in book["detalle_por_tablero"]}
    merged["detalle_por_tablero"] = [d for board, d in details.items() if board not in merged["cuadros_por_tablero"]]
    return merged


def _same_code(a: str, b: str) -> bool:
    """Tolera erratas de letras transpuestas (TFD-AAE por TDF-AAE)."""
    return a == b or len(a) == len(b) >= 5 and sorted(a) == sorted(b) and sum(x != y for x, y in zip(a, b)) == 2


def reconcile(network: dict, objects: list[dict], plan_text: str) -> dict | None:
    """Compara la memoria de cálculo pegada con los alimentadores del dibujo, tablero por tablero."""
    book = _primary(objects)
    if not book:
        return None
    boards = {board["id"]: board for board in network["tableros"]}
    feeders = [feeder for feeder in network["alimentadores"]]
    emergency = {board["id"]: next((other["id"] for other in boards.values() if other["tipo"] == "general_emergencia"
                                    and other["id"].endswith(board["id"][-3:])), None)
                 for board in boards.values() if board["tipo"] == "general"}
    items = []
    for source, table in book["cuadros_por_tablero"].items():
        for row in table["filas"]:
            origin = emergency.get(source) if row["sistema"] == "emergencia" else source
            code = row["codigo"]
            if not origin or not code or _plain(row["nombre"]).startswith("reserva"):
                continue
            plan = next((f for f in feeders if f["tablero_origen"] == origin and f.get("destino")
                         and _same_code(f["destino"], code)), None)
            entry = {"tablero_origen": origin, "destino": row["nombre"], "hoja": table["hoja"],
                     "kw_memoria": row["carga_instalada_kw"]}
            if plan and plan["destino"] != code:
                entry["nota"] = f"La memoria lo escribe «{row['nombre']}»; en el plano es {boards[plan['destino']]['codigo']}."
            if plan:
                kw = (plan.get("capacidad_plano") or {}).get("potencia_kw")
                entry.update(salida_plano=plan["codigo"], kw_plano=kw)
                if kw and row["carga_instalada_kw"]:
                    gap = (row["carga_instalada_kw"] - kw) / kw * 100
                    entry["diferencia_pct"] = round(gap, 1)
                    entry["estado"] = "coincide" if abs(gap) <= 5 else "difiere"
                else:
                    entry["estado"] = "mismo destino"
            elif code in boards and not boards[code].get("alimentado_por"):
                entry["estado"] = "origen sugerido"
            elif code in boards:
                entry["estado"] = "otro origen en el plano"
                entry["origen_plano"] = boards[code]["alimentado_por"]
            else:
                entry["estado"] = "solo en la memoria"
            items.append(entry)
    header = book["encabezado"]
    warnings = []
    place = header.get("ubicacion") or header.get("obra") or ""
    words = [w for w in re.findall(r"[a-z]{4,}", _plain(place)) if w not in {"centro", "comercial", "tienda", "departamento"}]
    if words and not all(word in plan_text for word in words):
        warnings.append(f"El encabezado del libro menciona «{place}», que no aparece en el plano: puede ser una plantilla de otra obra.")
    if header.get("fecha") and book["guardado"] and book["guardado"][:4] not in header["fecha"]:
        warnings.append(f"El encabezado dice «{header['fecha']}», pero el libro se guardó por última vez el {book['guardado']}.")
    copies = [item["libro"]["guardado"] for item in objects if item.get("libro")]
    if len(copies) > 1:
        warnings.append(f"El plano trae {len(copies)} copias del libro con fechas distintas; se usa la más reciente ({book['guardado']}).")
    counts = {}
    for entry in items:
        counts[entry["estado"]] = counts.get(entry["estado"], 0) + 1
    return {"fuente": "Memoria de cálculo en Excel pegada en el plano", "guardado": book["guardado"],
            "encabezado": header, "hojas": book["hojas"], "advertencias": warnings, "resumen": counts,
            "comparacion": items,
            "tableros_con_detalle_de_circuitos": sorted({d["tablero"] for d in book["detalle_por_tablero"]})}


def plan_index(doc, rows, network: dict) -> dict:
    objects = embedded_objects(doc)
    plan_text = _plain(" ".join(_clean(row.text) for row in rows))
    found = sections(rows)
    summary = {}
    for item in found:
        summary[item["relevancia"]] = summary.get(item["relevancia"], 0) + 1
    pasted = {}
    for item in objects:
        pasted[item["tipo"]] = pasted.get(item["tipo"], 0) + 1
    return {
        "secciones": found,
        "resumen_secciones": summary,
        "objetos_pegados": [{key: value for key, value in item.items() if key != "libro"}
                            | ({"hoja_visible": item["libro"]["hoja_visible"], "guardado": item["libro"]["guardado"],
                                "hojas": item["libro"]["hojas"]} if item.get("libro") else {})
                            for item in objects],
        "resumen_objetos": pasted,
        "memoria_calculo": reconcile(network, objects, plan_text),
    }
