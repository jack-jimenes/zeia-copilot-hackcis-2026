"""Importación local de conexiones visibles en un diagrama unifilar CAD 2D."""

from __future__ import annotations

import math
import gzip
import json
import logging
import re
import shutil
import subprocess
import sys
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory

import ezdxf
from ezdxf.math import Vec2
from shapely.geometry import LineString, Point
from shapely.strtree import STRtree

from app.services.cad_inventory import collect_inventory
from app.services.cad_executive import build_executive
from app.services.cad_extraction import archive, extract_text, is_note, nearest_panel, segment
from app.services.cad_translation import apply_manager_copy
from app.services.electrical_network import build_network
from app.services.plan_sections import plan_index
from app.services.plan_extractor import _CLASSIFIERS, _plain, normalize_code

CAD_TYPES = {".dwg": "application/acad", ".dxf": "application/dxf"}
logger = logging.getLogger(__name__)
CAD_ANALYSIS_VERSION = 8
MAX_SEGMENTS = 100_000
MAX_LABELS = 1_200
MAX_ENTITIES = 180_000
_BOARD = re.compile(
    r"^(?:TABLERO\s+GENERAL(?:\s+[A-Z0-9]+(?:-[A-Z0-9]+)*)?|"
    r"T[GDFAEP][A-Z]{0,3}(?:\s*-\s*[A-Z0-9]+(?:-[A-Z0-9]+)*|\d+)|TTA\s*-\s*TR\s*\d+)\b", re.I,
)
_OUTLET = re.compile(r"^(?:C\s*-\s*\d+|(?:L[IÍ]NEA|CIRCUITO|CIRC|CKT|SALIDA|LLAVE)\s*[-:#]?\s*[A-Z]*\d+[A-Z]?)\b", re.I)
_LOADS = (*_CLASSIFIERS, ("climatizacion", r"\baa-\d"))
_LOAD_START = re.compile(
    r"^(?:ILUMINACI[OÓ]N|LUCES|ALUMBRADO|BOMB[AEO]|CHILLER|AIRE\s+ACONDICIONADO|CLIMATIZACI[OÓ]N|"
    r"AA-\d|UMA-\d|VENTILACI[OÓ]N|EXTRACTOR|REFRIGERACI[OÓ]N|COMPRESOR|TOMAS?\b|TOMACORRIENTE|"
    r"ASCENSOR|CARGADOR|RESISTENCIA|RESERVA\b)", re.I,
)
_FEED_HEADER = re.compile(r"^alimentador(?:\s+n[°ºo.]*)?$", re.I)
_FEED_CELL = re.compile(r"^(?:[1-9]\d{0,2}E?|[A-Z][A-Z0-9]*(?:[.-][A-Z0-9]+)+)$", re.I)
_NUMBERED_FEED = re.compile(r"([1-9]\d{0,2})(E?)", re.I)
_POWER_ROW = re.compile(r"pot\.?\s*total\s*\(\s*kw\s*\)")
_CURRENT_ROW = re.compile(r"corriente\s*\(\s*a\s*\)")


@dataclass(frozen=True)
class Label:
    id: str
    layout: str
    layer: str
    handle: str
    text: str
    code: str
    kind: str
    position: Vec2
    height: float
    description: str = ""

    def evidence(self) -> dict:
        return {"layout": self.layout, "layer": self.layer, "handle": self.handle,
                "text": self.text, "x": self.position.x, "y": self.position.y}


def _plan_revision(plan_key: str | None) -> str:
    name = (plan_key or "").rsplit("/", 1)[-1]
    revision = re.fullmatch(r"plan(-[a-f0-9]{32})\.(?:dwg|dxf)", name)
    return revision[1] if revision else ""


def asset_key(owner: str, site: str, plan_key: str | None = None) -> str:
    return f"{owner}/{site}/unifilar{_plan_revision(plan_key)}.json"


def evidence_key(owner: str, site: str, plan_key: str | None = None) -> str:
    return f"{owner}/{site}/cad-evidence{_plan_revision(plan_key)}.json.gz"


def _main_board(label: Label) -> bool:
    return _plain(label.code).startswith("tablero general") or normalize_code(label.code).startswith("tg")


