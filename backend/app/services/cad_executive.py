"""Construye el mapa para gerencia a partir de evidencia local del plano."""

from __future__ import annotations

import re
from collections import Counter, defaultdict, deque
from copy import deepcopy

from app.services.cad_extraction import column_index, stable_id, vertical_columns
from app.services.cad_inventory import _floor_name, _floor_numbers, _room
from app.services.plan_extractor import _plain, normalize_code

UNKNOWN_FLOOR = "sin-piso"

CATEGORIES = (
    ("reserva", "Reserva", r"\breserva\b|\blibre\b"),
    ("emergencia", "Iluminación de emergencia", r"(?:alumbrado|ilumina\w*|luces?).*emergencia|emergencia.*(?:alumbrado|ilumina\w*|luces?)"),
    ("climatizacion", "Climatización", r"climati|chiller|fan\s*coil|aire acondicionado|\baacc\b|\baa-\d|\buma-\d|ventila|refrig|congel|extractor"),
    ("seguridad", "Seguridad y comunicaciones", r"\brack\b|comunicaciones|servidor|cctv|seguridad|alarma|antihurto|red de datos|ups\b"),
    ("iluminacion", "Iluminación", r"alumbrado|ilumina\w*|\bluces?\b|letrero luminoso"),
    ("fuerza", "Fuerza y bombas", r"\bbomb\w*|\bfuerza\b|ascensor|escalera (?:mecanica|electrica)|secamanos|motor|cargador|resistencia"),
    ("tomas", "Tomacorrientes y oficinas", r"\btomas?\b|tomacorriente|oficinas?|rack"),
)
CATEGORY_NAMES = {key: name for key, name, _ in CATEGORIES}
_FLOOR_TITLE = re.compile(r"^(?:(?:\d{1,2}(?:er|do|to|°|º)?|primer|segundo|tercer|cuarto|quinto)\s+(?:piso|nivel)|"
                          r"(?:piso|nivel|planta|sotano|subsuelo)\s*\d{0,2}|planta baja|azotea)(?:\s+tienda)?$")
_AACC_ROOM = re.compile(r"^cuarto\s+(?:de\s+)?(?:aacc|a\.?a\.?|aire acondicionado)$")


def classify(text: str) -> str | None:
    folded = _plain(text)
    return next((key for key, _, pattern in CATEGORIES if re.search(pattern, folded)), None)


def _title(name: str, category: str | None) -> str:
    plain = _plain(name.strip())
    if category == "seguridad" and "rack" in plain:
        return "Energía para servidores y comunicaciones"
    if re.search(r"contador\s+(?:de\s+)?personas", plain):
        return "Energía para el contador de personas"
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


def _register_levels(floors, board_floors, islands, boards, pattern):
    """Usa rótulos de nivel independientes y alineación Y solo dentro de montantes."""
    for island in islands:
        rows = island["rows"]
        unit = max(float(island["eps"]) / 12, 1e-6)
        titles = []
        for row in rows:
            text = _plain(row.text).strip(" .:-")
            levels = _floor_numbers(text)
            if _FLOOR_TITLE.fullmatch(text) and len(levels) == 1:
                level = next(iter(levels))
                titles.append((row, _register_number(floors, level)["id"]))
            elif _AACC_ROOM.fullmatch(text):
                titles.append((row, _floor(floors, "zona:aacc", "Cuarto de aire acondicionado", 90)["id"]))
        declarations = [(row, _floor_numbers(_plain(row.text))) for row in rows
                        if _plain(row.text).startswith("tablero ")]
        for row in rows:
            match = pattern.match(row.text.strip())
            if not match:
                continue
            board = boards.get(normalize_code(match[0]))
            if not board:
                continue
            candidates = {f"nivel:{level}" for mark, levels in declarations if abs(mark.x - row.x) <= unit * 2.5
                          and 0 < row.y - mark.y <= unit * 4 for level in levels}
            if island["tipo"] == "montantes":
                candidates.update(floor_id for mark, floor_id in titles if abs(mark.y - row.y) <= unit * 2.0)
            if len(candidates) == 1:
                for candidate in candidates:
                    if candidate.startswith("nivel:"):
                        _register_number(floors, int(candidate.split(":")[1]))
                board_floors[board["id"]].update(candidates)


def _metrics(document):
    routes = document["conexiones_identificadas"]
    pending = sum(not row.get("asignacion") for row in document["por_revisar"])
    total = len(routes) + pending
    reserved = sum(row["categoria"] == "reserva" for row in routes)
    counts = document["metricas_auditoria"]
    counts.update(
        circuitos_activos=len(routes) - reserved, circuitos_reserva=reserved, conexiones=len(routes),
        por_revisar=pending, revisados=len(document["por_revisar"]) - pending,
        porcentaje_identificadas=round(100 * len(routes) / total, 1) if total else None,
        porcentaje_por_revisar=round(100 * pending / total, 1) if total else None,
    )
    document["resumen_gerencial"]["descripcion"] = (
        f"Se identificaron {len(routes)} conexiones y quedan {pending} elementos por revisar."
    )


