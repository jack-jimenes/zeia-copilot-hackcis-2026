"""Red eléctrica explícita leída del diagrama unifilar.

Convierte los textos y los cuadros que ya reconoce el importador CAD en un grafo con
fuentes (red, transformadores y grupo electrógeno), tableros, alimentadores y equipos de
medición dibujados. Cada relación conserva la regla y la evidencia del plano que la respaldan.
Con ese grafo se ubican los puntos de telemetría y se verifica el balance de energía por tablero.
"""

from __future__ import annotations

import math
import re
from collections import defaultdict

from app.services.plan_extractor import _plain, normalize_code

NETWORK_VERSION = 2

_TRANSFORMER_LEGEND = re.compile(
    r"TRANSFORMACI[OÓ]N\s+(TR\s*-?\s*\d+)\s*,\s*(\d+(?:[.,]\d+)?)\s*kVA\s*,?\s*(.*)$", re.I)
_TRANSFORMER_TAG = re.compile(r"^TR\s*-?\s*(\d+)$", re.I)
_KVA = re.compile(r"^(\d+(?:[.,]\d+)?)\s*kVA\.?$", re.I)
_GRID = re.compile(r"MEDIA\s+TENSI[OÓ]N\s+(\d+(?:[.,]\d+)?)\s*kV", re.I)
_GENERATOR = re.compile(r"GRUPO\s+ELECTR[OÓ]GENO", re.I)
_KW = re.compile(r"(\d+(?:[.,]\d+)?)\s*kW", re.I)
_METER = re.compile(r"^\s*[EC]\s*\.\s*M\s*\.?\s*$", re.I)
_METER_MODEL = re.compile(r"^\(?\s*PM\s*-?\s*(\d{3,4})\s*\)?$", re.I)
_CT = re.compile(r"^\s*(?:\d\s*T/C\s*)?(\d{2,4})\s*/\s*5\s*A\s*$", re.I)
_MAIN_BREAKER = re.compile(r"^\s*I\s*\.\s*G\s*\.?\s*$", re.I)
_RATING = re.compile(r"^\s*3\s*[xX]\s*(\d+)\s*A\s*$")
_INSTALLED = re.compile(r"C\.?\s*I\.?\s*\(\s*kW\s*\)\s*=\s*(\d+(?:[.,]\d+)?)", re.I)
_DEMAND = re.compile(r"M\.?\s*D\.?\s*\(\s*kW\s*\)\s*=\s*(\d+(?:[.,]\d+)?)", re.I)
_TITLE = re.compile(r"^TABLERO\s+EL[EÉ]CTRICO\s+([A-Z]{2,4}(?:\s*-\s*[A-Z0-9]+)+)", re.I)
_SUB_BOARD = re.compile(r"^SUB\s*-?\s*(?:TD\s*-?\s*)?(T[GD]E?\s*-\s*[A-Z0-9]+(?:-[A-Z0-9]+)*)\s*$", re.I)
_BOARD_CELL = re.compile(r"^(?:SUB\s*-?\s*)?T[DGF][A-Z]{0,3}\s*-\s*[A-Z0-9]+(?:-[A-Z0-9]+)*$", re.I)
_DRY_TRANSFORMER = re.compile(r"TRANSFORMADOR\s+TIPO\s+SECO", re.I)
_TRANSFER = re.compile(r"TRANSFERENCIA", re.I)
_EQUIPMENT_TAG = re.compile(r"^Aire acondicionado · AA-\d+$")


def _number(value: str) -> float:
    return float(value.replace(",", "."))


def _rows(rows) -> list[tuple[str, float, float, float, str]]:
    result = []
    for row in rows:
        if getattr(row, "definition", False) or row.x is None or row.y is None:
            continue
        for index, line in enumerate(str(row.text).splitlines() or [""]):
            text = " ".join(line.split())
            if text:
                height = abs(row.height or 1) or 1
                result.append((text, float(row.x), float(row.y) - index * height, height, row.space))
    return result


def _evidence(text: str, x: float, y: float, space: str) -> dict:
    return {"texto": text, "x": round(x, 2), "y": round(y, 2), "espacio": space}