def _load_name(text: str) -> str:
    if re.match(r"(?:AA|UMA)-\d", text, re.I):
        return f"Aire acondicionado · {text}"
    return text


def _convert(folder: Path, content: bytes) -> Path:
    if not re.fullmatch(rb"AC10\d{2}", content[:6]):
        raise ValueError("El archivo no tiene una cabecera DWG válida.")
    executable = shutil.which("dwg2dxf", path=str(Path(sys.executable).parent)) or shutil.which("dwg2dxf")
    oda = shutil.which("ODAFileConverter") if not executable else None
    if not executable and not oda:
        raise ValueError("Este servidor requiere LibreDWG u ODA File Converter para abrir archivos DWG. Puedes subir un DXF.")
    source, target = folder / "plano.dwg", folder / "plano.dxf"
    source.write_bytes(content)
    try:
        command = [executable, "-o", str(target), str(source)]
        if oda:
            output = folder / "dxf"
            output.mkdir()
            target = output / "plano.dxf"
            command = [oda, str(folder), str(output), "ACAD2018", "DXF", "0", "1", "plano.dwg"]
        subprocess.run(command, cwd=folder,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, timeout=25)
        if not 0 < target.stat().st_size <= 50 * 1024 * 1024:
            raise ValueError("El DXF generado supera el tamaño admitido.")
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError("No se pudo convertir el DWG. Guarda una copia como DXF y vuelve a intentarlo.") from exc
    return target


def _entities(entities, inherited=None, depth=0):
    for entity in entities:
        layer = entity.dxf.get("layer", "0") if entity.dxf.is_supported("layer") else "0"
        if inherited and layer == "0":
            layer = inherited[0]
        handle = inherited[1] if inherited else entity.dxf.handle
        yield entity, layer, handle
        if entity.dxftype() == "INSERT" and depth < 6:
            instances = entity.multi_insert() if entity.mcount > 1 else (entity,)
            for instance in instances:
                yield from _entities(instance.attribs, (layer, handle), depth + 1)
                yield from _entities(instance.virtual_entities(), (layer, handle), depth + 1)


