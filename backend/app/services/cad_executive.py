"""Construye el mapa para gerencia a partir de evidencia local del plano."""

from __future__ import annotations

import re
from collections import Counter, defaultdict, deque
from copy import deepcopy
from statistics import median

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
# Campos del cuadro de datos de una lámina (cajetín): lo que esté junto a ellos describe la hoja, no una carga.
_TITLE_FIELD = re.compile(r"^(?:propietario|proyecto|sub-?\s*proyecto|plano|escala|fecha|dibujo|diseno|revisor|"
                          r"archivo|lamina|especialidad)\s*:")
_EMERGENCY_BOARD = re.compile(r"^T[DGF]?E-", re.I)


def _in_title_block(row, fields) -> bool:
    """Un rótulo rodeado por campos del cajetín (PLANO:, ESCALA:, FECHA:…) es el título de la lámina."""
    reach = (row.height or 1) * 25
    return sum(abs(field.x - row.x) <= reach and abs(field.y - row.y) <= reach for field in fields) >= 2


def _board_below(row, board_rows):
    """Tablero al pie de la columna de un rótulo del montante; los de emergencia van a un tablero de emergencia."""
    height = row.height or 1
    candidates = [(board, code) for board, code in board_rows
                  if 0 < row.y - board.y <= height * 120 and abs(row.x - board.x) <= height * 30]
    emergency = "emergencia" in _plain(row.text)
    preferred = [item for item in candidates if bool(_EMERGENCY_BOARD.match(item[1])) == emergency]
    candidates = preferred or candidates
    if not candidates:
        return None
    return min(candidates, key=lambda item: (round((row.y - item[0].y) / (height * 3)), abs(row.x - item[0].x)))


def _declared_floor_near(row, rows) -> int | None:
    """Piso escrito en la misma fila del montante («TOMACORRIENTES 4TO. PISO», «6º PISO»)."""
    height = row.height or 1
    found = []
    for other in rows:
        if other.space != row.space or other.x is None or other.y is None:
            continue
        dy = abs(other.y - row.y)
        dx = abs(other.x - row.x)
        if dy > height * 8 or dx > height * 80:
            continue
        numbers = _floor_numbers(_plain(other.text))
        if len(numbers) == 1:
            found.append((dy + dx / 10, next(iter(numbers))))
    return min(found)[1] if found else None


def _board_named(text, canonical):
    """Tablero que un rótulo nombra por su abreviatura: «ASCENSOR 1» o «ALUMB. ASC. 1» → TF-ASC1."""
    plain = _plain(text)
    hits = {board["id"]: board
            for stem, number in re.findall(r"\b([a-z]{3})[a-z]*\.?\s*(?:n\s*[°º]?\s*)?(\d{1,2})\b", plain)
            for code, board in canonical.items() if code.endswith(stem + number)}
    return next(iter(hits.values())) if len(hits) == 1 else None


def _network_target(network, board, code, canonical):
    """Destino que la red eléctrica ya dedujo para una salida que el lector de columnas dejó sin destino."""
    if not network or not board or not code:
        return None
    source, wanted = normalize_code(board["codigo"]), normalize_code(code)
    nodes = {node["id"]: node for node in network.get("tableros", ())}
    for feeder in network.get("alimentadores", ()):
        if feeder.get("tablero_origen") != source or normalize_code(feeder["codigo"]) != wanted:
            continue
        target = feeder.get("destino")
        if target not in canonical and target in nodes:
            # Subtableros que solo la red reconoce (p. ej. «SUBTD-TG-TR2») se suman al mapa con su nombre del plano.
            node = nodes[target]
            canonical[target] = {"id": stable_id("board", target), "codigo": node["codigo"],
                                 "nombre": node.get("nombre") or "Tablero"}
        if target in canonical:
            return canonical[target], feeder.get("regla")
    return None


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


def _extract_axis_segments(space_segments, unit: float):
    """Separa segmentos horizontales y verticales de una lista de LineStrings."""
    h_segs, v_segs = [], []
    tol = max(unit * 0.6, 0.25)
    for geom in space_segments or ():
        coords = list(geom.coords)
        for (x1, y1), (x2, y2) in zip(coords, coords[1:]):
            dx, dy = abs(x2 - x1), abs(y2 - y1)
            if dy <= tol and dx > tol:
                h_segs.append((min(x1, x2), max(x1, x2), (y1 + y2) / 2))
            elif dx <= tol and dy > tol:
                v_segs.append(((x1 + x2) / 2, min(y1, y2), max(y1, y2)))
    return h_segs, v_segs


