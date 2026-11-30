"""Extrae niveles y referencias eléctricas de planos sin enviar el documento fuera del servidor."""

from __future__ import annotations

import io
import re
import unicodedata

import pdfplumber
from pdfplumber.utils import extract_text
from PIL import Image

from app.services.pdf_ingest import _ocr, validate_document

AUTOCAD_NOTICE = "Los planos de AutoCAD (.dwg) deben exportarse primero a PDF (Ctrl+P → DWG to PDF) o imagen PNG para analizar sus pisos y circuitos."
MAX_FLOORS = 8
EQUIPMENT_LABELS = {
    "climatizacion": "Climatización", "iluminacion": "Iluminación", "refrigeracion": "Refrigeración",
    "ventilacion": "Ventilación", "bombeo": "Bombeo", "servicios": "Servicios generales",
}
_MAIN = {"tgtr1": ("Iluminación general", "iluminacion"),
         "tgtr2": ("Climatización y Fuerza", "climatizacion"),
         "tgetr1": ("Servicios y fuerza general", "servicios")}
_ROMAN = {key: i for i, key in enumerate(("i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x"), 1)}
_LEVEL = re.compile(
    r"\b(?:(?P<basement>sotano|subsuelo)(?:\s*(?P<sub>[0-9]+))?|(?P<roof>azotea|cubierta)|"
    r"(?P<ground>planta\s+baja)|(?:piso|planta|nivel)\s*[-:°º]?\s*(?P<num>[0-9]+|viii|vii|vi|iv|iii|ii|ix|x|v|i))\b"
)
_CODE = re.compile(
    r"(?<![\w-])(?:TG\s*E?\s*[-–]?\s*TR\s*[-–]?\s*\d{1,2}|"
    r"T[DGF](?:[FG])?\s*[-–]\s*[A-Z]{1,6}\s*\d{0,3}|"
    r"(?:CIRCUITO|CIRC|CIR|CKT|MEDIDOR)\s*[-:# ]\s*[A-Z]{0,4}\d{1,4}|"
    r"C\s*[-–]\s*\d{1,4}|(?:CHILLER|EXTRACTOR|BOMBA|COMPRESOR)\s*[-–]?\s*\d{1,3})(?![\w-])", re.I,
)
_CLASSIFIERS = (
    ("refrigeracion", r"refrig|congel|camara de frio|compresor|vitrina"),
    ("climatizacion", r"climat|chiller|acondicionado|hvac|enfriador|tfaa"),
    ("iluminacion", r"ilumin|alumbr|luminaria|\bluces\b"),
    ("ventilacion", r"ventil|extractor|tfvm"), ("bombeo", r"bomba|bombeo"),
)


def normalize_code(value: str) -> str:
    folded = "".join(c for c in unicodedata.normalize("NFKD", value.casefold()) if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]", "", folded)