def _layout_data(layout, panel_frames=None) -> tuple[list[Label], list[LineString], dict, bool]:
    labels, segments = [], {}
    cells = defaultdict(list)
    partial = False
    frame_lines = set()
    styles = {layer.dxf.name: layer.dxf.linetype for layer in layout.doc.layers} if panel_frames is not None else {}
    hidden = {layer.dxf.name.casefold() for layer in layout.doc.layers
              if layer.is_off() or layer.is_frozen()}
    for ordinal, (entity, layer, handle) in enumerate(_entities(layout)):
        if ordinal >= MAX_ENTITIES:
            partial = True
            break
        if layer.casefold() in hidden:
            continue
        kind = entity.dxftype()
        if panel_frames is not None and kind in {"LWPOLYLINE", "POLYLINE"}:
            closed = entity.closed if kind == "LWPOLYLINE" else entity.is_closed
            count = len(entity) if kind == "LWPOLYLINE" else len(entity.vertices)
            if closed and count in {4, 5}:
                vertices = entity.vertices_in_wcs() if kind == "LWPOLYLINE" else entity.points_in_wcs()
                corners = {(round(point[0], 6), round(point[1], 6)) for point in vertices}
                xs, ys = {x for x, _ in corners}, {y for _, y in corners}
                if len(corners) == 4 and len(xs) == len(ys) == 2 and all(map(math.isfinite, (*xs, *ys))):
                    panel_frames.add((min(xs), min(ys), max(xs), max(ys)))
        if len(segments) >= MAX_SEGMENTS:
            partial = True
            lines = ()
        elif kind == "LINE":
            lines = (entity,)
        elif kind in {"LWPOLYLINE", "POLYLINE"}:
            lines = (item for item in entity.virtual_entities() if item.dxftype() == "LINE")
        else:
            lines = ()
        for line in lines:
            start, end = Vec2(line.dxf.start), Vec2(line.dxf.end)
            if start != end and all(map(math.isfinite, (*start, *end))):
                coords = tuple(sorted((tuple(start), tuple(end))))
                if len(segments) >= MAX_SEGMENTS:
                    partial = True
                    break
                segments.setdefault(coords, None)
                if panel_frames is not None and kind == "LINE":
                    style = entity.dxf.linetype.casefold()
                    if style == "bylayer":
                        style = styles.get(layer, "Continuous").casefold()
                    if style not in {"continuous", "byblock", "bylayer"}:
                        a, b = (tuple(round(value, 6) for value in point) for point in coords)
                        if a != b and (a[0] == b[0] or a[1] == b[1]):
                            frame_lines.add((a, b))
        if kind not in {"TEXT", "MTEXT", "ATTRIB"}:
            continue
        if kind == "MTEXT":
            position, height = entity.dxf.insert, entity.dxf.char_height
        else:
            _, position, _ = entity.get_placement()
            position, height = entity.ocs().to_wcs(position), entity.dxf.height
        if not all(abs(value) < 1e12 for value in (position.x, position.y, height)):
            continue
        raw_lines = entity.plain_text().splitlines()
        if raw_lines and is_note(raw_lines[0]):
            continue
        for row, raw in enumerate(raw_lines):
            text = " ".join(raw.split())
            if not text or is_note(text):
                continue
            board, outlet = _BOARD.match(text), _OUTLET.match(text)
            if board:
                category, code, description = "board", board[0], ""
            elif outlet:
                category, code = "outlet", outlet[0]
                description = text[outlet.end():].strip(" :-–—")
            elif _LOAD_START.match(text):
                category, code, description = "load", text, ""
            else:
                category, code, description = "cell", text, ""
            label = Label(f"{layout.name}:{ordinal}:{row}", layout.name, layer, handle or "",
                          text, code, category, Vec2(position.x, position.y - row * height),
                          max(abs(height), 1e-7), description)
            cells[layer].append(label)
            if category != "cell":
                if len(labels) < MAX_LABELS:
                    labels.append(label)
                else:
                    partial = True
    if frame_lines:
        vertical = defaultdict(set)
        for a, b in frame_lines:
            if a[0] == b[0]:
                vertical[a].add(b[1])
        for a, b in frame_lines:
            if a[1] != b[1]:
                continue
            for top in vertical[a] & vertical[b]:
                if ((a[0], top), (b[0], top)) in frame_lines:
                    panel_frames.add((a[0], a[1], b[0], top))
    # Una geometría truncada puede ocultar un empalme. En ese caso se usan solo los cuadros de texto.
    return labels, [] if partial else [LineString(coords) for coords in segments], cells, partial


def _near_column(rows: list[Label], x: float, tolerance: float) -> Label | None:
    matches = sorted((label for label in rows if abs(label.position.x - x) <= tolerance),
                     key=lambda label: abs(label.position.x - x))
    if not matches:
        return None
    if len(matches) > 1 and abs(matches[1].position.x - x) - abs(matches[0].position.x - x) < tolerance * .15:
        return None
    return matches[0]


def _schedule_measurements(cells, header, bottom, feeds, *, row):
    x = header.position.x
    h = header.height
    for field, pattern in (("potencia_kw", _POWER_ROW), ("corriente_a", _CURRENT_ROW)):
        headings = [label for label in cells if abs(label.position.x - x) <= h * 2
                    and 0 < bottom - label.position.y <= h * 30
                    and pattern.fullmatch(_plain(label.text))]
        if len(headings) != 1:
            continue
        heading = headings[0]
        for cell in row(heading.position.y):
            literal = cell.text.replace(",", ".")
            if not re.fullmatch(r"\d+(?:\.\d+)?", literal):
                continue
            feed = _near_column(feeds, cell.position.x, h * 3)
            if feed:
                yield feed.id, field, float(literal), heading, cell


def _board_descriptions(labels: list[Label], cells: dict):
    for board in (label for label in labels if label.kind == "board"):
        for label in cells[board.layer]:
            description = re.sub(r"^TABLERO\s+", "", label.text, flags=re.I)
            if (description != label.text and _LOAD_START.match(description)
                    and 0 < board.position.y - label.position.y <= board.height * 4
                    and abs(board.position.x - label.position.x) <= board.height * 2.5):
                yield board, label