def _montante_y_bands(bands: list[tuple], h_segs: list[tuple[float, float, float]]) -> dict | None:
    """Calcula franjas horizontales (Y_min..Y_max) para cada nivel detectado en el montante."""
    by_floor = defaultdict(list)
    floor_xs = defaultdict(list)
    units = []
    ruler_xs = []
    for mark, floor_id in bands:
        by_floor[floor_id].append(mark.y)
        floor_xs[floor_id].append(mark.x)
        units.append(mark.height or 1)
        ruler_xs.append(mark.x)
    if len(by_floor) < 2:
        return None
    unit = max(median(units), 1e-6)
    ordered = sorted((median(ys), floor_id) for floor_id, ys in by_floor.items())
    spacings = [y2 - y1 for (y1, _), (y2, _) in zip(ordered, ordered[1:]) if y2 - y1 > 0]
    step = median(spacings) if spacings else unit * 15
    x_min = min(ruler_xs) - unit * 10
    x_max = max(ruler_xs) + unit * 130
    y_lo, y_hi = ordered[0][0] - step * 1.2, ordered[-1][0] + step * 1.2
    dividers = [
        (hx1, hx2, hy) for hx1, hx2, hy in h_segs
        if (hx2 - hx1) >= max(step * 0.8, unit * 20) and y_lo <= hy <= y_hi
        and hx1 <= x_max and hx2 >= x_min - unit * 20
    ]
    # Las losas del montante arrancan en la columna de títulos de piso. Otras líneas largas a la misma altura
    # pertenecen a dibujos vecinos (por ejemplo, el esquema de un tablero) y no deben ensanchar las franjas.
    slabs = [(hx1, hx2, hy) for hx1, hx2, hy in dividers if hx1 <= min(ruler_xs) + unit * 10]
    if slabs:
        dividers = slabs
        x_min = min(x_min, *(hx1 for hx1, _, _ in slabs)) - unit * 4
        x_max = max(max(ruler_xs), *(hx2 for _, hx2, _ in slabs)) + unit * 10
    elif dividers:
        x_min = min(x_min, *(hx1 for hx1, _, _ in dividers)) - unit * 4
        x_max = max(x_max, *(hx2 for _, hx2, _ in dividers)) + unit * 4

    def pick_divider(low: float, high: float, default: float) -> float:
        hits = [(hx2 - hx1, hy) for hx1, hx2, hy in dividers if low < hy < high]
        return max(hits, key=lambda item: item[0])[1] if hits else default

    # Títulos casi a la misma altura (azotea y cuarto de ascensores, por ejemplo) forman una sola fila del
    # montante; dentro de esa fila el nivel se decide por la columna más cercana, no por unas décimas de altura.
    rows = []
    for y, floor_id in ordered:
        if rows and y - rows[-1][0] < step * 0.3:
            rows[-1][1].append(floor_id)
        else:
            rows.append((y, [floor_id]))
    boundaries = [pick_divider(rows[0][0] - step * 1.2, rows[0][0], rows[0][0] - step / 2)]
    for (y1, _), (y2, _) in zip(rows, rows[1:]):
        boundaries.append(pick_divider(y1, y2, (y1 + y2) / 2))
    boundaries.append(pick_divider(rows[-1][0], rows[-1][0] + step * 1.2, rows[-1][0] + step / 2))
    ranges = [(boundaries[i], boundaries[i + 1], floor_id) for i, (_, floor_ids) in enumerate(rows) for floor_id in floor_ids]
    return {"x_min": x_min, "x_max": x_max, "y_min": boundaries[0], "y_max": boundaries[-1],
            "step": step, "unit": unit, "bands": ranges,
            "mark_x": {floor_id: median(xs) for floor_id, xs in floor_xs.items()}}


def _floor_at(space_band: dict | None, x: float | None, y: float | None) -> str | None:
    if not space_band or x is None or y is None:
        return None
    if not (space_band["x_min"] <= x <= space_band["x_max"] and space_band["y_min"] <= y <= space_band["y_max"]):
        return None
    hits = [floor_id for y_min, y_max, floor_id in space_band["bands"] if y_min <= y <= y_max]
    if len(hits) > 1:
        marks = space_band.get("mark_x", {})
        return min(hits, key=lambda floor_id: abs(marks.get(floor_id, x) - x))
    return hits[0] if hits else None


