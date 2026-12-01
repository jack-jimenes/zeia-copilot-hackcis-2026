"""Lectura de texto CAD, segmentación espacial y reconstrucción de columnas."""

from __future__ import annotations

import math
import re
from bisect import bisect_left, bisect_right
from collections import defaultdict
from dataclasses import asdict, dataclass
from hashlib import sha256
from statistics import median

from ezdxf.math import Matrix44, Vec3
from sklearn.cluster import DBSCAN
from sklearn.neighbors import NearestNeighbors

from app.core.config import settings
from app.services.plan_extractor import _plain, normalize_code

_BREAKER = re.compile(r"^\s*(?:[1234]\s*[x×]\s*)?\d+(?:[.,]\d+)?\s*a\b", re.I)
_GAUGE = re.compile(r"mm\s*[²2]|\bawg\b", re.I)
_CIRCUIT_NUMBER = re.compile(r"^(?:C\s*[-:]?\s*)?([1-9]\d{0,2}[A-Z]?)$", re.I)
_QUALIFIED_LINE = re.compile(r"^C\s*[-:]?\s*0*([1-9]\d{0,2}[A-Z]?)\s*-\s*([A-Z][A-Z0-9-]+)$", re.I)


def stable_id(*parts: object) -> str:
    return sha256(repr(parts).encode("utf-8")).hexdigest()[:24]


@dataclass
class CadText:
    id: str
    text: str
    x: float | None
    y: float | None
    rotation: float | None
    layer: str
    color: int
    true_color: int | None
    height: float
    kind: str
    space: str
    handle: str
    inserted_through: tuple[str, ...]
    definition: bool
    cluster: str | None = None


def _coordinate(value: float) -> float | None:
    return float(value) if math.isfinite(value) else None


def _walk(entities, space: str, definition: bool):
    # La matriz de INSERT lleva la geometría del bloque al sistema de su padre.
    stack = [(iter(entities), Matrix44(), None, None, (), frozenset())]
    while stack:
        iterator, transform, inherited_layer, inherited_color, path, ancestors = stack.pop()
        for entity in iterator:
            kind = entity.dxftype()
            if kind not in {"INSERT", "TEXT", "MTEXT", "ATTRIB", "ATTDEF"}:
                continue
            layer = entity.dxf.layer
            if layer == "0" and inherited_layer:
                layer = inherited_layer
            color = entity.dxf.color
            if color == 0 and inherited_color is not None:
                color = inherited_color
            handle = entity.dxf.handle or ""
            if kind == "INSERT":
                name = entity.dxf.name.casefold()
                instances = entity.multi_insert() if entity.mcount > 1 else (entity,)
                for index, instance in enumerate(instances):
                    branch = (*path, f"{handle}:{index}")
                    stack.append((iter(instance.attribs), transform, layer, color, branch, ancestors))
                    block = instance.block() if not definition and name not in ancestors else None
                    if block is not None:
                        stack.append((iter(block), instance.matrix44() @ transform, layer, color, branch, ancestors | {name}))
                continue
            # Los ATTDEF quedan en el archivo de definiciones y en sus instancias visibles de texto constante.
            if kind == "ATTDEF" and not definition and not entity.is_const:
                continue
            if kind == "MTEXT":
                position = entity.dxf.insert
                direction = entity.get_text_direction()
                height = entity.dxf.char_height
            else:
                _, anchor, _ = entity.get_placement()
                ocs = entity.ocs()
                position = ocs.to_wcs(anchor)
                direction = ocs.to_wcs(Vec3.from_deg_angle(entity.dxf.rotation))
                height = entity.dxf.height
            point = transform.transform(position)
            angle = transform.transform_direction(direction).angle_deg
            text = entity.plain_text()
            if kind in {"ATTRIB", "ATTDEF"} and entity.has_embedded_mtext_entity:
                text = entity.virtual_mtext_entity().plain_text()
            yield CadText(
                stable_id(space, definition, path, handle, kind, text), text, _coordinate(point.x), _coordinate(point.y),
                _coordinate(angle % 360), layer, color, entity.dxf.get("true_color"),
                abs(_coordinate(height) or 0), kind, space, handle, path, definition,
            )