def _board_uses(descriptions) -> dict[str, str]:
    uses = defaultdict(set)
    for board, label in descriptions:
        normalized = _plain(label.text).removeprefix("tablero ")
        category = next((name for name, pattern in _LOADS if re.search(pattern, normalized)), None)
        if category is None and normalized.startswith("tomacorriente"):
            category = "tomas"
        if category:
            uses[normalize_code(board.code)].add(category)
    names = {"iluminacion": "Iluminación", "tomas": "Tomacorrientes", "climatizacion": "Aire acondicionado",
             "refrigeracion": "Refrigeración", "ventilacion": "Ventilación", "bombeo": "Bombas"}
    return {code: names[next(iter(kinds))] for code, kinds in uses.items() if len(kinds) == 1}


def _schedules(labels: list[Label], layers: dict):
    """Lee cuadros con filas de alimentador y destino alineadas en columnas."""
    boards = [label for label in labels if label.kind == "board"]
    outlets = [label for label in labels if label.kind == "outlet"]
    for cells in layers.values():
        headers = [label for label in cells if _FEED_HEADER.fullmatch(_plain(label.text).strip(" :"))]
        tables = [(header, None, None) for header in headers]
        # Algunas tablas de emergencia conservan las filas y la serie 1E…nE sin sus dos rótulos de la izquierda.
        for total in cells:
            if not _POWER_ROW.fullmatch(_plain(total.text)):
                continue
            x, y = total.position
            h = total.height
            if any(abs(item.position.x - x) <= h * 2 and 0 < item.position.y - y <= h * 30 for item in headers):
                continue
            first = [item for item in cells if item.text.upper() == "1E" and x + 5 * h < item.position.x < x + 50 * h
                     and h * 3 < item.position.y - y <= h * 30]
            if len(first) != 1:
                continue
            feed_y = first[0].position.y
            targets = [item for item in cells if item.kind == "board" and abs(item.position.x - first[0].position.x) <= h * 3
                       and h < feed_y - item.position.y <= h * 7]
            if len(targets) == 1:
                tables.append((total, feed_y, targets[0].position.y))
        for header, feed_y, target_y in tables:
            x, y = header.position
            h = header.height
            destination = header
            if feed_y is None:
                destinations = [label for label in cells if _plain(label.text) in {"tablero", "destino"}
                                and abs(label.position.x - x) <= h * 2
                                and h < abs(label.position.y - y) <= h * 7]
                if len(destinations) != 1:
                    continue
                destination = destinations[0]
                feed_y, target_y = y, destination.position.y
            right = min((label.position.x for label in headers if label.position.x > x and abs(label.position.y - y) <= h),
                        default=x + 220 * h)

            def row(y_ref):
                return [label for label in cells if x + 5 * h < label.position.x < right
                        and abs(label.position.y - y_ref) <= h * .9]

            feeds = [label for label in row(feed_y) if _FEED_CELL.fullmatch(label.text)]
            dest_cells = [label for label in row(target_y) if label.kind in {"load", "board"}]
            if not dest_cells or len({label.text for label in feeds}) != len(feeds):
                continue
            equipment_headers = [label for label in cells if _plain(label.text) == "equipo"
                                 and abs(label.position.x - x) <= h * 2 and 0 < y - label.position.y <= h * 30]
            equipment = row(equipment_headers[0].position.y) if len(equipment_headers) == 1 else []
            columns = [(feed, _near_column(dest_cells, feed.position.x, h * 3)) for feed in feeds]
            if sum(target is not None for _, target in columns) < 2:
                continue
            numbered = [_NUMBERED_FEED.fullmatch(feed.text) for feed in feeds]
            emergency = all(match and match[2] for match in numbered)
            if all(numbered):
                numbers = {int(match[1]) for match in numbered}
                if len(numbers) != len(feeds) or numbers != set(range(1, max(numbers) + 1)):
                    continue
            titles = [board for board in boards if _main_board(board)
                      and 0 < board.position.y - max(feed_y, target_y) <= h * 105
                      and abs(board.position.x - x) <= h * 19
                      and (bool(normalize_code(board.code).startswith("tge")
                                or re.search(r"\bemergencia\b", _plain(board.text))) == emergency)]
            if len({normalize_code(board.code) for board in titles}) != 1:
                continue
            source = min(titles, key=lambda board: board.position.distance(header.position))
            measurements = defaultdict(dict)
            references = defaultdict(list)
            conflicts = set()
            for identity, field, value, heading, cell in _schedule_measurements(cells, header, min(feed_y, target_y), feeds, row=row):
                if field in measurements[identity] and measurements[identity][field] != value:
                    conflicts.add((identity, field))
                measurements[identity][field] = value
                references[identity].extend((heading, cell))
            for identity, field in conflicts:
                del measurements[identity][field]
            for feed, target in columns:
                if not target:
                    continue
                load = _near_column(equipment, feed.position.x, h * 3)
                load = load if load and load.kind == "load" else None
                yield source, feed, target, load, (header, destination), measurements[feed.id], references[feed.id]
            # El encabezado del tablero también puede ubicar la fila de llaves por encima del cuadro.
            group = [outlet for outlet in outlets if feed_y < outlet.position.y < source.position.y
                     and min(label.position.x for label in dest_cells) - 6 * h <= outlet.position.x <= max(
                         label.position.x for label in dest_cells
                     ) + 22 * h]
            for outlet in group:
                if len([label for label in group if abs(label.position.y - outlet.position.y) <= h]) < 3:
                    continue
                candidates = [label for label in labels if label.kind == "load" and label.layer != header.layer
                              and feed_y < label.position.y < outlet.position.y
                              and outlet.position.y - label.position.y <= h * 24]
                load = _near_column(candidates, outlet.position.x, h * 2.5)
                yield source, outlet, None, load, (header, destination), {}, []