def _plain(value: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", value.casefold()) if not unicodedata.combining(c))


def _levels(line: str) -> list[tuple[int, str]]:
    levels = []
    for found in _LEVEL.finditer(_plain(line)):
        number = found["num"]
        if found["roof"]:
            levels.append((10000, "Azotea"))
        elif found["basement"]:
            sub = int(found["sub"] or 1)
            levels.append((-sub, f"Sótano {sub}" if found["sub"] else "Sótano"))
        elif found["ground"] or number == "0":
            levels.append((0, "Planta baja"))
        elif number:
            n = int(number) if number.isdigit() else _ROMAN[number]
            if 0 < n < 1000:
                levels.append((n, f"Piso {n}"))
    return levels


def _plan_text(data: bytes, ext: str) -> list[list[str]]:
    if ext != ".pdf":
        with Image.open(io.BytesIO(data)) as image:
            return [_ocr(image).splitlines()]
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        pages = []
        for page in pdf.pages:
            text = extract_text([char for char in page.chars if char["upright"]]).splitlines()
            for sign in (1, -1):
                rotated = []
                for char in page.chars:
                    if char["upright"] or sign * char["matrix"][1] <= 0:
                        continue
                    x0, x1 = (char["y0"], char["y1"]) if sign > 0 else (char["top"], char["bottom"])
                    top, bottom = char["x0"], char["x1"]
                    rotated.append({**char, "upright": True, "x0": x0, "x1": x1, "top": top, "bottom": bottom,
                                    "doctop": top, "width": x1 - x0, "height": bottom - top})
                text.extend(extract_text(rotated).splitlines())
            pages.append(text)
        return pages


def _description(line: str, match: re.Match) -> str:
    suffix = line[match.end():].strip(" \t:-–—()·")
    suffix = _CODE.split(suffix, maxsplit=1)[0].strip(" \t:-–—()·")
    if len(re.findall(r"[a-záéíóúñ]{3,}", suffix.lower())) >= 1 and not _levels(suffix):
        return suffix[:120]
    prefix = line[:match.start()].strip(" \t:-–—()·")
    if not _CODE.search(prefix) and not _levels(prefix) and any(re.search(p, _plain(prefix)) for _, p in _CLASSIFIERS):
        return prefix[:120]
    return ""


def _equipment(code: str, description: str) -> str:
    area = next((label for label, pattern in _CLASSIFIERS if re.search(pattern, _plain(description))), None)
    if area:
        return area
    if code in _MAIN:
        return _MAIN[code][1]
    if re.match(r"tda\d", code):
        return "iluminacion"
    return next((label for label, pattern in _CLASSIFIERS if re.search(pattern, code)), "servicios")


def extract_plan_structure(plan_bytes: bytes | None, filename: str | None) -> tuple[list[dict], list[dict]]:
    pages = []
    if plan_bytes and filename:
        ext, _ = validate_document(filename, plan_bytes)
        try:
            pages = _plan_text(plan_bytes, ext)
        except Exception:
            # Un plano escaneado sin texto legible conserva un nivel para revisión.
            if ext == ".pdf":
                try:
                    with pdfplumber.open(io.BytesIO(plan_bytes)) as pdf:
                        if not pdf.pages:
                            raise ValueError
                except Exception as exc:
                    raise ValueError("No se pudo abrir el plano. Verifica que el PDF sea válido.") from exc
    levels = {key: label for lines in pages for line in lines for key, label in _levels(line)}
    ordered = sorted(levels)[:MAX_FLOORS]
    floors = [{"floor_number": index, "label": levels[key]} for index, key in enumerate(ordered, 1)]
    numbers = dict(zip(ordered, range(1, len(ordered) + 1)))
    if not floors:
        floors = [{"floor_number": 1, "label": "Nivel principal"}]
    circuits = {}
    for lines in pages:
        page_levels = list(dict.fromkeys(key for line in lines for key, _ in _levels(line)))
        current = page_levels[0] if len(page_levels) == 1 else (ordered[0] if ordered else None)
        for line in lines:
            line_levels = _levels(line)
            if line_levels:
                current = line_levels[0][0]
            for match in _CODE.finditer(line):
                code = match[0].strip()
                key = normalize_code(code)
                if key in circuits or len(circuits) >= 500:
                    continue
                suffix = re.fullmatch(r"tda(\d+)", key)
                floor_key = int(suffix[1]) if suffix and int(suffix[1]) in levels else current
                if floor_key is not None and floor_key not in numbers:
                    continue
                floor = numbers.get(floor_key, 1)
                desc = _description(line, match)
                equipment = _equipment(key, desc)
                fallback = _MAIN.get(key, (f"{EQUIPMENT_LABELS[equipment]} · {floors[floor - 1]['label']}",))[0]
                circuits[key] = {"raw_code": code, "normalized_code": key, "friendly_name": desc or fallback,
                                 "floor_number": floor, "area_id": equipment if equipment != "refrigeracion" and equipment != "bombeo" else "servicios",
                                 "equipment_type": equipment}
    return floors, list(circuits.values())
