"""Extrae niveles y referencias eléctricas de planos sin enviar el documento fuera del servidor."""

from __future__ import annotations

import io
import logging
import re
import unicodedata
from collections.abc import Generator

import pypdfium2
import pdfplumber
import pytesseract
from pdfplumber.utils import extract_text
from PIL import Image, ImageOps

from app.services.pdf_ingest import PDFIUM_LOCK, validate_document

logger = logging.getLogger(__name__)
MAX_FLOORS = 8
_DPI = 270
_QUADRANTS = ((0, 0, .54, .54), (.46, 0, 1, .54), (0, .46, .54, 1), (.46, .46, 1, 1))
EQUIPMENT_LABELS = {
    "climatizacion": "Climatización", "iluminacion": "Iluminación", "refrigeracion": "Refrigeración",
    "ventilacion": "Ventilación", "bombeo": "Bombeo", "servicios": "Servicios generales",
}
_MAIN = {"tgtr1": ("Iluminación general", "iluminacion"),
         "tgtr2": ("Climatización y Fuerza", "climatizacion"),
         "tgetr1": ("Servicios y fuerza general", "servicios")}
_HVAC_METERS = {"tgtr2", "chiller1", "chiller2", "tfaa1", "tfbahp", "tfbahs", "tfumas1", "tfumas2", "tfvm"}
_METER_ALIASES = {"tfaa": "tgtr2", "tgtr2tfaa": "tgtr2", "chill1": "chiller1", "chill2": "chiller2",
                  "subtdtgtr2tfaa1": "tfaa1"}
