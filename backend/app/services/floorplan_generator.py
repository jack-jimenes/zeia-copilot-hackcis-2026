"""Genera un esquema visual por nivel y almacena el resultado para su reutilización."""

from __future__ import annotations

import io
import logging
from collections import Counter
from collections.abc import Iterator
from html import escape

from PIL import Image

from app.core.config import settings
from app.services.plan_extractor import EQUIPMENT_LABELS
from app.services.storage import storage

logger = logging.getLogger(__name__)
_COLORS = ("#e1efe7", "#faf1d9", "#e8eef7", "#eee7f1", "#e2eef1", "#f1e8e2")
_ICONS = {
    "climatizacion": '<path d="M-12 0h24M0-12v24m-8-8 16 16M8-8-8 8"/>',
    "iluminacion": '<circle r="7"/><path d="M0-16v4M0 12v4m-16-16h4m24 0h4m-24-8-3-3m19 19 3 3m0-22-3 3m-16 16-3 3"/>',
    "refrigeracion": '<rect x="-9" y="-12" width="18" height="24" rx="2"/><path d="M-9-2H9m-5-6v3m0 7v3"/>',
    "ventilacion": '<circle r="13"/><circle r="3"/><path d="M0-3Q1-14 7-8Q12-3 3 0M3 1Q13 6 5 10Q0 14-1 3M-3 1Q-13 6-11-2Q-8-9-2-3"/>',
    "bombeo": '<path d="M0-13C-8-3-11 0-11 4a11 9 0 0 0 22 0C11 0 8-3 0-13Z"/>',
    "servicios": '<path d="M2-13-9 2h8l-1 11L9-2H1Z"/>',
}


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


def _svg(sections: Counter) -> bytes:
    zones = sorted(sections) or ["servicios"]
    columns = min(3, len(zones))
    rows = (len(zones) + columns - 1) // columns
    width, height = 720 // columns, 340 // rows
    elements = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 460" role="img" aria-label="Esquema de zonas del piso">',
                '<rect width="800" height="460" rx="16" fill="#fff"/>',
                '<path d="M40 36H760V376H440M360 376H40Z" fill="#f8faf9" stroke="#bfcac4" stroke-width="7"/>']
    for index, zone in enumerate(zones):
        x, y = 40 + index % columns * width, 36 + index // columns * height
        cx, cy = x + width // 2, y + height // 2
        label = EQUIPMENT_LABELS[zone] if sections else "Zona operativa"
        elements.extend([
            f'<rect x="{x + 6}" y="{y + 6}" width="{width - 12}" height="{height - 12}" rx="6" fill="{_COLORS[index]}" stroke="#c8d3cc" stroke-width="2"/>',
            f'<g transform="translate({cx} {cy - 12})" fill="none" stroke="#264936" stroke-width="2" stroke-linecap="round">{_ICONS[zone]}</g>',
            f'<text x="{cx}" y="{cy + 26}" text-anchor="middle" font-family="sans-serif" font-size="16" fill="#34493e">{escape(label)}</text>',
        ])
    elements.extend(['<path d="M360 376v50a80 80 0 0 1 80-50" fill="none" stroke="#adbeb3" stroke-width="2"/>', '</svg>'])
    return "".join(elements).encode()


def generate_and_store_floor_plans(owner_id: str, site_id: str, floors: list[dict],
                                   circuits: list[dict]) -> Iterator[dict]:
    for floor in floors:
        number = floor["floor_number"]
        sections = _sections(circuits, number)
        png = _gemini_image(sections)
        extension, media_type = ("png", "image/png") if png else ("svg", "image/svg+xml")
        key = f"sites/{owner_id}/{site_id}/floors/floor_{number}.{extension}"
        storage.put_asset(key, png if png else _svg(sections), media_type)
        yield {**floor, "image_storage_path": key}