def _near(rows, pattern, x, y, space, radius, *, below_only=False):
    best = None
    for text, rx, ry, _, rspace in rows:
        if rspace != space or not pattern.search(text):
            continue
        if below_only and ry > y:
            continue
        distance = math.hypot(rx - x, ry - y)
        if distance <= radius and (best is None or distance < best[0]):
            best = (distance, text, rx, ry)
    return best


def _kind(code: str) -> str:
    if code.startswith("sub"):
        return "subtablero"
    if re.fullmatch(r"tgtr\d+", code):
        return "general"
    if re.fullmatch(r"tgetr\d+", code):
        return "general_emergencia"
    if code.startswith("tta"):
        return "transferencia"
    if code == "tge":
        return "grupo_electrogeno"
    return "distribucion"


def _suffix(code: str) -> str | None:
    match = re.search(r"tr(\d+)$", code)
    return match[1] if match else None


def build_network(topology: dict, cad_rows) -> dict:
    """Construye el grafo eléctrico a partir del resultado del importador y los textos CAD."""
    rows = _rows(cad_rows)
    boards_by_label = {board["id"]: board for board in topology.get("boards", [])}
    board_positions: dict[str, list[tuple[float, float, str]]] = defaultdict(list)
    boards: dict[str, dict] = {}

    def add_board(code_text: str, *, name: str | None = None, x=None, y=None, space=None, rule=None) -> dict:
        code = normalize_code(code_text)
        board = boards.get(code)
        if board is None:
            board = boards[code] = {"id": code, "codigo": code_text.strip().upper().replace(" ", ""),
                                    "nombre": name or code_text.strip(), "tipo": _kind(code),
                                    "alimentado_por": None, "via": None, "confianza": None, "regla": None,
                                    "evidencia": []}
            if rule:
                board["regla_deteccion"] = rule
        if x is not None:
            board_positions[code].append((x, y, space))
            if len(board["evidencia"]) < 3:
                board["evidencia"].append(_evidence(code_text, x, y, space))
        return board

    for label in topology.get("boards", []):
        evidence = label.get("evidence") or {}
        code = label["code"]
        if code.upper().startswith("TABLERO"):
            continue
        add_board(code, name=label.get("name"), x=evidence.get("x"), y=evidence.get("y"), space=evidence.get("layout"))

    # Fuentes de energía.
    sources: dict[str, dict] = {}
    grid = next(((m, text, x, y, s) for text, x, y, _, s in rows if (m := _GRID.search(text))), None)
    sources["red"] = {"id": "red", "tipo": "red", "codigo": "RED",
                      "nombre": f"Red de media tensión {grid[0][1]} kV" if grid else "Red de distribución",
                      "evidencia": [_evidence(grid[1], grid[2], grid[3], grid[4])] if grid else []}
    for text, x, y, _, space in rows:
        if match := _TRANSFORMER_LEGEND.search(text):
            number = re.sub(r"\D", "", match[1])
            sources.setdefault(f"tr{number}", {
                "id": f"tr{number}", "tipo": "transformador", "codigo": f"TR-{number}",
                "nombre": f"Transformador TR-{number}", "kva": _number(match[2]),
                "tension": match[3].strip(" .") or None, "alimentado_por": "red",
                "evidencia": [_evidence(text, x, y, space)],
            })
    for text, x, y, _, space in rows:
        if not (match := _TRANSFORMER_TAG.match(text)):
            continue
        identity = f"tr{match[1]}"
        kva = next((_number(m[1]) for t, rx, ry, _, rs in rows if rs == space and (m := _KVA.match(t))
                    and abs(rx - x) <= 15 and 0 < ry - y <= 70), None)
        if identity in sources:
            sources[identity]["evidencia"].append(_evidence(text, x, y, space))
            sources[identity]["kva"] = sources[identity]["kva"] or kva
            continue
        sources[identity] = {"id": identity, "tipo": "transformador", "codigo": f"TR-{match[1]}",
                             "nombre": f"Transformador TR-{match[1]}", "kva": kva, "tension": None,
                             "alimentado_por": "red", "evidencia": [_evidence(text, x, y, space)]}
    generator_row = next(((text, x, y, s) for text, x, y, _, s in rows if _GENERATOR.search(text)
                          and len(text) < 40), None)
    if generator_row:
        text, x, y, space = generator_row
        power = _near(rows, _KW, x, y, space, 15, below_only=True)
        sources["ge"] = {"id": "ge", "tipo": "generador", "codigo": "GE", "nombre": "Grupo electrógeno",
                         "kw": _number(_KW.search(power[1])[1]) if power else None,
                         "evidencia": [_evidence(text, x, y, space)] + ([_evidence(power[1], power[2], power[3], space)] if power else [])}

    titles = {normalize_code(m[1]): (m[1], x, y, s) for text, x, y, _, s in rows if (m := _TITLE.match(text))}
    if "tge" in titles and "ge" in sources:
        text, x, y, space = titles["tge"]
        board = add_board(text, name="Tablero del grupo electrógeno", x=x, y=y, space=space, rule="título del tablero")
        board.update(alimentado_por="ge", confianza="alta", regla="El título del tablero se ubica en el esquema del grupo electrógeno.")

    # Tablero general por transformador: TG-TRn se alimenta de TR-n.
    tags = [e for source in sources.values() if source["tipo"] == "transformador"
            for e in source["evidencia"] if _TRANSFORMER_TAG.match(e["texto"])]
    mv_labels = {normalize_code(text) for text, x, y, _, s in rows
                 if any(s == e["espacio"] and math.hypot(x - e["x"], y - e["y"]) <= 120 for e in tags)}
    for code, board in boards.items():
        suffix = _suffix(code)
        if board["tipo"] == "general" and suffix and f"tr{suffix}" in sources:
            confirmed = code in mv_labels
            board.update(alimentado_por=f"tr{suffix}", confianza="alta" if confirmed else "media",
                         regla=("El diagrama de media tensión rotula la salida del transformador con este tablero."
                                if confirmed else "Nomenclatura TG-TRn: tablero general del transformador TR-n."))

    # Transferencia automática: entrada normal desde TG-TRn, emergencia desde el grupo y salida a TGE-TRn.
    transfers = {}
    for code, board in boards.items():
        suffix = _suffix(code)
        if board["tipo"] != "transferencia" or not suffix:
            continue
        normal = f"tgtr{suffix}" if f"tgtr{suffix}" in boards else None
        emergency = "tge" if "tge" in boards else "ge" if "ge" in sources else None
        position = board_positions[code][0] if board_positions[code] else None
        described = bool(position and _near(rows, _TRANSFER, position[0], position[1], position[2], 20))
        board.update(alimentado_por=normal, entrada_emergencia=emergency, confianza="alta" if described else "media",
                     regla=("Tablero de transferencia automática: entrada normal desde la barra del tablero general "
                            "del mismo transformador y entrada de emergencia desde el grupo electrógeno."))
        transfers[suffix] = code
    for code, board in boards.items():
        suffix = _suffix(code)
        if board["tipo"] == "general_emergencia" and suffix in transfers:
            board.update(alimentado_por=transfers[suffix], confianza="alta",
                         regla="El tablero general de emergencia recibe la salida de la transferencia automática.")

    # Alimentadores leídos por el importador.
    feeders: dict[tuple[str, str], dict] = {}
    for outlet in topology.get("outlets", []):
        source_label = boards_by_label.get(outlet.get("board_id"))
        if not source_label:
            continue
        source = normalize_code(source_label["code"])
        if source not in boards:
            continue
        target_label = boards_by_label.get(outlet.get("downstream_board_id"))
        target = normalize_code(target_label["code"]) if target_label else None
        code = outlet["code"]
        key = (source, normalize_code(code))
        position = next(((e["x"], e["y"], e["layout"]) for e in outlet.get("evidence", [])
                         if normalize_code(e.get("text", "")) == normalize_code(code)), None)
        unit = next((h for text, rx, ry, h, rs in rows if position and rs == position[2]
                     and abs(rx - position[0]) < 1e-6 and abs(ry - position[1]) < 1e-6), 1.5)
        load = outlet.get("load")
        feeder = {
            "id": f"{source}:{normalize_code(code)}", "tablero_origen": source, "codigo": code,
            "destino": target if target in boards else None, "equipo": None if _EQUIPMENT_TAG.match(load or "") else load,
            "capacidad_plano": outlet.get("capacidad_plano"), "estado": outlet.get("status"),
            "confianza": "alta" if outlet.get("status") in {"traced", "label"} and (target or load) else "baja",
            "regla": "Cuadro de alimentadores del tablero" if target else None, "_pos": position, "_unit": unit,
        }
        if key not in feeders or (feeders[key]["destino"] is None and feeder["destino"]):
            feeders[key] = feeder

    # Destino rotulado debajo de una salida cuya celda de alimentador está vacía.
    for feeder in feeders.values():
        if feeder["destino"] or not feeder["_pos"]:
            continue
        x, y, space = feeder["_pos"]
        unit = feeder["_unit"]
        cells = sorted(((abs(rx - x), y - ry, text, rx, ry) for text, rx, ry, h, rs in rows
                        if rs == space and _BOARD_CELL.match(text) and normalize_code(text) in boards
                        and abs(rx - x) <= 3 * unit and 0 < y - ry <= 45 * unit), key=lambda item: item[:2])
        if cells:
            _, _, text, rx, ry = cells[0]
            feeder.update(destino=normalize_code(text), confianza="media",
                          regla="Columna del cuadro de alimentadores alineada con la salida (sin código de alimentador).")
            feeder.setdefault("evidencia_extra", []).append(_evidence(text, rx, ry, space))

    # Subtableros "SUB…" que llevan el nombre del tablero que los alimenta.
    subs = defaultdict(list)
    for text, x, y, _, space in rows:
        if match := _SUB_BOARD.match(text):
            subs[normalize_code(match[1])].append((text, x, y, space))
    for parent, headers in subs.items():
        if parent not in boards:
            continue
        free = [feeder for feeder in feeders.values() if feeder["tablero_origen"] == parent
                and not feeder["destino"] and not feeder["equipo"] and feeder["_pos"]]
        if not free:
            continue
        pairs = sorted(((math.hypot(f["_pos"][0] - h[1], f["_pos"][1] - h[2]) if f["_pos"][2] == h[3] else math.inf, f, h)
                        for f in free for h in headers), key=lambda item: item[0])
        distance, feeder, header = pairs[0]
        if not math.isfinite(distance):
            continue
        text, x, y, space = header
        board = add_board(text, name=f"Subtablero alimentado desde {boards[parent]['codigo']}", x=x, y=y, space=space,
                          rule="rótulo SUB del tablero de origen")
        dry = _near(rows, _DRY_TRANSFORMER, x, y, space, 160)
        via = None
        if dry:
            kva = _near(rows, _KVA, dry[2], dry[3], space, 6, below_only=True)
            via = "Transformador tipo seco" + (f" {kva[1].rstrip('.')}" if kva else "")
        board.update(alimentado_por=parent, via=via, confianza="media",
                     regla=f"Única salida libre de {boards[parent]['codigo']} y el subtablero lleva su nombre.")
        feeder.update(destino=board["id"], confianza="media", regla=board["regla"])

    # Origen de cada tablero según los alimentadores.
    for feeder in feeders.values():
        target = boards.get(feeder["destino"] or "")
        if target and not target["alimentado_por"]:
            target.update(alimentado_por=feeder["tablero_origen"], via=target["via"] or f"Alimentador {feeder['codigo']}",
                          confianza=feeder["confianza"], regla=feeder["regla"] or "Cuadro de alimentadores del tablero")

    # Datos de diseño y equipos de medición dibujados junto al interruptor general.
    anchors = []
    for code, positions in board_positions.items():
        if boards[code]["tipo"] in {"general", "general_emergencia", "transferencia", "subtablero"}:
            anchors.extend((code, x, y, space) for x, y, space in positions)
    if "ge" in sources and sources["ge"]["evidencia"]:
        e = sources["ge"]["evidencia"][0]
        anchors.append(("ge", e["x"], e["y"], e["espacio"]))
    for code, x, y, space in anchors:
        board = boards.get(code)
        if board is None:
            continue
        installed = _near(rows, _INSTALLED, x, y, space, 20)
        demand = _near(rows, _DEMAND, x, y, space, 20)
        if installed and "potencia_instalada_kw" not in board:
            board["potencia_instalada_kw"] = _number(_INSTALLED.search(installed[1])[1])
        if demand and "maxima_demanda_kw" not in board:
            board["maxima_demanda_kw"] = _number(_DEMAND.search(demand[1])[1])

    meters = []
    for text, x, y, _, space in rows:
        if not _METER.match(text):
            continue
        # El equipo de medición va en la acometida, debajo del rótulo del tablero que mide.
        candidates = [(math.hypot(ax - x, ay - y), code) for code, ax, ay, aspace in anchors
                      if aspace == space and ay >= y - 5]
        candidates = [item for item in candidates if item[0] <= 130]
        if not candidates:
            continue
        _, owner = min(candidates)
        model = _near(rows, _METER_MODEL, x, y, space, 20)
        ct = _near(rows, _CT, x, y, space, 30)
        breaker = _near(rows, _MAIN_BREAKER, x, y, space, 40)
        rating = _near(rows, _RATING, breaker[2], breaker[3], space, 5, below_only=True) if breaker else None
        meter = {
            "id": f"em:{owner}", "elemento": owner,
            "tipo_elemento": "fuente" if owner in sources else "tablero",
            "equipo": f"PM {_METER_MODEL.match(model[1])[1]}" if model else "Equipo de medición (E.M.)",
            "transformador_corriente": f"{_CT.match(ct[1])[1]}/5 A" if ct else None,
            "interruptor_general": f"3x{_RATING.match(rating[1])[1]} A" if rating else None,
            "evidencia": [_evidence(text, x, y, space)] + [
                _evidence(item[1], item[2], item[3], space) for item in (model, ct, rating) if item],
        }
        if not any(existing["id"] == meter["id"] for existing in meters):
            meters.append(meter)
            if owner in boards:
                board = boards[owner]
                board["medidor_plano"] = meter["id"]
                if meter["interruptor_general"]:
                    board["interruptor_general"] = meter["interruptor_general"]
                # Algunos planos ubican la potencia instalada junto a la acometida y no junto al rótulo.
                installed = _near(rows, _INSTALLED, x, y, space, 70)
                demand = _near(rows, _DEMAND, x, y, space, 70)
                if installed and "potencia_instalada_kw" not in board:
                    board["potencia_instalada_kw"] = _number(_INSTALLED.search(installed[1])[1])
                if demand and "maxima_demanda_kw" not in board:
                    board["maxima_demanda_kw"] = _number(_DEMAND.search(demand[1])[1])

    feeder_list = []
    for feeder in feeders.values():
        feeder.pop("_pos", None)
        feeder.pop("_unit", None)
        feeder_list.append(feeder)
    connected = sum(1 for board in boards.values() if board["alimentado_por"])
    return {
        "version": NETWORK_VERSION,
        "fuentes": list(sources.values()),
        "tableros": sorted(boards.values(), key=lambda board: (board["tipo"] != "general", board["id"])),
        "alimentadores": sorted(feeder_list, key=lambda feeder: feeder["id"]),
        "medidores_plano": meters,
        "resumen": {
            "transformadores": sum(1 for s in sources.values() if s["tipo"] == "transformador"),
            "generadores": sum(1 for s in sources.values() if s["tipo"] == "generador"),
            "tableros": len(boards), "tableros_con_origen": connected,
            "alimentadores": len(feeder_list),
            "alimentadores_con_destino": sum(1 for f in feeder_list if f["destino"] or f["equipo"]),
            "medidores_en_plano": len(meters),
        },
    }