def _graph(labels: list[Label], segments: list[LineString]) -> tuple[dict, dict]:
    """Parte los segmentos en terminales, uniones en T y posiciones de rótulos."""
    if not segments or not labels:
        return {}, {}
    step = max(median(label.height for label in labels) * .05, 1e-7)

    def key(point):
        return round(point.x / step), round(point.y / step)

    tree = STRtree(segments)
    cuts = [dict.fromkeys((key(Point(line.coords[0])), key(Point(line.coords[-1])))) for line in segments]
    terminals = {point for line in segments for point in (line.coords[0], line.coords[-1])}
    for coords in terminals:
        point = Point(coords)
        for index in tree.query(point, predicate="dwithin", distance=step * .45):
            cuts[index][key(point)] = None
    anchors = {}
    for label in labels:
        point = Point(tuple(label.position))
        candidates = sorted((segments[i].distance(point), int(i))
                            for i in tree.query(point, predicate="dwithin", distance=label.height * 2.5))
        if not candidates:
            continue
        distance, index = candidates[0]
        line = segments[index]
        anchor = key(line.interpolate(line.project(point)))
        # Un rótulo entre dos hilos distintos se deja pendiente.
        if any(key(segments[i].interpolate(segments[i].project(point))) != anchor
               for other, i in candidates[1:] if other <= distance + step):
            continue
        cuts[index][anchor] = None
        anchors[label] = anchor
    edges = defaultdict(set)
    for line, points in zip(segments, cuts):
        ordered = sorted(points, key=lambda p: line.project(Point(p[0] * step, p[1] * step)))
        for left, right in zip(ordered, ordered[1:]):
            edges[left].add(right)
            edges[right].add(left)
    return edges, anchors


def _reachable(outlet: Label, edges: dict, anchors: dict, at: dict) -> list[set[Label]]:
    start = anchors.get(outlet)
    if start is None:
        return []
    arms = []
    for neighbor in edges[start]:
        found, visited, stack = set(), {start}, [neighbor]
        while stack:
            node = stack.pop()
            if node in visited:
                continue
            visited.add(node)
            if at.get(node):
                found.update(at[node])
            else:
                stack.extend(edges[node] - visited)
        arms.append(found)
    return arms