def extract_text(doc) -> list[CadText]:
    rows = [row for layout in doc.layouts for row in _walk(layout, layout.name, False)]
    spaces = {layout.block_record.dxf.name.casefold() for layout in doc.layouts}
    for block in doc.blocks:
        if block.name.casefold() not in spaces:
            rows.extend(_walk(block, block.name, True))
    return rows


def _epsilon(positions, heights) -> float:
    if settings.CAD_CLUSTER_EPS is not None:
        return settings.CAD_CLUSTER_EPS
    if len(positions) < 2:
        return max(heights * 12, 1e-6)
    neighbors = NearestNeighbors(n_neighbors=2, algorithm="kd_tree").fit(positions)
    distances, _ = neighbors.kneighbors(positions)
    return max(float(median(distances[:, 1])) * 4, heights * 12, 1e-6)


def segment(rows: list[CadText], board_pattern):
    layouts = defaultdict(list)
    for row in rows:
        if not row.definition and row.x is not None and row.y is not None and row.text.strip():
            layouts[row.space].append(row)
    islands = []
    for layout, texts in layouts.items():
        positions = sorted({(row.x, row.y) for row in texts})
        eps = _epsilon(positions, median(row.height or 1 for row in texts))
        # Una sola coordenada por celda limita vecinos en zonas densas; se conservan todos los textos originales.
        size = eps / 6
        cells = defaultdict(list)
        for row in texts:
            cells[math.floor(row.x / size), math.floor(row.y / size)].append(row)
        keys = sorted(cells)
        labels = DBSCAN(eps=eps, min_samples=2, algorithm="kd_tree").fit_predict(
            [(x * size, y * size) for x, y in keys],
            sample_weight=[len(cells[key]) for key in keys],
        )
        clusters = defaultdict(list)
        for key, label in zip(keys, labels):
            if label != -1:
                clusters[int(label)].extend(cells[key])
        for index, group in sorted(clusters.items()):
            identity = stable_id(layout, index)
            combined = " ".join(_plain(row.text) for row in group)
            if re.search(r"montantes?|montante vertical|diagrama vertical", combined):
                kind = "montantes"
            elif re.search(r"media tension|diagrama general|subestacion", combined):
                kind = "general"
            elif any(board_pattern.match(row.text.strip()) for row in group):
                kind = "tablero"
            else:
                kind = "detalle"
            for row in group:
                row.cluster = identity
            islands.append({"id": identity, "tipo": kind, "layout": layout, "eps": eps, "rows": group})
    return islands


def _vertical(row: CadText) -> bool:
    return row.rotation is not None and 70 <= row.rotation % 180 <= 110


def column_index(rows: list[CadText]):
    layouts = defaultdict(list)
    for row in rows:
        if not row.definition and row.x is not None and row.y is not None:
            layouts[row.space].append(row)
    result = {}
    for layout, group in layouts.items():
        group.sort(key=lambda row: row.x)
        result[layout] = ([row.x for row in group], group)
    return result


