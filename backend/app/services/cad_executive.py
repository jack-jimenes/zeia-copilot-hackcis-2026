"""Construye el mapa para gerencia a partir de evidencia local del plano."""

from __future__ import annotations

import re
from collections import Counter, defaultdict, deque
from copy import deepcopy

from app.services.cad_extraction import column_index, is_note, nearest_panel, scoped_columns, stable_id, vertical_columns
from app.services.cad_inventory import _NUM, _floor_name, _floor_numbers, _room
from app.services.plan_extractor import _HVAC_METERS, _plain, electrical_meter_code, normalize_code

UNKNOWN_FLOOR = "sin-piso"

CATEGORIES = (
    ("reserva", "Reserva", r"\breserva\b|\blibre\b"),
    ("emergencia", "Iluminación de emergencia", r"(?:alumbrado|ilumina\w*|luces?).*emergencia|emergencia.*(?:alumbrado|ilumina\w*|luces?)"),
    ("climatizacion", "Climatización", r"climati|chiller|fan\s*coil|aire acondicionado|\baacc\b|\baa-\d|\buma-\d|ventila|refrig|congel|extractor"),
    ("seguridad", "Seguridad y comunicaciones", r"\brack\b|comunicaciones|servidor|cctv|seguridad|alarma|antihurto|red de datos|ups\b"),
    ("iluminacion", "Iluminación", r"alumbrado|ilumina\w*|\bluces?\b|\bletrero\b"),
    ("fuerza", "Fuerza y bombas", r"\bbomb\w*|\bfuerza\b|ascensor|escalera (?:mecanica|electrica)|secamanos|motor|cargador|resistencia"),
    ("tomas", "Tomacorrientes y oficinas", r"\btomas?\b|tomacorriente|oficinas?|rack"),
)
CATEGORY_NAMES = {key: name for key, name, _ in CATEGORIES}
_FLOOR_TITLE = re.compile(rf"^(?:(?:{_NUM})\s+(?:piso|nivel)|(?:piso|nivel|planta|sotano|subsuelo)\s*\d{{0,2}}|"
                          rf"planta baja)(?:\s*[-–:]?\s*(?:tienda|estacionamientos))?$")
_AACC_ROOM = re.compile(r"^cuarto\s+(?:de\s+)?(?:aacc|a\.?a\.?|aire acondicionado)$")
_ASCENSOR_ROOM = re.compile(rf"^cuarto\s+(?:de\s+)?ascensores(?:\s+(?:{_NUM})\s+piso)?$")
_ROOF = re.compile(rf"^azotea(?:\s+(?:{_NUM})\s+piso)?$")
_MONTANTE = re.compile(r"\bmontantes?\b|\bdiagrama vertical\b")
_MONTANTE_EQUIPMENT = re.compile(r"AA\d*-\d+[A-Z]?", re.I)
_BATHROOM_LEVEL = re.compile(rf"\b({_NUM})\s+s\s*s[.\s]*h\s*h\b")


def classify(text: str) -> str | None:
    folded = _plain(text)
    return next((key for key, _, pattern in CATEGORIES if re.search(pattern, folded)), None)


def _title(name: str, category: str | None) -> str:
    plain = _plain(name.strip())
    if category == "seguridad" and "rack" in plain:
        return "Energía para servidores y comunicaciones"
    if re.search(r"contador\s+(?:de\s+)?personas", plain):
        return "Energía para el contador de personas"
    for prefix, title in (("letrero", "Letrero luminoso"), ("secamanos", "Secamanos"),
                          ("punto fuerza", "Punto de fuerza")):
        if plain.startswith(prefix):
            return title
    if category == "tomas" and (room := _room(plain)):
        return f"Tomas para {room.lower()}"
    if category and re.search(r"[:;]", name):
        return CATEGORY_NAMES[category]
    if name and name.upper() != name:
        return name.strip()
    return CATEGORY_NAMES.get(category, name or "Distribución a un tablero")


def _floor(floors: dict, id: str, name: str, order: int) -> dict:
    return floors.setdefault(id, {"id": id, "nombre": name, "orden": order, "tableros": [], "areas": []})