# --- Consultas sobre el grafo -------------------------------------------------------------

def _index(network: dict) -> tuple[dict, dict]:
    nodes = {source["id"]: source for source in network.get("fuentes", [])}
    nodes.update({board["id"]: board for board in network.get("tableros", [])})
    feeders = {feeder["id"]: feeder for feeder in network.get("alimentadores", [])}
    return nodes, feeders


def label(network: dict, node_id: str | None) -> str:
    nodes, _ = _index(network)
    node = nodes.get(node_id or "")
    if not node:
        return node_id or "origen no identificado"
    if node.get("tipo") == "transformador":
        return f"{node['codigo']}" + (f" ({node['kva']:g} kVA)" if node.get("kva") else "")
    if node.get("tipo") == "generador":
        return "Grupo electrógeno" + (f" ({node['kw']:g} kW)" if node.get("kw") else "")
    if node.get("tipo") == "red":
        return node["nombre"]
    return node["codigo"]


def path_to(network: dict, node_id: str) -> list[str]:
    nodes, _ = _index(network)
    path, seen = [], set()
    current = node_id
    while current and current not in seen and current in nodes:
        seen.add(current)
        path.append(current)
        current = nodes[current].get("alimentado_por")
    return list(reversed(path))


def find(network: dict, text: str) -> tuple[str, str] | None:
    """Ubica un tablero, fuente o equipo mencionado en un texto libre."""
    words = normalize_code(text)
    nodes, feeders = _index(network)
    aliases = []
    for node_id, node in nodes.items():
        aliases.append((normalize_code(node["codigo"]), "nodo", node_id))
    for feeder_id, feeder in feeders.items():
        if feeder.get("equipo"):
            aliases.append((normalize_code(feeder["equipo"]), "alimentador", feeder_id))
    for alias, kind, identity in sorted(aliases, key=lambda item: -len(item[0])):
        if len(alias) >= 3 and alias in words:
            return kind, identity
    if re.search(r"generador|grupo electrogeno", _plain(text)) and "ge" in nodes:
        return "nodo", "ge"
    return None