def _resolve(labels: list[Label], segments: list[LineString]) -> list[tuple[Label, Label | None, Label | None]]:
    edges, anchors = _graph(labels, segments)
    at = defaultdict(set)
    for label, node in anchors.items():
        at[node].add(label)
    outlets = [label for label in labels if label.kind == "outlet"]
    arms = {label: _reachable(label, edges, anchors, at) for label in outlets}
    powered = {label for label in labels if label.kind == "board" and _main_board(label)}
    result = {}
    while True:
        new_boards = set()
        for outlet in outlets:
            boards = {label for arm in arms[outlet] for label in arm if label.kind == "board"}
            sources = boards & powered if len(boards) > 1 else boards
            if len(sources) != 1 or len(at.get(anchors.get(outlet), ())) != 1:
                result[outlet] = (None, None)
                continue
            source = next(iter(sources))
            upstream = [arm for arm in arms[outlet] if source in arm]
            downstream = set().union(*(arm for arm in arms[outlet] if source not in arm))
            targets = {label for label in downstream if label.kind != "outlet"}
            same_arm = {label for arm in upstream for label in arm if label not in downstream and label != source}
            target = next(iter(targets)) if len(upstream) == 1 and len(targets) == 1 and not any(
                label.kind != "outlet" for label in same_arm
            ) else None
            result[outlet] = (source, target)
            if target and target.kind == "board":
                new_boards.add(target)
        if new_boards <= powered:
            break
        # Conserva el sentido de los enlaces ya orientados al incorporar subtableros.
        powered.update(new_boards)
        outlets = [label for label in outlets if result[label][1] is None]
    return [(outlet, source, target) for outlet, (source, target) in result.items()]