def _vertical_risers(v_segs, h_segs, space_band: dict, headings: list[tuple], canonical: dict, board_pattern):
    """Identifica columnas verticales largas que suben desde la base de un tablero."""
    unit = space_band["unit"]
    step = space_band["step"]
    x_tol = max(unit * 1.0, 0.5)
    gap_tol = max(unit * 4.0, step * 0.25)
    filtered = sorted(
        (vx, vy1, vy2) for vx, vy1, vy2 in v_segs
        if space_band["x_min"] <= vx <= space_band["x_max"]
        and vy2 >= space_band["y_min"] - step and vy1 <= space_band["y_max"] + step
    )
    clusters = []
    for vx, vy1, vy2 in filtered:
        if clusters and abs(vx - clusters[-1][0]) <= x_tol:
            clusters[-1][1].append((vy1, vy2))
        else:
            clusters.append([vx, [(vy1, vy2)]])
    columns = []
    for x_col, intervals in clusters:
        intervals.sort()
        merged = [list(intervals[0])]
        for y1, y2 in intervals[1:]:
            if y1 <= merged[-1][1] + gap_tol:
                merged[-1][1] = max(merged[-1][1], y2)
            else:
                merged.append([y1, y2])
        for y_bot, y_top in merged:
            if y_top - y_bot >= step * 1.1:
                columns.append((x_col, y_bot, y_top))
    risers = []
    for x_col, y_bot, y_top in columns:
        align = max(unit * 3.5, 1.0)
        direct = sorted(
            ((abs(hx - x_col), hy, row) for row, hx, hy, h in headings
             if abs(hx - x_col) <= max(align, h * 3.5) and y_bot - step * 0.8 <= hy <= y_top + unit * 5),
            key=lambda item: (item[1], item[0]),
        )
        matched_ids = set()
        if direct:
            lowest_y = direct[0][1]
            for _, hy, row in direct:
                if hy - lowest_y <= unit * 5:
                    code = normalize_code(board_pattern.match(row.text.strip())[0])
                    if code in canonical:
                        matched_ids.add(canonical[code]["id"])
        if not matched_ids:
            for hx1, hx2, hy in h_segs:
                if abs(hy - y_bot) <= step * 0.6 and hx1 - align <= x_col <= hx2 + align:
                    for row, hx, hy_b, h in headings:
                        if abs(hy_b - hy) <= max(align, h * 4) and hx1 - align <= hx <= hx2 + align:
                            code = normalize_code(board_pattern.match(row.text.strip())[0])
                            if code in canonical:
                                matched_ids.add(canonical[code]["id"])
        if len(matched_ids) == 1:
            risers.append((x_col, y_bot, y_top, next(iter(matched_ids))))
    return risers


def _riser_board_at(x: float | None, y: float | None, risers: list[tuple], h_segs: list[tuple], unit: float) -> str | None:
    if x is None or y is None or not risers:
        return None
    align = max(unit * 3.5, 1.0)
    y_pad = max(unit * 4.0, 1.0)
    x_pad = max(unit * 8.0, 2.0)
    direct = [(abs(x - x_col), board_id) for x_col, y_bot, y_top, board_id in risers
              if abs(x - x_col) <= align and y_bot - y_pad <= y <= y_top + y_pad]
    if len({board_id for _, board_id in direct}) == 1:
        return direct[0][1]
    tapped = []
    for hx1, hx2, hy in h_segs:
        if abs(hy - y) <= y_pad and hx1 - x_pad <= x <= hx2 + x_pad:
            for x_col, y_bot, y_top, board_id in risers:
                if (y_bot - y_pad <= hy <= y_top + y_pad
                        and hx1 - align <= x_col <= hx2 + align):
                    tapped.append((abs(x - x_col), board_id))
    if tapped:
        tapped.sort()
        best_dist, best_board = tapped[0]
        if not any(board != best_board and dist - best_dist < align for dist, board in tapped[1:]):
            return best_board
    return None