def map_measurements(network: dict, points: list[dict]) -> list[dict]:
    """Relaciona los puntos de telemetría con el elemento del unifilar que miden."""
    nodes, feeders = _index(network)
    aliases = []
    for node_id, node in nodes.items():
        if node.get("tipo") in {"red", "transformador", "generador"}:
            continue
        aliases.append((normalize_code(node["codigo"]), "tablero", node_id))
    for feeder_id, feeder in feeders.items():
        if feeder.get("equipo"):
            aliases.append((normalize_code(feeder["equipo"]), "alimentador", feeder_id))
    aliases.sort(key=lambda item: -len(item[0]))
    meters = {meter["elemento"]: meter for meter in network.get("medidores_plano", [])}
    result = []
    for point in points:
        code = normalize_code(point.get("code") or "")
        names = [code, *(normalize_code(point.get(key) or "") for key in ("name", "raw"))]
        target, match = None, None
        transfer = next((node_id for node_id, node in nodes.items() if node.get("tipo") == "transferencia"
                         and any(normalize_code(node["codigo"]) in name or name.startswith("tta") for name in names)), None)
        if transfer and any("emergencia" in name for name in names):
            target, match = ("entrada_emergencia", transfer), "transferencia"
        elif transfer and any("normal" in name for name in names):
            target, match = ("entrada_normal", transfer), "transferencia"
        if target is None:
            for alias, kind, identity in aliases:
                if len(alias) >= 3 and any(alias == name for name in names):
                    target, match = (kind, identity), "exacta"
                    break
        if target is None:
            for alias, kind, identity in aliases:
                if len(alias) >= 4 and any(alias in name for name in names if name):
                    target, match = (kind, identity), "parcial"
                    break
        if target is None:
            result.append({"punto": point.get("code"), "nombre": point.get("name"), "elemento": None,
                           "rol": "sin ubicar", "motivo": "El nombre del punto no coincide con un tablero o equipo del plano."})
            continue
        kind, identity = target
        node_id = feeders[identity]["tablero_origen"] if kind == "alimentador" else identity
        node = nodes[node_id]
        if kind in {"entrada_normal", "entrada_emergencia"}:
            role = "transferencia"
        elif kind == "tablero" and node.get("tipo") == "general":
            role = "principal"
        elif kind == "tablero" and node.get("tipo") == "general_emergencia":
            role = "general de emergencia"
        else:
            role = "submedidor"
        result.append({
            "punto": point.get("code"), "nombre": point.get("name"), "tipo": kind,
            "elemento": identity, "tablero": node_id, "rol": role, "coincidencia": match,
            "nivel": max(len(path_to(network, node_id)) - 1, 0),
            "ruta": [label(network, item) for item in path_to(network, node_id)] + (
                [feeders[identity]["codigo"]] if kind == "alimentador" else []),
            "medidor_en_plano": meters[identity]["equipo"] if kind == "tablero" and identity in meters else None,
        })
    return result


