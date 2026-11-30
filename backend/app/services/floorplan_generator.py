"""Genera un esquema visual por nivel y almacena el resultado para su reutilización."""

from __future__ import annotations

import io
import logging
from collections import Counter
from collections.abc import Iterator
from html import escape

from PIL import Image

from app.core.config import settings
from app.services.plan_extractor import EQUIPMENT_LABELS, normalize_code
from app.services.storage import storage

logger = logging.getLogger(__name__)
_ROOMS = {
    "climatizacion": ("Climatización", "#DCE8EB"),
    "iluminacion": ("Iluminación", "#F3E8CC"),
    "tableros": ("Tableros principales", "#E1E4EC"),
    "refrigeracion": ("Refrigeración y fuerza", "#E4E9D8"),
    "servicios": ("Servicios y elevación", "#EDE0DC"),
    "operativa": ("Área operativa", "#E9E7DE"),
}
_Rect = tuple[float, float, float, float]


def _sections(circuits: list[dict], floor_number: int) -> Counter:
    return Counter(row["equipment_type"] for row in circuits
                   if row["floor_number"] == floor_number and row["equipment_type"] in EQUIPMENT_LABELS)


def _gemini_image(sections: Counter) -> bytes | None:
    if not settings.GEMINI_API_KEY:
        return None
    # Ningún valor del archivo, catálogo de nombres ni identificador llega al prompt.
    structure = ", ".join(f"{EQUIPMENT_LABELS[k]} ({min(n, 12)} equipos)" for k, n in sorted(sections.items()))
    prompt = (
        "Draw a minimal top-down architectural diagram of a generic retail floor. "
        "Use a white background, crisp light-gray walls, light muted zones and simple equipment symbols. "
        "Do not include text, labels, numbers, measurements, logos, prices or consumption figures. "
        f"Generic equipment zones: {structure or 'open operating area'}. This is a schematic reference."
    )
    try:
        from google import genai
        from google.genai import types

        with genai.Client(api_key=settings.GEMINI_API_KEY, http_options=types.HttpOptions(
            timeout=45_000, retry_options=types.HttpRetryOptions(attempts=1)
        )) as client:
            response = client.models.generate_content(
                model=settings.GEMINI_IMAGE_MODEL, contents=prompt,
                config=types.GenerateContentConfig(response_modalities=["IMAGE"]),
            )
        for part in response.parts or []:
            if part.inline_data and part.inline_data.data:
                with Image.open(io.BytesIO(part.inline_data.data)) as image:
                    if image.width * image.height > 4_000_000:
                        return None
                    png = io.BytesIO()
                    image.convert("RGB").save(png, format="PNG", optimize=True)
                    return png.getvalue()
    except Exception as exc:
        logger.warning("Floorplan image generation fallback (%s): %s", type(exc).__name__, exc, exc_info=True)
    return None


def _category(circuit: dict) -> str:
    code = normalize_code(circuit["raw_code"])
    kind = circuit.get("equipment_type")
    if code in {"tgtr1", "tgtr2", "tgetr1", "tgtr2tfaa", "tfaa"}:
        return "tableros"
    if kind in {"climatizacion", "iluminacion"}:
        return kind
    if kind == "refrigeracion" or code in {"tdfe", "tdffz"} or "fuerza" in normalize_code(circuit["friendly_name"]):
        return "refrigeracion"
    if kind in {"ventilacion", "bombeo", "servicios"}:
        return "servicios"
    return "operativa"


def _partition(weights: list[tuple[str, int]], box: _Rect) -> Iterator[tuple[str, _Rect]]:
    """Reparte el área por peso y reserva espacio para rotular cada recinto."""
    if len(weights) == 1:
        yield weights[0][0], box
        return
    total = sum(weight for _, weight in weights)
    prefix = best = split_at = 0
    for index, (_, weight) in enumerate(weights[:-1], 1):
        prefix += weight
        if not split_at or abs(total - 2 * prefix) < abs(total - 2 * best):
            split_at, best = index, prefix
    x, y, width, height = box
    horizontal = width >= height
    span = width if horizontal else height
    minimum = min(170, span / 2)
    cut = max(minimum, min(span - minimum, span * best / total))
    if horizontal:
        first, second = (x, y, cut, height), (x + cut, y, width - cut, height)
    else:
        first, second = (x, y, width, cut), (x, y + cut, width, height - cut)
    yield from _partition(weights[:split_at], first)
    yield from _partition(weights[split_at:], second)