def _register_number(floors: dict, number: int) -> dict:
    return _floor(floors, f"nivel:{number}", _floor_name(number), number)


def _review(identity, text, x, y, reason, *, board_id=None, code=None):
    return {"id": stable_id("review", identity), "texto": text[:240], "coordenadas": {"x": x, "y": y},
            "motivo": reason, "tablero_id": board_id, "codigo": code, "categoria": classify(text)}


def _register_levels(floors, board_floors, layout_index, boards, pattern):
    """Encuentra el eje de niveles del montante aunque DBSCAN separe sus filas."""
    for _, rows in layout_index.values():
        flat = [(row, _plain(row.text).strip(" .:-")) for row in rows
                if row.rotation is not None and abs((row.rotation + 90) % 180 - 90) < 10]
        ordinary = [(row, next(iter(levels)), text) for row, text in flat if _FLOOR_TITLE.fullmatch(text)
                    and len(levels := _floor_numbers(text)) == 1]
        special = [(row, text) for row, text in flat if any(regex.fullmatch(text) for regex in
                   (_ROOF, _ASCENSOR_ROOM, _AACC_ROOM))]
        montantes = [row for row, text in flat if _MONTANTE.search(text)]
        declarations = [(row, _floor_numbers(text)) for row, text in flat if text.startswith("tablero ")]
        parking = [row for row, text in flat if text == "estacionamientos"]
        attached = set()
        levels = []
        for mark, text in special:
            unit = mark.height or 1
            subtitles = [(row, number) for row, number, _ in ordinary if row.layer == mark.layer
                         and abs(row.x - mark.x) <= unit * 2 and 0 < mark.y - row.y <= unit * 6]
            numbers = _floor_numbers(text)
            if len(subtitles) == 1:
                subtitle, number = subtitles[0]
                attached.add(subtitle.id)
                numbers.add(number)
            if _ROOF.fullmatch(text):
                floor = _register_number(floors, 100)
                if numbers - {100}:
                    floor["detalle"] = f"Piso {min(numbers - {100})}"
            elif _AACC_ROOM.fullmatch(text):
                floor = _floor(floors, "zona:aacc", "Cuarto de aire acondicionado", 90)
            elif len(numbers) == 1:
                floor = _register_number(floors, next(iter(numbers)))
                floor["detalle"] = "Cuarto de ascensores"
            else:
                continue
            levels.append((mark, floor["id"], False))
        ruler = []
        for mark, number, text in ordinary:
            if mark.id in attached:
                continue
            unit = mark.height or 1
            floor = _register_number(floors, number)
            if "estacionamientos" in text or any(row.layer == mark.layer and abs(row.x - mark.x) <= unit * 2
                                                 and 0 < mark.y - row.y <= unit * 4 for row in parking):
                floor["detalle"] = "Estacionamientos"
            aligned = {other_number for row, other_number, _ in ordinary if row.layer == mark.layer
                       and abs(row.x - mark.x) <= unit * 3 and abs(row.y - mark.y) <= unit * 130}
            on_ruler = len(aligned) >= 3
            if on_ruler:
                ruler.append(mark)
            levels.append((mark, floor["id"], on_ruler))
        bands = [(mark, floor) for mark, floor, on_ruler in levels if on_ruler or any(
            abs(title.x - mark.x) <= (mark.height or 1) * 130 and abs(title.y - mark.y) <= (mark.height or 1) * 130
            for title in montantes
        ) or not _FLOOR_TITLE.fullmatch(_plain(mark.text).strip(" .:-")) and any(
            abs(anchor.x - mark.x) <= (mark.height or 1) * 130 and abs(anchor.y - mark.y) <= (mark.height or 1) * 35
            for anchor in ruler
        )]
        for row, _ in flat:
            match = pattern.match(row.text.strip())
            equipment = _MONTANTE_EQUIPMENT.fullmatch(row.text.strip())
            if not match and not equipment:
                continue
            code = normalize_code((match or equipment)[0])
            unit = row.height or 1
            candidates = {f"nivel:{number}" for mark, numbers in declarations if abs(mark.x - row.x) <= unit * 2.5
                          and 0 < row.y - mark.y <= unit * 4 for number in numbers}
            ranked = sorted((abs(row.y - mark.y) + abs(row.x - mark.x) / 25, floor) for mark, floor in bands
                            if abs(row.x - mark.x) <= (mark.height or 1) * 130
                            and abs(row.y - mark.y) <= (mark.height or 1) * 5)
            if ranked and not any(other != ranked[0][1] and score - ranked[0][0] < unit * .5 for score, other in ranked[1:]):
                candidates.add(ranked[0][1])
            if len(candidates) != 1:
                continue
            board = boards.setdefault(code, {"id": stable_id("board", code), "codigo": (match or equipment)[0],
                                             "nombre": "Aire acondicionado" if equipment else "Tablero"})
            for floor in candidates:
                if floor.startswith("nivel:"):
                    _register_number(floors, int(floor.split(":")[1]))
                board_floors[board["id"]].add(floor)