def _children(network: dict, node_id: str) -> list[tuple[str, str]]:
    nodes, feeders = _index(network)
    children = []
    for feeder in feeders.values():
        if feeder["tablero_origen"] == node_id:
            children.append(("alimentador", feeder["id"]))
    for other_id, node in nodes.items():
        if node.get("alimentado_por") == node_id and node.get("tipo") in {"transferencia", "general_emergencia"} \
                and not any(f["destino"] == other_id for f in feeders.values()):
            children.append(("tablero", other_id))
    return children


def energy_balance(network: dict, mapping: list[dict], energy: dict[str, float]) -> dict:
    """Compara la energía de cada tablero medido con la suma de sus salidas medidas."""
    nodes, feeders = _index(network)
    measured_node: dict[str, float] = defaultdict(float)
    measured_feeder: dict[str, float] = {}
    points_node: dict[str, list[str]] = defaultdict(list)
    for item in mapping:
        value = energy.get(item.get("punto") or "")
        if value is None or not item.get("elemento"):
            continue
        if item["tipo"] == "alimentador":
            measured_feeder[item["elemento"]] = value
        elif item["tipo"] == "entrada_emergencia":
            continue
        else:
            measured_node[item["elemento"]] += value
            points_node[item["elemento"]].append(item["punto"])

    def value_of(kind: str, identity: str) -> float | None:
        if kind == "alimentador":
            if identity in measured_feeder:
                return measured_feeder[identity]
            destination = feeders[identity].get("destino")
            sharing = [f for f in feeders.values() if f.get("destino") == destination]
            return measured_node.get(destination) if destination and len(sharing) == 1 else None
        return measured_node.get(identity)

    def name_of(kind: str, identity: str) -> str:
        if kind == "alimentador":
            feeder = feeders[identity]
            target = feeder.get("destino")
            return f"{feeder['codigo']} → {label(network, target) if target else feeder.get('equipo') or 'sin destino'}"
        return label(network, identity)

    balances = []
    for node_id, parent_value in measured_node.items():
        children = _children(network, node_id)
        if not children:
            continue
        children = [(kind, identity) for kind, identity in children if kind != "alimentador"
                    or _plain(feeders[identity].get("equipo") or "") != "reserva" or feeders[identity].get("destino")]
        values = [(name_of(kind, identity), value_of(kind, identity)) for kind, identity in children]
        known = [(name, value) for name, value in values if value is not None]
        if not known:
            continue
        total = sum(value for _, value in known)
        ratio = total / parent_value if parent_value else None
        status = ("sin dato" if ratio is None else "inconsistente" if ratio > 1.05
                  else "cuadra" if ratio >= .9 else "parcial")
        balances.append({
            "tablero": node_id, "nombre": label(network, node_id), "energia_kwh": round(parent_value, 1),
            "salidas_medidas_kwh": round(total, 1), "cobertura_pct": round(ratio * 100, 1) if ratio is not None else None,
            "estado": status,
            "salidas_medidas": [{"salida": name, "energia_kwh": round(value, 1)} for name, value in known],
            "salidas_sin_medicion": [name for name, value in values if value is None],
        })
    roots, duplicated = [], []
    for node_id in measured_node:
        ancestors = path_to(network, node_id)[:-1]
        measured_ancestors = [a for a in ancestors if a in measured_node]
        if measured_ancestors:
            # Solo se advierte cuando un tablero general queda dentro de otro medidor general.
            if nodes[node_id].get("tipo") in {"general", "general_emergencia", "transferencia", "subtablero"}:
                duplicated.append({"tablero": node_id, "incluido_en": measured_ancestors[0]})
        else:
            roots.append(node_id)
    return {
        "balances": sorted(balances, key=lambda item: item["tablero"]),
        "total_sede_kwh": round(sum(measured_node[node] for node in roots), 1),
        "puntos_raiz": roots,
        "contenidos_en_otro_medidor": duplicated,
    }