def _short(value: str, limit: int) -> str:
    value = " ".join("".join(char for char in value if char.isprintable() or char.isspace()).split())
    return value if len(value) <= limit else value[:limit - 1].rstrip() + "…"


def _text(x: float, y: float, label: str, size: int, *, width: float | None = None,
          mono: bool = False, bold: bool = False) -> str:
    family = "monospace" if mono else "sans-serif"
    weight = ' font-weight="700"' if bold else ""
    fit = f' textLength="{width:.1f}" lengthAdjust="spacingAndGlyphs"' if width and len(label) * size * .69 > width else ""
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-family="{family}" font-size="{size}"'
            f'{weight}{fit}>{escape(label)}</text>')


def _room(category: str, box: _Rect, circuits: list[dict]) -> Iterator[str]:
    x, y, width, height = box
    title, color = _ROOMS[category]
    yield (f'<rect x="{x:.1f}" y="{y:.1f}" width="{width:.1f}" height="{height:.1f}" '
           f'fill="{color}" stroke="#324247" stroke-width="4"/>')
    yield _text(x + 14, y + 29, title, 18, width=width - 28, bold=True)
    count = min(4, max(1, int((height - 70) / 24)))
    for index, circuit in enumerate(circuits[:count]):
        top = y + 42 + index * 24
        code = _short(circuit["raw_code"], 20)
        name = _short(circuit["friendly_name"], 18)
        label = f"{code} · {name}" if name and name != code else code
        yield (f'<rect x="{x + 13:.1f}" y="{top:.1f}" width="{width - 26:.1f}" height="20" '
               'rx="3" fill="#F7F6F2" stroke="#A2AAA5"/>')
        yield _text(x + 20, top + 14, label, 13, width=width - 40, mono=True)
    if len(circuits) > count:
        yield _text(x + 16, y + 60 + count * 24, f"+{len(circuits) - count} equipos", 13, bold=True)


def _circulation(multifloor: bool, empty: bool) -> Iterator[str]:
    yield '<path d="M90 504H156 M90 438A66 66 0 0 1 156 504" fill="none" stroke="#324247" stroke-width="2"/>'
    yield _text(114, 537, "Acceso", 17, bold=True)
    if empty:
        yield '<rect x="110" y="151" width="147" height="94" fill="#E1E4EC" stroke="#324247" stroke-width="3"/>'
        yield '<path d="M125 188h38v36h-38z M133 198h22m-22 8h22m-22 8h22" fill="none" stroke="#637075"/>'
        yield _text(120, 174, "Cuarto eléctrico", 15, bold=True)
    if multifloor:
        yield '<rect x="110" y="282" width="147" height="140" fill="#E1E4EC" stroke="#324247" stroke-width="3"/>'
        yield _text(120, 303, "Circulación vertical", 14, width=128, bold=True)
        yield '<path d="M121 313h58v76h-58z M187 313h58v76h-58z M195 323l42 56m0-56-42 56" fill="none" stroke="#324247"/>'
        for step in range(322, 389, 9):
            yield f'<line x1="122" y1="{step}" x2="178" y2="{step}" stroke="#637075"/>'
        yield '<path d="M150 381v-60m-6 7 6-7 6 7" fill="none" stroke="#324247" stroke-width="2"/>'
        yield _text(121, 408, "Escalera", 12)
        yield _text(189, 408, "Ascensor", 12)