def _metrics(document):
    routes = document["conexiones_identificadas"]
    pending = sum(not row.get("asignacion") for row in document["por_revisar"])
    total = len(routes) + pending
    reserved = sum(row["categoria"] == "reserva" for row in routes)
    counts = document["metricas_auditoria"]
    counts.update(
        circuitos_activos=len(routes) - reserved, circuitos_reserva=reserved + counts.get("reservas_sin_tablero", 0),
        conexiones=len(routes),
        por_revisar=pending, revisados=len(document["por_revisar"]) - pending,
        porcentaje_identificadas=round(100 * len(routes) / total, 1) if total else None,
        porcentaje_por_revisar=round(100 * pending / total, 1) if total else None,
    )
    document["resumen_gerencial"]["descripcion"] = (
        f"Se identificaron {len(routes)} conexiones y quedan {pending} elementos por revisar."
    )


def build_executive(topology, rows, islands, board_pattern, frames):
    rows = [row for row in rows if not is_note(row.text)]
    floors, canonical, board_by_id, board_floors = {}, {}, {}, defaultdict(set)
    for board in topology["boards"]:
        code = normalize_code(board["code"])
        canonical.setdefault(code, {"id": stable_id("board", code), "codigo": board["code"],
                                    "nombre": board.get("use") or "Tablero"})
        board_by_id[board["id"]] = canonical[code]
    for row in rows:
        if row.definition:
            continue
        if match := board_pattern.match(row.text.strip()):
            code = normalize_code(match[0])
            canonical.setdefault(code, {"id": stable_id("board", code), "codigo": match[0], "nombre": "Tablero"})
    layout_index = column_index(rows)
    headings = {
        space: [(row, row.x, row.y, row.height or 1) for row in group
                if row.rotation is not None and abs((row.rotation + 90) % 180 - 90) < 10
                and board_pattern.match(row.text.strip())]
        for space, (_, group) in layout_index.items()
    }
    _register_levels(floors, board_floors, layout_index, canonical, board_pattern)
    hvac_floor = next((key for key in ("zona:aacc", "nivel:100") if key in floors), None)
    for code, board in canonical.items():
        meter = electrical_meter_code(code)
        if meter in _HVAC_METERS or meter in {"tgtr1", "tgetr1", "tdfe", "ttatr1"} or re.fullmatch(r"tda[1-4]", meter):
            board["meter_code"] = meter
        if meter in _HVAC_METERS and hvac_floor:
            board_floors[board["id"]].add(hvac_floor)

    area_sources = defaultdict(set)
    area_floors = {}
    declared_board_floors = defaultdict(set)
    for item in topology["inventory"]:
        floor = _register_number(floors, item["floor"])
        category = classify(item["source"]) or classify(item["name"])
        area = {"id": item["id"], "nombre": item["name"], "ambiente": item["room"], "categoria": category,
                "meter_code": item["meter_code"], "manual": False}
        floor["areas"].append(area)
        area_floors[area["id"]] = floor["id"]
        area_sources[normalize_code(item["source"])].add(area["id"])
        if item.get("circuit"):
            code = normalize_code(item["circuit"])
            area_sources[code].add(area["id"])
            if code in canonical:
                declared_board_floors[canonical[code]["id"]].add(floor["id"])
    for board, levels in declared_board_floors.items():
        if len(levels) == 1 or board not in board_floors:
            if hvac_floor in board_floors[board]:
                levels.add(hvac_floor)
            board_floors[board] = levels

    for meter in ("tdfe", "ttatr1"):
        if (board := canonical.get(meter)) and not board_floors.get(board["id"]):
            board_floors[board["id"]].add(UNKNOWN_FLOOR)
            _floor(floors, UNKNOWN_FLOOR, "Piso por confirmar", 999)

    connections, pending, captured = {}, {}, set()
    route_names, pending_labels = {}, {}

    def add_connection(identity, board, code, name, category, evidence, meter, downstream=None, technical=None,
                       coordinates=(None, None), capacity=None, inferred=False):
        if is_note(name):
            return False
        display_code = normalize_code(code).removeprefix("linea")
        display_code = display_code[1:] if re.fullmatch(r"c\d+[a-z]?", display_code) else display_code
        route_key = (board["id"], identity if inferred and not display_code else display_code.lstrip("0") or display_code)
        areas = set()
        for ref in evidence:
            areas.update(area_sources[normalize_code(ref)])
        if downstream:
            areas.update(area_sources[normalize_code(downstream["codigo"])])
        existing = connections.get(route_key)
        if existing:
            same_target = existing["tablero_destino_id"] == (downstream["id"] if downstream else None)
            if capacity and same_target:
                existing.setdefault("capacidad_plano", capacity)
            if existing["categoria"] and category and existing["categoria"] != category and category != "reserva":
                item = _review(identity, name, *coordinates, "Hay dos descripciones distintas para la misma línea.",
                               board_id=board["id"], code=code)
                pending[item["id"]] = item
            return False
        connections[route_key] = {
            "id": identity, "tablero_id": board["id"], "codigo": code or "Línea por confirmar", "nombre": _title(name, category),
            "categoria": category, "areas_ids": sorted(areas), "meter_code": meter,
            "tablero_destino_id": downstream["id"] if downstream else None,
            "datos_tecnicos": technical,
            **({"status": "label", "confidence": "medium"} if inferred else {}),
            **({"capacidad_plano": capacity} if capacity else {}),
        }
        route_names[identity] = name
        return True

    downstream_codes = Counter(normalize_code(board_by_id[outlet["downstream_board_id"]]["codigo"])
                               for outlet in topology["outlets"] if outlet["downstream_board_id"] in board_by_id)
    for outlet in topology["outlets"]:
        evidence = outlet["evidence"]
        ref = evidence[1] if len(evidence) > 1 and outlet["board_id"] else evidence[0]
        board = board_by_id.get(outlet["board_id"])
        target = board_by_id.get(outlet["downstream_board_id"])
        name = outlet["load"] or (target["codigo"] if target else "")
        if is_note(name) or is_note(ref["text"]):
            continue
        category = classify(name)
        if board and outlet["status"] != "pending":
            meter = outlet.get("meter_code")
            load_meter = electrical_meter_code(name)
            if load_meter in _HVAC_METERS and load_meter != "tgtr2":
                meter = load_meter
                if meter in {"chiller1", "chiller2"}:
                    name = f"Enfriadora {meter[-1]}"
            if not meter and target:
                target_code = normalize_code(target["codigo"])
                if downstream_codes[target_code] == 1:
                    meter = target_code
            if meter in _HVAC_METERS and category is None:
                category = "climatizacion"
            route_refs = [item["text"] for item in evidence[1:]]
            add_connection(outlet["id"], board, outlet["code"], name, category, route_refs, meter, target,
                           coordinates=(ref["x"], ref["y"]), capacity=outlet.get("capacidad_plano"),
                           inferred=outlet.get("confidence") == "medium")
            captured.update((item["layout"], item["handle"], normalize_code(item["text"])) for item in evidence)
        elif classify(ref["text"]) != "reserva" and category != "reserva":
            item = _review(outlet["id"], ref["text"], ref["x"], ref["y"],
                           "El plano no identifica con claridad el tablero o destino de esta línea.",
                           board_id=board["id"] if board else None, code=outlet["code"])
            pending[item["id"]] = item
            key = (ref["layout"], ref["handle"], normalize_code(ref["text"]))
            pending_labels[key] = item["id"]
            captured.add(key)

    board_codes = {key: board["codigo"] for key, board in canonical.items()}
    def label_key(row):
        return (row.space, row.inserted_through[0].split(":")[0] if row.inserted_through else row.handle,
                normalize_code(row.text))

    def register_column(load, code, number, column, reason=None):
        key = label_key(load)
        if key in captured or is_note(load.text):
            return
        category = classify(load.text)
        if reason:
            if category != "reserva":
                heading = nearest_panel(load.x, load.y, headings.get(load.space, ()), frames.get(load.space, ()))
                if heading:
                    board = canonical[normalize_code(board_pattern.match(heading.text.strip())[0])]
                    add_connection(load.id, board, "", load.text, category, [load.text], None,
                                   coordinates=(load.x, load.y), inferred=True,
                                   technical={"tablero": {"texto": heading.text, "id_evidencia": heading.id}})
                else:
                    item = _review(load.id, load.text, load.x, load.y, reason, code=f"C-{number}" if number else None)
                    pending[item["id"]] = item
                captured.add(key)
            return
        board = canonical[normalize_code(code)]
        details = {part: {"texto": marker.text, "id_evidencia": marker.id} for part, marker in column.items()}
        tag = column.get("numero")
        if tag and (pending_id := pending_labels.get(label_key(tag))):
            pending.pop(pending_id, None)
        circuit_code = number if number.startswith("C") else f"C-{number}"
        added = add_connection(load.id, board, circuit_code, load.text, category,
                               [load.text], None, technical=details,
                               coordinates=(load.x, load.y))
        if added or category != "reserva":
            captured.add(key)

    for load, code, number, column in scoped_columns(layout_index, frames, board_pattern, classify, board_codes):
        register_column(load, code, number, column)
    for island in islands:
        for column in vertical_columns(island, board_pattern, classify, layout_index, board_codes):
            register_column(*column)

    unlocated_reserves = set()
    for row in rows:
        category = classify(row.text)
        if row.definition or not category or board_pattern.match(row.text.strip()):
            continue
        if label_key(row) in captured:
            continue
        if category == "reserva":
            if re.match(r"^(?:reserva|libre)\b", _plain(row.text)) and row.x is not None and row.y is not None:
                unlocated_reserves.add((row.space, round(row.x, 3), round(row.y, 3)))
            continue
        if normalize_code(row.text) in area_sources:
            continue
        # Una anotación de diseño sin referencia de carga queda íntegra en el archivo de evidencia.
        if re.search(r"^(?:tomas?\b|alumbrado\b|iluminacion\b|luces?\b|bombas?\b|fan\s*coil\b|chiller|aacc\b|ventilacion\b)", _plain(row.text)):
            item = _review(row.id, row.text, row.x, row.y, "El rótulo no tiene una conexión o ubicación verificable.")
            pending[item["id"]] = item

    by_board = defaultdict(list)
    derived_areas = {}
    for route in connections.values():
        by_board[route["tablero_id"]].append(route)
        category = route["categoria"]
        location = board_floors.get(route["tablero_id"], set())
        if hvac_floor and route["meter_code"] in _HVAC_METERS:
            location = board_floors.get(route["tablero_destino_id"], set())
            if not location or hvac_floor in location:
                location = {hvac_floor}
        name = route_names[route["id"]]
        plain = _plain(name)
        declared = _floor_numbers(plain)
        if not declared and (bathroom := _BATHROOM_LEVEL.search(plain)):
            declared = _floor_numbers(f"{bathroom[1]} piso")
        if len(declared) == 1:
            location = {_register_number(floors, next(iter(declared)))["id"]}
        if (route["areas_ids"] or not category or category == "reserva"
                or route["tablero_destino_id"] and route["meter_code"] not in _HVAC_METERS
                or len(location) != 1):
            continue
        floor_id = next(iter(location))
        room = _room(_plain(name))
        key = (floor_id, room, route["nombre"], category, route["meter_code"])
        if key not in derived_areas:
            identity = stable_id("inherited-area", *key)
            area = {"id": identity, "nombre": route["nombre"], "ambiente": room, "categoria": category,
                    "meter_code": route["meter_code"], "manual": False}
            derived_areas[key] = identity
            floors[floor_id]["areas"].append(area)
            area_floors[identity] = floor_id
        route["areas_ids"] = [derived_areas[key]]
    direct = {route["id"]: set(route["areas_ids"]) for route in connections.values()}
    for route in connections.values():
        route["areas_directas_ids"] = sorted(direct[route["id"]])
        areas = set(direct[route["id"]])
        visited = {route["tablero_id"]}
        downstream = deque([route["tablero_destino_id"]])
        while downstream:
            target = downstream.popleft()
            if not target or target in visited:
                continue
            visited.add(target)
            for child in by_board[target]:
                areas.update(direct[child["id"]])
                downstream.append(child["tablero_destino_id"])
        route["areas_ids"] = sorted(areas)
        route_floors = ({area_floors[area] for area in areas} | board_floors[route["tablero_id"]]
                        | board_floors.get(route["tablero_destino_id"], set())) or {UNKNOWN_FLOOR}
        if UNKNOWN_FLOOR in route_floors:
            _floor(floors, UNKNOWN_FLOOR, "Piso por confirmar", 999)
        route["pisos_ids"] = sorted(route_floors)

    boards = {board["id"]: board for board in canonical.values()}
    for board_id, board in boards.items():
        board["pisos_ubicacion_ids"] = sorted(board_floors.get(board_id, ()))
    for floor in floors.values():
        ids = {route["tablero_id"] for route in connections.values() if floor["id"] in route["pisos_ids"]}
        ids.update(id for id, levels in board_floors.items() if floor["id"] in levels)
        floor["tableros"] = sorted((boards[id] for id in ids), key=lambda board: board["codigo"])
    document = {
        "resumen_gerencial": {"titulo": "Distribución y gasto por piso", "descripcion": "", "redaccion": "local"},
        "pisos": sorted(floors.values(), key=lambda floor: floor["orden"]),
        "tableros": sorted(boards.values(), key=lambda board: board["codigo"]),
        "conexiones_identificadas": list(connections.values()), "por_revisar": list(pending.values()),
        "metricas_auditoria": {"total_tableros": len(boards), "textos_extraidos": len(rows), "islas": len(islands),
                              "reservas_sin_tablero": len(unlocated_reserves)},
    }
    _metrics(document)
    return document