def _register_levels(floors, board_floors, layout_index, boards, pattern, segments=None):
    """Encuentra el eje de niveles del montante aunque DBSCAN separe sus filas."""
    space_bands = {}
    space_axes = {}
    for space, (_, rows) in layout_index.items():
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
        base_unit = max(median([row.height or 1 for row in rows] or [1]), 1e-6)
        h_segs, v_segs = _extract_axis_segments((segments or {}).get(space), base_unit)
        y_band = _montante_y_bands(bands, h_segs) if bands else None
        space_bands[space] = y_band
        space_axes[space] = (h_segs, v_segs)
        for row, _ in flat:
            match = pattern.match(row.text.strip())
            equipment = _MONTANTE_EQUIPMENT.fullmatch(row.text.strip())
            if not match and not equipment:
                continue
            code = normalize_code((match or equipment)[0])
            unit = row.height or 1
            candidates = {f"nivel:{number}" for mark, numbers in declarations if abs(mark.x - row.x) <= unit * 2.5
                          and 0 < row.y - mark.y <= unit * 4 for number in numbers}
            near = [(mark, floor) for mark, floor in bands if abs(row.x - mark.x) <= (mark.height or 1) * 130
                    and abs(row.y - mark.y) <= (mark.height or 1) * 5]
            ranked = sorted((abs(row.y - mark.y) + abs(row.x - mark.x) / 25, floor) for mark, floor in near)
            same_row = {floor for mark, floor in near if near and abs(mark.y - min(near, key=lambda item: abs(
                row.y - item[0].y))[0].y) <= unit * 3}
            if len(same_row) > 1:
                # Varios títulos en la misma fila del montante: manda la columna, no unas décimas de altura.
                ranked = sorted((abs(row.x - mark.x), floor) for mark, floor in near if floor in same_row)
            if ranked and not any(other != ranked[0][1] and score - ranked[0][0] < unit * .5 for score, other in ranked[1:]):
                candidates.add(ranked[0][1])
            elif not candidates and (band_floor := _floor_at(y_band, row.x, row.y)):
                candidates.add(band_floor)
            if len(candidates) != 1:
                continue
            board = boards.setdefault(code, {"id": stable_id("board", code), "codigo": (match or equipment)[0],
                                             "nombre": "Aire acondicionado" if equipment else "Tablero"})
            for floor in candidates:
                if floor.startswith("nivel:"):
                    _register_number(floors, int(floor.split(":")[1]))
                board_floors[board["id"]].add(floor)
    return space_bands, space_axes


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