def vertical_columns(island, board_pattern, classify, layout_index, board_codes):
    rows = island["rows"]
    unit = max(median(row.height or 1 for row in rows), 1e-6)
    tolerance = settings.CAD_COLUMN_TOLERANCE or unit * 2.5
    boards = [(board_pattern.match(row.text.strip()), row) for row in rows]
    headings = [(match[0], row) for match, row in boards if match]
    # La columna se asigna únicamente si tiene un encabezado inequívoco encima.
    numbers = [(match[1], row) for row in rows if (match := _CIRCUIT_NUMBER.fullmatch(row.text.strip()))]
    breakers = [row for row in rows if _BREAKER.match(row.text)]
    gauges = [row for row in rows if _GAUGE.search(row.text)]
    vertical = [row for row in rows if _vertical(row) and classify(row.text)]
    for load in vertical:
        # Los rótulos, números y llaves pueden quedar en islas distintas de una misma columna.
        # Solo se cruza esa separación si el número también identifica de forma explícita el tablero.
        xs, layout = layout_index[load.space]
        limit = settings.CAD_COLUMN_TOLERANCE or unit * 3.5
        band = layout[bisect_left(xs, load.x - limit):bisect_right(xs, load.x + limit)]
        refs = [(match, row) for row in band if 0 < row.y - load.y <= unit * 125
                and (match := _QUALIFIED_LINE.fullmatch(row.text.strip()))]
        anchored = []
        for match, ref in refs:
            code, suffix = match.groups()
            token = normalize_code(suffix)
            panels = [name for key, name in board_codes.items() if key == token or key.removeprefix("td") == token]
            tags = [row for row in band if load.y < row.y < ref.y and
                    _CIRCUIT_NUMBER.fullmatch(row.text.strip()) and normalize_code(row.text) == normalize_code(code)]
            if len(panels) != 1 or len(tags) != 1:
                continue
            tag = tags[0]
            amps = sorted((row for row in band if tag.y < row.y < ref.y and _BREAKER.match(row.text)),
                          key=lambda row: (row.y - tag.y, abs(row.x - tag.x)))
            cable = sorted((row for row in band if load.y - unit * 2 < row.y < tag.y and _GAUGE.search(row.text)),
                           key=lambda row: abs(row.x - load.x))
            if amps and cable and (len(cable) == 1 or
                    abs(cable[1].x - load.x) - abs(cable[0].x - load.x) >= unit / 2):
                anchored.append((panels[0], code, [load, tag, ref, amps[0], cable[0]]))
        if len(anchored) == 1:
            panel, number, (label, tag, reference, switch, cable) = anchored[0]
            yield load, panel, number, {"llave": switch, "numero": tag, "calibre": cable,
                                        "carga": label, "referencia": reference}, None
            continue
        nearby = sorted(((code, row) for code, row in numbers if abs(row.x - load.x) <= tolerance and
                         0 < row.y - load.y <= max(unit * 45, island["eps"] * 2)),
                        key=lambda pair: (abs(pair[1].x - load.x), pair[1].y - load.y))
        if not nearby or len(nearby) > 1 and abs(nearby[1][1].x - load.x) - abs(nearby[0][1].x - load.x) < tolerance / 3:
            yield load, None, None, {}, "El número de circuito no se distingue de las columnas vecinas."
            continue
        number, tag = nearby[0]
        neighbors = [row for code, row in numbers if code != number and abs(row.y - tag.y) <= unit
                     and tolerance < abs(row.x - tag.x) <= max(unit * 24, island["eps"] * 2)]
        switches = [row for row in breakers if abs(row.x - tag.x) <= tolerance and 0 < row.y - tag.y <= unit * 20]
        cables = [row for row in gauges if abs(row.x - tag.x) <= tolerance and load.y < row.y < tag.y]
        above = [(code, row) for code, row in headings if tag.y < row.y and abs(row.x - tag.x) <= unit * 60]
        codes = {normalize_code(code): code for code, _ in above}
        if len(codes) == 1 and neighbors and len(switches) == 1 and len(cables) == 1:
            yield load, next(iter(codes.values())), number, {"llave": switches[0], "numero": tag,
                                                            "calibre": cables[0], "carga": load}, None
        else:
            yield load, None, number, {}, "La columna carece de una llave, calibre o tablero inequívoco."


def archive(doc, rows, islands) -> dict:
    return {
        "textos": [asdict(row) for row in rows],
        "capas": [{"nombre": layer.dxf.name, "color": layer.dxf.color, "true_color": layer.dxf.get("true_color")}
                  for layer in doc.layers],
        "islas": [{**{key: value for key, value in island.items() if key != "rows"},
                    "textos": len(island["rows"])} for island in islands],
    }