def build_executive(topology, rows, islands, board_pattern):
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
        text = _plain(row.text).strip(" .:-")
        if _FLOOR_TITLE.fullmatch(text):
            for level in _floor_numbers(text):
                _register_number(floors, level)
        elif _AACC_ROOM.fullmatch(text):
            _floor(floors, "zona:aacc", "Cuarto de aire acondicionado", 90)
    _register_levels(floors, board_floors, islands, canonical, board_pattern)

    area_sources = defaultdict(set)
    area_floors = {}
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
                board_floors[canonical[code]["id"]].add(floor["id"])

    connections, pending, captured = {}, {}, set()
    def add_connection(identity, board, code, name, category, evidence, meter, downstream=None, technical=None,
                       coordinates=(None, None)):
        display_code = normalize_code(code).removeprefix("linea")
        display_code = display_code[1:] if re.fullmatch(r"c\d+[a-z]?", display_code) else display_code
        route_key = (board["id"], display_code.lstrip("0") or display_code)
        areas = set()
        for ref in evidence:
            areas.update(area_sources[normalize_code(ref)])
        if downstream:
            areas.update(area_sources[normalize_code(downstream["codigo"])])
        existing = connections.get(route_key)
        if existing:
            if existing["categoria"] and category and existing["categoria"] != category:
                item = _review(identity, name, *coordinates, "Hay dos descripciones distintas para la misma línea.",
                               board_id=board["id"], code=code)
                pending[item["id"]] = item
            return False
        connections[route_key] = {
            "id": identity, "tablero_id": board["id"], "codigo": code, "nombre": _title(name, category),
            "categoria": category, "areas_ids": sorted(areas), "meter_code": meter,
            "tablero_destino_id": downstream["id"] if downstream else None,
            "datos_tecnicos": technical,
        }
        return True

    downstream_codes = Counter(normalize_code(board_by_id[outlet["downstream_board_id"]]["codigo"])
                               for outlet in topology["outlets"] if outlet["downstream_board_id"] in board_by_id)
    for outlet in topology["outlets"]:
        evidence = outlet["evidence"]
        ref = evidence[1] if len(evidence) > 1 and outlet["board_id"] else evidence[0]
        board = board_by_id.get(outlet["board_id"])
        target = board_by_id.get(outlet["downstream_board_id"])
        name = outlet["load"] or (target["codigo"] if target else "")
        category = classify(name)
        if board and outlet["status"] != "pending":
            meter = outlet.get("meter_code")
            if not meter and target:
                target_code = normalize_code(target["codigo"])
                if downstream_codes[target_code] == 1:
                    meter = target_code
            route_refs = [item["text"] for item in evidence[1:]]
            add_connection(outlet["id"], board, outlet["code"], name, category, route_refs, meter, target,
                           coordinates=(ref["x"], ref["y"]))
            captured.update((item["layout"], item["handle"], normalize_code(item["text"])) for item in evidence)
        else:
            item = _review(outlet["id"], ref["text"], ref["x"], ref["y"],
                           "El plano no identifica con claridad el tablero o destino de esta línea.",
                           board_id=board["id"] if board else None, code=outlet["code"])
            pending[item["id"]] = item
            captured.add((ref["layout"], ref["handle"], normalize_code(ref["text"])))

    layout_index = column_index(rows)
    board_codes = {key: board["codigo"] for key, board in canonical.items()}
    for island in islands:
        for load, code, number, column, reason in vertical_columns(island, board_pattern, classify, layout_index, board_codes):
            key = (load.space, load.inserted_through[0].split(":")[0] if load.inserted_through else load.handle,
                   normalize_code(load.text))
            if key in captured:
                continue
            captured.add(key)
            if reason:
                item = _review(load.id, load.text, load.x, load.y, reason, code=f"C-{number}" if number else None)
                pending[item["id"]] = item
            else:
                board = canonical[normalize_code(code)]
                details = {part: {"texto": marker.text, "id_evidencia": marker.id} for part, marker in column.items()}
                add_connection(load.id, board, f"C-{number}", load.text, classify(load.text),
                               [item.text for item in column.values()], None, technical=details,
                               coordinates=(load.x, load.y))

    for row in rows:
        if row.definition or len(row.text) > 140 or not classify(row.text) or board_pattern.match(row.text.strip()):
            continue
        key = (row.space, row.inserted_through[0].split(":")[0] if row.inserted_through else row.handle,
               normalize_code(row.text))
        if key in captured or normalize_code(row.text) in area_sources:
            continue
        # Una anotación de diseño sin referencia de carga queda íntegra en el archivo de evidencia.
        if re.search(r"^(?:tomas?\b|alumbrado\b|iluminacion\b|luces?\b|bombas?\b|fan\s*coil\b|chiller|aacc\b|ventilacion\b)", _plain(row.text)):
            item = _review(row.id, row.text, row.x, row.y, "El rótulo no tiene una conexión o ubicación verificable.")
            pending[item["id"]] = item

    by_board = defaultdict(list)
    for route in connections.values():
        by_board[route["tablero_id"]].append(route)
    direct = {route["id"]: set(route["areas_ids"]) for route in connections.values()}
    for route in connections.values():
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
        route_floors = {area_floors[area] for area in areas} or board_floors[route["tablero_id"]] or {UNKNOWN_FLOOR}
        if UNKNOWN_FLOOR in route_floors:
            _floor(floors, UNKNOWN_FLOOR, "Piso por confirmar", 999)
        route["pisos_ids"] = sorted(route_floors)

    boards = {board["id"]: board for board in canonical.values()}
    for floor in floors.values():
        ids = {route["tablero_id"] for route in connections.values() if floor["id"] in route["pisos_ids"]}
        ids.update(id for id, levels in board_floors.items() if floor["id"] in levels)
        floor["tableros"] = sorted((boards[id] for id in ids), key=lambda board: board["codigo"])
    document = {
        "resumen_gerencial": {"titulo": "Distribución y gasto por piso", "descripcion": "", "redaccion": "local"},
        "pisos": sorted(floors.values(), key=lambda floor: floor["orden"]),
        "tableros": sorted(boards.values(), key=lambda board: board["codigo"]),
        "conexiones_identificadas": list(connections.values()), "por_revisar": list(pending.values()),
        "metricas_auditoria": {"total_tableros": len(boards), "textos_extraidos": len(rows), "islas": len(islands)},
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
