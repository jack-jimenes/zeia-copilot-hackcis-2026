"""Identifica los usos y ubicaciones que el dibujo declara con texto."""

from __future__ import annotations

import re
from collections import Counter, defaultdict

from app.services.plan_extractor import _plain, normalize_code

_NUM = r"\d{1,2}(?:\s*(?:er[oa]?|do|to|vo|no|mo|[°ºª])\.?)?|primer[oa]?|segund[oa]|tercer[oa]?|cuart[oa]|quint[oa]|sext[oa]"
_NUMBER_WORDS = {"primer": 1, "primero": 1, "primera": 1, "segundo": 2, "segunda": 2, "tercer": 3,
                 "tercero": 3, "tercera": 3, "cuarto": 4, "cuarta": 4, "quinto": 5, "quinta": 5,
                 "sexto": 6, "sexta": 6}
_FLOOR_BEFORE = re.compile(rf"\b(?P<levels>(?:{_NUM})(?:(?:\s*,\s*|\s+y\s+)(?:{_NUM}))*)\s+(?:piso|nivel)\b")
_FLOOR_AFTER = re.compile(rf"\b(?:piso|planta|nivel)\s*(?:n[°º]\s*)?(?P<level>{_NUM})\b")
_BASEMENT = re.compile(r"\b(?:sotano|subsuelo)\s*(\d{1,2})?\b")
_ROOMS = (
    (r"hall\s+(?:de\s+)?ascensores", "Hall de ascensores"),
    (r"sala\s+de\s+maquinas", "Sala de máquinas"),
    (r"sala\s+(?:de\s+)?ventas", "Sala de ventas"),
    (r"cuarto\s+(?:de\s+)?limpieza", "Cuarto de limpieza"),
    (r"(?:cuarto|sala)\s+electric[oa]", "Cuarto eléctrico"),
    (r"sala\s+(?:de\s+)?reuniones", "Sala de reuniones"),
    (r"\bbano[s]?\b|s\s*s\s*[.\-]*\s*h\s*h\b|servicios higienicos", "Baños"),
    (r"\bcocina\b", "Cocina"), (r"\bcomedor\b", "Comedor"), (r"\boficinas?\b", "Oficinas"),
    (r"\balmacen\b|\bbodega\b", "Almacén"), (r"\bpasillos?\b", "Pasillo"),
    (r"\brecepcion\b", "Recepción"), (r"\btrastienda\b", "Trastienda"),
)
_EQUIPMENT = (
    (r"\brack\s+de\s+comunicaciones\b", "Rack de comunicaciones", "servicios"),
    (r"\bsecamanos\b", "Secamanos", "servicios"),
    (r"\bcontador\s+(?:de\s+)?personas\b", "Contador de personas", "servicios"),
    (r"\b(?:refrigerador\w*|refrigeracion|congelador\w*|nevera\w*|camara\s+de\s+frio)\b", "Refrigeración", "refrigeracion"),
    (r"\b(?:fan\s*coil|aire\s+acondicionado|chiller\w*|climatizacion|hvac)\b|\baa-\d", "Aire acondicionado", "climatizacion"),
    (r"\b(?:luz|luces|alumbrado|iluminacion)\s+(?:de\s+)?emergencia\b", "Iluminación de emergencia", "iluminacion"),
    (r"\b(?:alumbrado|iluminacion|luminarias?|luces)\b", "Iluminación", "iluminacion"),
    (r"\b(?:bombas?|bombeo)\b", "Bombas", "bombeo"),
    (r"\b(?:ventilacion|extractores?)\b", "Ventilación", "ventilacion"),
    (r"\b(?:tomas?|tms|tomacorrientes?)\b", "Tomacorrientes", "tomas"),
    (r"\bescalera\s+(?:electrica|mecanica)\b", "Escalera mecánica", "servicios"),
    (r"\bletrero\s+luminoso\b", "Letrero luminoso", "iluminacion"),
    (r"\bpuerta\s+enrollable\b", "Puerta enrollable", "servicios"),
)


def _floor_numbers(text: str) -> set[int]:
    def number(token):
        digits = re.match(r"\d+", token)
        return int(digits[0]) if digits else _NUMBER_WORDS[token]

    floors = {number(match["level"]) for match in _FLOOR_AFTER.finditer(text)}
    for match in _FLOOR_BEFORE.finditer(text):
        floors.update(number(token) for token in re.findall(_NUM, match["levels"]))
    floors.update(-int(match[1] or 1) for match in _BASEMENT.finditer(text))
    if re.search(r"\bplanta baja\b", text):
        floors.add(0)
    if re.search(r"\bazotea\b", text):
        floors.add(100)
    return floors


def _floor_name(floor: int) -> str:
    if floor == 100:
        return "Azotea"
    if floor == 0:
        return "Planta baja"
    return ("Sótano" if floor == -1 else f"Sótano {-floor}") if floor < 0 else f"Piso {floor}"


def _room(text: str) -> str | None:
    matches = [name for pattern, name in _ROOMS if re.search(pattern, text)]
    if len(matches) != 1:
        return None
    if matches[0] == "Baños":
        group = re.search(r"\b(mujeres|hombres)\b", text)
        return f"Baños de {group[1]}" if group else "Baños"
    return matches[0]


def collect_inventory(cells, board_descriptions, outlets) -> list[dict]:
    """Conserva las ubicaciones explícitas. Una salida que abarca varias zonas no recibe un costo individual."""
    board_codes = defaultdict(set)
    for board, description in board_descriptions:
        board_codes[description].add(board.code)
    meter_codes = defaultdict(set)
    for outlet in outlets:
        if meter := outlet.get("meter_code"):
            for evidence in outlet["evidence"][1:]:
                meter_codes[evidence["layout"], evidence["handle"], evidence["text"]].add(meter)
    inventory = {}
    for label in cells:
        text = _plain(label.text)
        floors = _floor_numbers(text)
        if not floors:
            continue
        match = next(((name, kind) for pattern, name, kind in _EQUIPMENT if re.search(pattern, text)), None)
        if not match:
            continue
        name, kind = match
        room = _room(text) if len(floors) == 1 else None
        matched_boards = board_codes[label]
        board_code = next(iter(matched_boards)) if len(matched_boards) == 1 else None
        linked = meter_codes[label.layout, label.handle, label.text]
        meter = None
        if len(floors) == 1:
            if board_code:
                meter = normalize_code(board_code)
            elif len(linked) == 1:
                meter = next(iter(linked))
        circuit = board_code or (label.code if label.kind == "outlet" else None)
        for floor in floors:
            key = (floor, room, name, meter)
            if key in inventory:
                continue
            inventory[key] = {"id": f"{label.id}:{floor}", "floor": floor, "floor_name": _floor_name(floor),
                              "room": room, "name": name, "kind": kind, "circuit": circuit,
                              "meter_code": meter, "source": label.text}
    uses = Counter(row["meter_code"] for row in inventory.values() if row["meter_code"])
    for row in inventory.values():
        if uses[row["meter_code"]] > 1:
            row["meter_code"] = None
    return sorted(inventory.values(), key=lambda row: (row["floor"], row["room"] or "~", row["name"]))