_ROMAN = {key: i for i, key in enumerate(("i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x"), 1)}
_ORDINAL = {word: number for number, word in enumerate(("primer", "segundo", "tercer", "cuarto"), 1)}
_LEVEL = re.compile(
    r"\b(?:(?P<basement>sotano|subsuelo)(?:\s*(?P<sub>[0-9]+))?|(?P<roof>azotea|cubierta)|"
    r"(?P<ground>planta\s+baja)|(?P<ordinal>primer|segundo|tercer|cuarto)\s+piso|"
    r"(?:piso|planta|nivel)\s*[-:°º]?\s*(?P<num>[0-9]+|viii|vii|vi|iv|iii|ii|ix|x|v|i))\b"
)
_CODE = re.compile(
    r"(?<![\w-])(?:(?:TG\s*E?|TTA)\s*[-–]?\s*TR\s*[-–]?\s*\d{1,2}|"
    r"T[DGF](?:[FG])?\s*[-–]\s*[A-Z]{1,6}\s*\d{0,3}|"
    r"(?:CIRCUITO|CIRC|CIR|CKT|MEDIDOR)\s*[-:# ]\s*[A-Z]{0,4}\d{1,4}|"
    r"C\s*[-–]\s*\d{1,4}|(?:CHILL(?:ER)?|EXTRACTOR|BOMBA|COMPRESOR)\s*[-–]?\s*\d{1,3})(?![\w-])", re.I,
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


def electrical_meter_code(value: str) -> str:
    code = normalize_code(value)
    return _METER_ALIASES.get(code, code)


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
        elif found["ordinal"]:
            n = _ORDINAL[found["ordinal"]]
            levels.append((n, f"Piso {n}"))
        elif number:
            n = int(number) if number.isdigit() else _ROMAN[number]
            if 0 < n < 1000:
                levels.append((n, f"Piso {n}"))
    return levels


def _pdf_text(data: bytes) -> tuple[list[list[str]], list[int]]:
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        pages = []
        empty = []
        for index, page in enumerate(pdf.pages):
            chars = page.chars
            if not chars:
                empty.append(index)
            text = extract_text([char for char in chars if char["upright"]]).splitlines()
            for sign in (1, -1):
                rotated = []
                for char in chars:
                    if char["upright"] or sign * char["matrix"][1] <= 0:
                        continue
                    x0, x1 = (char["y0"], char["y1"]) if sign > 0 else (char["top"], char["bottom"])
                    top, bottom = char["x0"], char["x1"]
                    rotated.append({**char, "upright": True, "x0": x0, "x1": x1, "top": top, "bottom": bottom,
                                    "doctop": top, "width": x1 - x0, "height": bottom - top})
                text.extend(extract_text(rotated).splitlines())
            pages.append(text)
        return pages, empty


def _pdf_tiles(data: bytes, indices: list[int]) -> Generator[tuple[int, Image.Image], None, None]:
    with PDFIUM_LOCK:
        pdf = pypdfium2.PdfDocument(data)
    try:
        for index in indices:
            with PDFIUM_LOCK:
                page = pdf[index]
                width, height = page.get_size()
            try:
                for left, top, right, bottom in _QUADRANTS:
                    with PDFIUM_LOCK:
                        bitmap = page.render(scale=_DPI / 72, grayscale=True,
                                             crop=(left * width, (1 - bottom) * height,
                                                   (1 - right) * width, top * height))
                        try:
                            tile = bitmap.to_pil().copy()
                        finally:
                            bitmap.close()
                    yield index, tile
            finally:
                with PDFIUM_LOCK:
                    page.close()
    finally:
        with PDFIUM_LOCK:
            pdf.close()


def _image_tiles(data: bytes) -> Generator[tuple[int, Image.Image], None, None]:
    with Image.open(io.BytesIO(data)) as source:
        upright = ImageOps.exif_transpose(source)
        rgba = upright.convert("RGBA")
        image = Image.new("L", rgba.size, "white")
        image.paste(rgba.convert("L"), mask=rgba.getchannel("A"))
        for left, top, right, bottom in _QUADRANTS:
            yield 0, image.crop((round(left * image.width), round(top * image.height),
                                 round(right * image.width), round(bottom * image.height)))


def _local_ocr(tiles: Generator[tuple[int, Image.Image], None, None], pages: list[list[str]]) -> list[list[str]]:
    regions = []
    try:
        for index, tile in tiles:
            low, high = tile.getextrema()
            if low == high:
                continue
            embedded_levels = {label for line in pages[index] for _, label in _levels(line)} if pages else set()
            for rotation in (None, Image.Transpose.ROTATE_90, Image.Transpose.ROTATE_270):
                upright = tile if rotation is None else tile.transpose(rotation)
                try:
                    lines = pytesseract.image_to_string(upright, lang="spa+eng", config=f"--psm 11 --dpi {_DPI}",
                                                        timeout=8).splitlines()
                except (pytesseract.TesseractNotFoundError, pytesseract.TesseractError):
                    raise
                except RuntimeError:
                    continue
                if not any(_levels(line) or _CODE.search(line) for line in lines):
                    continue
                if len(embedded_levels) == 1 and not any(_levels(line) for line in lines):
                    lines.insert(0, next(iter(embedded_levels)))
                regions.append(lines)
    except (pytesseract.TesseractNotFoundError, pytesseract.TesseractError, pypdfium2.PdfiumError, OSError) as exc:
        logger.warning("OCR local del plano incompleto (%s)", type(exc).__name__)
    finally:
        tiles.close()
    return regions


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
    if code in _HVAC_METERS:
        return "climatizacion"
    area = next((label for label, pattern in _CLASSIFIERS if re.search(pattern, _plain(description))), None)
    if area:
        return area
    if code in _MAIN:
        return _MAIN[code][1]
    if re.match(r"tda\d", code):
        return "iluminacion"
    return next((label for label, pattern in _CLASSIFIERS if re.search(pattern, code)), "servicios")


def _parse_structure(pages: list[list[str]]) -> tuple[list[dict], list[dict]]:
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
                key = electrical_meter_code(code)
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


def extract_plan_structure(plan_bytes: bytes | None, filename: str | None) -> tuple[list[dict], list[dict]]:
    if not plan_bytes or not filename:
        return _parse_structure([])
    ext, _ = validate_document(filename, plan_bytes)
    if ext != ".pdf":
        return _parse_structure(_local_ocr(_image_tiles(plan_bytes), []))
    try:
        pages, empty = _pdf_text(plan_bytes)
        if not pages:
            raise ValueError("PDF sin páginas")
    except Exception as exc:
        raise ValueError("No se pudo abrir el plano. Verifica que el PDF sea válido.") from exc
    floors, circuits = _parse_structure(pages)
    scan = list(range(len(pages))) if len(circuits) < 3 else empty
    if scan:
        regions = _local_ocr(_pdf_tiles(plan_bytes, scan), pages)
        if regions:
            return _parse_structure(pages + regions)
    return floors, circuits