def import_unifilar(content: bytes, extension: str, *, save_evidence: Callable[[bytes], None] | None = None) -> tuple[dict, list[dict]]:
    with TemporaryDirectory(prefix="zeia-cad-") as tmp:
        path = Path(tmp) / "plano.dxf"
        if extension == ".dwg":
            path = _convert(path.parent, content)
        else:
            path.write_bytes(content)
        try:
            doc = ezdxf.readfile(path)
        except (ezdxf.DXFError, OSError, UnicodeError, ValueError) as exc:
            raise ValueError("No se pudo leer el DXF. Comprueba que sea un archivo CAD válido.") from exc

    topology: dict = {"format": extension[1:], "boards": [], "outlets": [], "partial": False,
                      "analysis_version": CAD_ANALYSIS_VERSION}
    inventory_cells = []
    descriptions = []
    frames = defaultdict(set)
    layout_segments = {}
    for layout in doc.layouts:
        labels, segments, cells, partial = _layout_data(layout, frames[layout.name])
        layout_segments[layout.name] = segments
        topology["partial"] |= partial
        layout_descriptions = list(_board_descriptions(labels, cells))
        uses = _board_uses(layout_descriptions)
        descriptions.extend(layout_descriptions)
        inventory_cells.extend(label for group in cells.values() for label in group)
        topology["boards"].extend({"id": label.id, "code": label.code, "name": label.text,
                                   "use": uses.get(normalize_code(label.code)), "evidence": label.evidence()}
                                  for label in labels if label.kind == "board")
        board_codes = {label.id: normalize_code(label.code) for label in labels if label.kind == "board"}
        headings = [(label, label.position.x, label.position.y, label.height)
                    for label in labels if label.kind == "board"]
        routes = {}
        for outlet, source, target in _resolve(labels, segments):
            inline = not target and _LOAD_START.match(outlet.description)
            equipment = target.text if target and target.kind == "load" else outlet.description if inline else None
            board_target = target if target and target.kind == "board" else None
            inferred = None
            if not source and equipment and not is_note(equipment) and _plain(equipment) != "reserva":
                inferred = nearest_panel(outlet.position.x, outlet.position.y, headings, frames[layout.name])
                source = inferred
            routes[outlet.id] = {
                "id": outlet.id, "code": outlet.code, "board_id": source.id if source else None,
                "downstream_board_id": board_target.id if board_target else None,
                "load": _load_name(equipment) if equipment else uses.get(normalize_code(board_target.code)) if board_target else None,
                "status": "traced" if source and target and not inferred else "label" if source and equipment else "pending",
                **({"confidence": "medium"} if inferred else {}),
                "evidence": [item.evidence() for item in (source, outlet, target) if item],
            }
        schedules = list(_schedules(labels, cells))
        diagram = {(source.id, headers): {} for source, _, _, _, headers, _, _ in schedules}
        for source, feed, target, load, headers, _, _ in schedules:
            if feed.kind == "outlet":
                diagram[source.id, headers][feed] = load
        aligned = Counter((source.id, headers) for source, feed, target, _, headers, _, _ in schedules if target and any(
            load and normalize_code(load.text) == normalize_code(feed.text)
            for load in diagram[source.id, headers].values()
        ))
        for source, feed, target, load, headers, capacity, capacity_refs in schedules:
            original_feed = feed
            diagram_label = None
            if target:
                references = diagram[source.id, headers]
                exact = [outlet for outlet, ref in references.items()
                         if ref and normalize_code(ref.text) == normalize_code(feed.text)]
                corresponding = exact[0] if len(exact) == 1 else None
                if not exact and aligned[source.id, headers] >= 2:
                    corresponding = _near_column(list(references), target.position.x, feed.height * 3)
                if corresponding:
                    feed, diagram_label = corresponding, references[corresponding]
            board_target = target if target and target.kind == "board" else None
            equipment = (load or target) if target is None or target.kind == "load" or load else None
            status = "label" if equipment or board_target else "pending"
            existing = routes.get(feed.id, {})
            if existing.get("status") == "traced":
                same_target = (board_target and board_codes.get(existing["downstream_board_id"]) == normalize_code(board_target.code)
                               or equipment and existing["load"] == _load_name(equipment.text))
                if same_target and capacity:
                    existing["capacidad_plano"] = capacity
                    existing["evidence"].extend(item.evidence() for item in capacity_refs)
                continue
            if existing.get("status") == "label" and not target and (
                    not existing.get("confidence") or not equipment):
                continue
            routes[feed.id] = {
                "id": feed.id, "code": f"Línea {feed.code}" if _NUMBERED_FEED.fullmatch(feed.code) else feed.code,
                "board_id": source.id, "downstream_board_id": board_target.id if board_target else None,
                "load": _load_name(equipment.text) if equipment else uses.get(normalize_code(board_target.code)) if board_target else None,
                "status": status, "evidence": [item.evidence() for item in dict.fromkeys(
                    (source, feed, original_feed, target, load, diagram_label, *headers, *capacity_refs)
                ) if item],
                **({"capacidad_plano": capacity} if capacity else {}),
            }
        topology["outlets"].extend(routes.values())

    codes = Counter(normalize_code(outlet["code"]) for outlet in topology["outlets"])
    circuits = []
    for outlet in topology["outlets"]:
        code = normalize_code(outlet["code"])
        label = outlet["load"]
        if outlet["status"] != "traced" or outlet["downstream_board_id"] or not label or codes[code] != 1:
            continue
        equipment = next((name for name, pattern in _LOADS if re.search(pattern, _plain(label))), "servicios")
        outlet["meter_code"] = code
        circuits.append({"raw_code": outlet["code"], "normalized_code": code, "friendly_name": label,
                         "floor_number": 1, "equipment_type": equipment,
                         "area_id": equipment if equipment not in {"refrigeracion", "bombeo"} else "servicios"})
    topology["inventory"] = collect_inventory(inventory_cells, descriptions, topology["outlets"])
    rows = extract_text(doc)
    circuit_rows = [row for row in rows if not is_note(row.text)]
    islands = segment(circuit_rows, _BOARD)
    # La red eléctrica va primero: el mapa por piso usa sus destinos deducidos para no dejar salidas sin destino.
    network = build_network(topology, rows)
    executive = build_executive(topology, circuit_rows, islands, _BOARD, frames, segments=layout_segments,
                                network=network)
    if save_evidence:
        save_evidence(gzip.compress(json.dumps(archive(doc, rows, islands), ensure_ascii=False).encode("utf-8"), compresslevel=3))
    apply_manager_copy(executive, islands)
    try:
        network["plano"] = plan_index(doc, rows, network)
    except Exception:  # El índice es complementario: un plano raro no debe impedir la red eléctrica.
        logger.exception("No se pudo indexar las secciones y objetos pegados del plano.")
    executive["red_electrica"] = network
    topology["red_electrica"] = network
    topology["executive"] = executive
    return topology, circuits