def build_executive(topology, rows, islands, board_pattern, frames, segments=None, network=None):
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
    space_bands, space_axes = _register_levels(floors, board_floors, layout_index, canonical, board_pattern, segments)
    space_risers = {
        space: _vertical_risers(v_segs, h_segs, space_bands[space], headings.get(space, ()), canonical, board_pattern)
        for space, (h_segs, v_segs) in space_axes.items() if space_bands.get(space)
    }
    board_by_canonical_id = {board["id"]: board for board in canonical.values()}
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
    route_names, pending_labels, route_explicit_floors = {}, {}, {}
    named_feeds = []

    def add_connection(identity, board, code, name, category, evidence, meter, downstream=None, technical=None,
                       coordinates=(None, None), capacity=None, inferred=False, floor_id=None):
        if is_note(name):
            return False
        display_code = normalize_code(code).removeprefix("linea")
        display_code = display_code[1:] if re.fullmatch(r"c\d+[a-z]?", display_code) else display_code
        base_key = identity if inferred and not display_code else display_code.lstrip("0") or display_code
        route_key = (board["id"], base_key, floor_id) if floor_id else (board["id"], base_key)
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
                # Si el rótulo nombra otro tablero del plano, es la alimentación de ese tablero y no esta línea.
                if (named := _board_named(name, canonical)) and named["id"] != board["id"]:
                    named_feeds.append((named["id"], coordinates))
                    return False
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
        if floor_id:
            route_explicit_floors[identity] = floor_id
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
        floor_id = _floor_at(space_bands.get(ref["layout"]), ref["x"], ref["y"])
        inferred_riser = False
        if (not board or outlet["status"] == "pending") and floor_id:
            riser_board_id = _riser_board_at(
                ref["x"], ref["y"],
                space_risers.get(ref["layout"], ()),
                space_axes.get(ref["layout"], ((), ()))[0],
                (space_bands.get(ref["layout"]) or {}).get("unit", 1.0),
            )
            if riser_board_id and riser_board_id in board_by_canonical_id:
                board = board_by_canonical_id[riser_board_id]
                name = name or ref["text"]
                category = category or classify(name)
                inferred_riser = True
        network_rule = None
        if board and outlet["status"] == "pending" and not target and not inferred_riser:
            if found := _network_target(network, board, outlet["code"], canonical):
                target, network_rule = found
                name = name or target["codigo"]
                category = category or classify(name)
        if board and (outlet["status"] != "pending" or inferred_riser or network_rule):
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
                           inferred=inferred_riser or bool(network_rule) or outlet.get("confidence") == "medium",
                           floor_id=floor_id, technical={"regla": network_rule} if network_rule else None)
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
                floor_id = _floor_at(space_bands.get(load.space), load.x, load.y)
                heading = nearest_panel(load.x, load.y, headings.get(load.space, ()), frames.get(load.space, ()))
                if heading:
                    board = canonical[normalize_code(board_pattern.match(heading.text.strip())[0])]
                    add_connection(load.id, board, "", load.text, category, [load.text], None,
                                   coordinates=(load.x, load.y), inferred=True, floor_id=floor_id,
                                   technical={"tablero": {"texto": heading.text, "id_evidencia": heading.id}})
                elif (riser_board_id := _riser_board_at(
                        load.x, load.y,
                        space_risers.get(load.space, ()),
                        space_axes.get(load.space, ((), ()))[0],
                        (space_bands.get(load.space) or {}).get("unit", 1.0),
                )) and riser_board_id in board_by_canonical_id:
                    board = board_by_canonical_id[riser_board_id]
                    add_connection(load.id, board, f"C-{number}" if number else "", load.text, category,
                                   [load.text], None, coordinates=(load.x, load.y), inferred=True, floor_id=floor_id)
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

    title_fields, board_rows = defaultdict(list), defaultdict(list)
    for row in rows:
        if row.x is None or row.y is None:
            continue
        if _TITLE_FIELD.match(_plain(row.text.strip())):
            title_fields[row.space].append(row)
        elif (match := board_pattern.match(row.text.strip())) and normalize_code(match[0]) in canonical:
            board_rows[row.space].append((row, match[0]))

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
        if area_sources.get(normalize_code(row.text)):
            continue
        floor_id = _floor_at(space_bands.get(row.space), row.x, row.y)
        if floor_id:
            riser_board_id = _riser_board_at(
                row.x, row.y,
                space_risers.get(row.space, ()),
                space_axes.get(row.space, ((), ()))[0],
                (space_bands.get(row.space) or {}).get("unit", 1.0),
            )
            if riser_board_id and riser_board_id in board_by_canonical_id:
                board = board_by_canonical_id[riser_board_id]
                add_connection(row.id, board, "", row.text, category, [row.text], None,
                               coordinates=(row.x, row.y), inferred=True, floor_id=floor_id)
                captured.add(label_key(row))
                continue
        # Una anotación de diseño sin referencia de carga queda íntegra en el archivo de evidencia.
        if re.search(r"^(?:tomas?\b|alumbrado\b|iluminacion\b|luces?\b|bombas?\b|fan\s*coil\b|chiller|aacc\b|ventilacion\b)", _plain(row.text)):
            if row.x is not None and row.y is not None:
                if _in_title_block(row, title_fields[row.space]):
                    continue
                if below := _board_below(row, board_rows[row.space]):
                    heading, code = below
                    if not floor_id and (number := _declared_floor_near(row, rows)) is not None:
                        floor_id = _register_number(floors, number)["id"]
                    add_connection(row.id, canonical[normalize_code(code)], "", row.text, category, [row.text], None,
                                   coordinates=(row.x, row.y), inferred=True, floor_id=floor_id,
                                   technical={"tablero": {"texto": heading.text, "id_evidencia": heading.id},
                                              "regla": f"Rótulo del montante sobre la columna de {code}."})
                    captured.add(label_key(row))
                    continue
            item = _review(row.id, row.text, row.x, row.y, "El rótulo no tiene una conexión o ubicación verificable.")
            pending[item["id"]] = item

    for board_id, (x, y) in named_feeds:
        # El tablero nombrado queda en el piso donde el montante dibuja su alimentación, si el plano no lo ubicó.
        if not board_floors.get(board_id):
            if floor_id := next((found for band in space_bands.values() if (found := _floor_at(band, x, y))), None):
                board_floors[board_id].add(floor_id)

    by_board = defaultdict(list)
    derived_areas = {}
    for route in connections.values():
        by_board[route["tablero_id"]].append(route)
        category = route["categoria"]
        location = board_floors.get(route["tablero_id"], set())
        if explicit_floor := route_explicit_floors.get(route["id"]):
            location = {explicit_floor}
        elif hvac_floor and route["meter_code"] in _HVAC_METERS:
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
        if explicit_floor := route_explicit_floors.get(route["id"]):
            route_floors = {area_floors[area] for area in areas} | {explicit_floor}
        else:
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