def _title_block(label: str, count: int) -> Iterator[str]:
    yield '<rect x="64" y="644" width="1072" height="78" fill="#F7F6F2" stroke="#324247" stroke-width="2"/>'
    yield '<path d="M410 644v78m490-78v78m87-78v78" fill="none" stroke="#687578"/>'
    yield _text(80, 668, "PLANTA COMERCIAL", 13, mono=True)
    yield _text(80, 692, _short(label, 36), 21, width=308, bold=True)
    yield _text(80, 710, f"{count} {'equipo' if count == 1 else 'equipos'}", 13)
    for index, (category, color) in enumerate(_ROOMS.values()):
        x, y = 422 + (index % 3) * 158, 674 + (index // 3) * 25
        yield f'<rect x="{x}" y="{y - 11}" width="13" height="13" fill="{color}" stroke="#687578"/>'
        yield _text(x + 19, y, category, 12, width=133)
    yield _text(937, 665, "N", 15, bold=True)
    yield '<path d="M942 671l-10 27 10-6 10 6z" fill="#324247"/><path d="M942 683v25" stroke="#324247"/>'
    yield '<path d="M1002 683h110m-110-4v8m55-8v8m55-8v8" stroke="#324247"/>'
    yield '<rect x="1002" y="680" width="55" height="6" fill="#324247"/>'
    for x, text in ((999, "0"), (1054, "1"), (1109, "2")):
        yield _text(x, 675, text, 11, mono=True)
    yield _text(1001, 706, "Escala referencial", 12, width=124)


def render_floor_svg(floor: dict, circuits: list[dict], *, multifloor: bool) -> bytes:
    rooms: dict[str, list[dict]] = {}
    for circuit in circuits:
        rooms.setdefault(_category(circuit), []).append(circuit)
    if not rooms:
        rooms["operativa"] = []
    weights = sorted(((room, max(1, len(items))) for room, items in rooms.items()), key=lambda item: (-item[1], item[0]))
    elements = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="760" viewBox="0 0 1200 760" '
        'role="img" aria-label="Plano comercial referencial">',
        '<defs><pattern id="grid" width="24" height="24" patternUnits="userSpaceOnUse">'
        '<path d="M24 0H0V24" fill="none" stroke="#E4E1D9" stroke-width="1"/></pattern></defs>',
        '<rect width="1200" height="760" fill="#F7F6F2"/><rect width="1200" height="760" fill="url(#grid)"/>',
        '<g fill="#28393D">',
        _text(64, 79, "Distribución del piso", 25, bold=True),
        '<path d="M90 100v530m196-530v530m824-530v530m-1040-510h1060m-1060 242h1060m-1060 242h1060" '
        'fill="none" stroke="#9CA5A1" stroke-dasharray="8 5 2 5"/>',
        '<rect x="90" y="120" width="1020" height="484" fill="#EFECE3"/>',
    ]
    for category, box in _partition(weights, (286, 120, 824, 484)):
        equipment = sorted(rooms[category], key=lambda row: (normalize_code(row["raw_code"]), row["friendly_name"]))
        elements.extend(_room(category, box, equipment))
    if not circuits:
        elements.append('<path d="M375 232H1021V531H375Z M450 280h70v170h-70z M590 280h70v170h-70z '
                        'M730 280h70v170h-70z M870 280h70v170h-70z" fill="none" stroke="#A8ABA0" stroke-width="2"/>')
    elements.append('<path d="M90 438V120H1110V604H90V504" stroke="#324247" stroke-width="12" fill="none" stroke-linejoin="miter"/>')
    for x in (90, 286, 1110):
        for y in (120, 362, 604):
            elements.append(f'<rect x="{x - 7}" y="{y - 7}" width="14" height="14" fill="#324247"/>')
    elements.extend(_circulation(multifloor, not circuits))
    elements.extend(_title_block(floor["label"], len(circuits)))
    elements.append("</g></svg>")
    return "".join(elements).encode("utf-8")


def floor_plan_key(owner_id: str, site_id: str, number: int, extension: str = "svg") -> str:
    return f"sites/{owner_id}/{site_id}/floors/floor_{number}.{extension}"


def generate_and_store_floor_plans(owner_id: str, site_id: str, floors: list[dict],
                                   circuits: list[dict]) -> Iterator[dict]:
    for floor in floors:
        number = floor["floor_number"]
        equipment = [row for row in circuits if row["floor_number"] == number]
        png = None if settings.FLOORPLAN_IMAGE_MODE == "svg" else _gemini_image(_sections(equipment, number))
        extension, media_type = ("png", "image/png") if png else ("svg", "image/svg+xml")
        key = floor_plan_key(owner_id, site_id, number, extension)
        content = png or render_floor_svg(floor, equipment, multifloor=len(floors) > 1)
        storage.put_asset(key, content, media_type)
        yield {**floor, "image_storage_path": key}