def apply_assignments(base: dict, assignments: dict) -> dict:
    result = deepcopy(base)
    floors = {floor["id"]: floor for floor in result["pisos"]}
    boards = {board["id"]: board for board in result["tableros"]}
    for item in result["por_revisar"]:
        assignment = assignments.get(item["id"])
        if not assignment:
            continue
        floor = floors.get(assignment["piso_id"])
        if not floor and assignment.get("piso_nombre"):
            floor = _floor(floors, assignment["piso_id"], assignment["piso_nombre"], 900)
        board = boards.get(assignment["tablero_id"])
        if not floor and not board:
            continue
        item["asignacion"] = assignment
        if floor:
            floor["areas"].append({"id": item["id"], "nombre": _title(item["texto"], item["categoria"]),
                                    "ambiente": _room(_plain(item["texto"])), "categoria": item["categoria"],
                                    "meter_code": None, "manual": True})
            if board and board not in floor["tableros"]:
                floor["tableros"].append(board)
        elif board and not any(board in level["tableros"] for level in floors.values()):
            _floor(floors, UNKNOWN_FLOOR, "Piso por confirmar", 999)["tableros"].append(board)
    result["pisos"] = sorted(floors.values(), key=lambda floor: floor["orden"])
    _metrics(result)
    return result
