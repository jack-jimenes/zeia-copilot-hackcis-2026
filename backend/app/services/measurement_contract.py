"""Contrato de medición: cada punto de telemetría ubicado en el unifilar, con su estado de verificación.

Se arma solo a partir del grafo eléctrico del plano (``red_electrica``) y de los puntos del CSV de la sede,
así que sirve para cualquier DWG/DXF sin editar archivos a mano. Las claves siguen el formato acordado con
el agente conversacional (``aliases``, ``meter_id``, ``mapping_status``, ``verification_note``, ``meters``,
``unmetered_loads`` y ``validation_summary``); los textos van en español para el usuario.
"""
from __future__ import annotations

import re

from app.services.electrical_network import _index, energy_balance, label
from app.services.plan_extractor import _plain, normalize_code

CONTRACT_VERSION = 1

# Vocabulario eléctrico general: prefijos usuales de tableros y palabras de equipos. No depende de una sede.
_SYNONYMS = (
    (r"^tg(?!e)|llave general", ("tablero general", "llave general")),
    (r"^tge|^tde|emergencia", ("emergencia",)),
    (r"^tta|transferencia", ("transferencia", "tablero de transferencia")),
    (r"^tda\d|alumbrado|iluminacion", ("alumbrado", "iluminación", "luces")),
    (r"^tdt\d|tomacorriente", ("tomacorrientes", "enchufes")),
    (r"^t[d]?f|fuerza", ("fuerza",)),
    (r"tfaa|aire acondicionado|hvac|climatiz", ("aire acondicionado", "climatización", "aire central")),
    (r"chiller|enfriador", ("chiller", "enfriadora", "planta de frío", "aire central")),
    (r"umas?\b|umas?\d|manejadora", ("UMA", "manejadora de aire", "aire central")),
    (r"tfvm|ventilacion|extract", ("ventilación mecánica", "extractores", "ventiladores")),
    (r"bah[ps]?|bomba", ("bombas", "bombas de agua helada")),
    (r"\bups\b|^tdups", ("UPS", "energía estabilizada")),
)
_ORDINALS = {"primer": 1, "primero": 1, "segundo": 2, "tercer": 3, "tercero": 3, "cuarto": 4, "quinto": 5,
             "sexto": 6, "septimo": 7, "octavo": 8}


def _floor_alias(text: str) -> str | None:
    plain = _plain(text)
    if match := re.search(r"\b(" + "|".join(_ORDINALS) + r")\s+piso\b", plain):
        return f"piso {_ORDINALS[match[1]]}"
    if match := re.search(r"\b(\d{1,2})\s*(?:°|º|o|er|do|ro|to)?\.?\s*piso\b|\bpiso\s*(\d{1,2})\b", plain):
        return f"piso {match[1] or match[2]}"
    return None


def _aliases(point: dict, item: dict, network: dict) -> list[str]:
    nodes, feeders = _index(network)
    names = [point.get("name"), point.get("raw")]
    element = item.get("elemento")
    extra = []
    if item.get("tipo") == "alimentador" and element in feeders:
        feeder = feeders[element]
        names.append(feeder.get("equipo"))
        # La salida se nombra, pero su tablero de origen no le presta sinónimos (una enfriadora no es «tablero general»).
        extra.append(f"{feeder['codigo']} de {label(network, feeder['tablero_origen'])}")
    elif element in nodes:
        node = nodes[element]
        names += [node.get("codigo"), node.get("nombre") if node.get("nombre") != node.get("codigo") else None]
    if item.get("tipo") == "entrada_normal":
        names.append("red normal")
    elif item.get("tipo") == "entrada_emergencia":
        names += ["red de emergencia", "grupo electrógeno"]
    # Los prefijos de código (TG, TD-A, TTA…) se leen solo en el código del propio elemento, no en otros nombres.
    codes = [normalize_code(point.get("code") or "")]
    if element in nodes:
        codes.append(normalize_code(nodes[element]["codigo"]))
    words_text = " ".join(_plain(name or "") for name in names) + " " + " ".join(codes)
    names += extra
    for pattern, words in _SYNONYMS:
        by_code = [part for part in pattern.split("|") if part.startswith("^")]
        by_word = [part for part in pattern.split("|") if not part.startswith("^")]
        if (any(re.search(part, code) for part in by_code for code in codes if code)
                or any(re.search(part, words_text) for part in by_word)):
            names += words
    names += [_floor_alias(name) for name in names if name]
    seen, result = set(), []
    for name in names:
        clean = " ".join(str(name or "").split())
        if clean and _plain(clean) not in seen:
            seen.add(_plain(clean))
            result.append(clean)
    return result[:12]


def _status(item: dict) -> str:
    if not item.get("elemento"):
        return "unconfirmed"
    return "confirmed" if item.get("coincidencia") in {"exacta", "transferencia"} else "doubtful"


def _note(item: dict, point: dict, network: dict, meters: dict) -> str:
    if not item.get("elemento"):
        return item.get("motivo") or "No se encontró en el plano."
    _, feeders = _index(network)
    where = label(network, item["tablero"])
    if item.get("coincidencia") == "transferencia":
        side = "de emergencia" if item["tipo"] == "entrada_emergencia" else "normal"
        return f"Entrada {side} del tablero de transferencia {where}."
    if item.get("coincidencia") == "parcial":
        return (f"Se ubicó por coincidencia parcial del nombre «{point.get('raw') or point.get('name')}» "
                f"con {where}; conviene confirmarlo en campo.")
    if item["tipo"] == "alimentador":
        feeder = feeders[item["elemento"]]
        return f"El plano rotula «{feeder.get('equipo')}» en la salida {feeder['codigo']} de {where}."
    note = f"El código del punto coincide con {where} en el plano."
    if meter := meters.get(item["elemento"]):
        detail = ", ".join(part for part in (meter.get("equipo"), meter.get("transformador_corriente") and
                                             f"TC {meter['transformador_corriente']}") if part)
        note += f" Medidor dibujado: {detail}."
    return note


def _unmetered(network: dict, mapping: list[dict], energy: dict[str, float], period: str | None) -> dict | None:
    if not energy:
        return None
    balance = energy_balance(network, mapping, energy)
    boards = []
    for item in balance["balances"]:
        missing = item["energia_kwh"] - item["salidas_medidas_kwh"]
        boards.append({
            "board": item["nombre"], "energy_kwh": round(item["energia_kwh"]),
            "measured_outputs_kwh": round(item["salidas_medidas_kwh"]),
            "unmetered_kwh": round(max(missing, 0)),
            "unmetered_pct": round(100 * max(missing, 0) / item["energia_kwh"], 1) if item["energia_kwh"] else None,
            "outputs_without_meter": item["salidas_sin_medicion"],
            # Si las salidas suman más que el tablero, hay un medidor mal ubicado o un doble conteo.
            "status": item["estado"],
        })
    total = balance["total_sede_kwh"]
    consistent = [board for board in boards if board["status"] != "inconsistente"]
    unmetered = sum(board["unmetered_kwh"] for board in consistent)
    return {
        "period": period, "site_total_kwh": round(total),
        "unmetered_kwh": round(unmetered),
        "unmetered_pct": round(100 * unmetered / total, 1) if total else None,
        "method": ("Por cada tablero medido: su energía menos la de sus salidas medidas. "
                   "Se excluyen los tableros cuyas salidas suman más que él."),
        "boards": boards,
    }


def build_contract(network: dict, points: list[dict], mapping: list[dict],
                   energy: dict[str, float] | None = None, period: str | None = None) -> dict:
    """Une puntos del CSV, elementos del plano, medidores dibujados y energía sin medir en un solo contrato."""
    meters = {meter["elemento"]: meter for meter in network.get("medidores_plano", [])}
    nodes = []
    for point, item in zip(points, mapping):
        nodes.append({
            "id": item.get("elemento"),
            "meter_id": point.get("code"),
            "punto_csv": point.get("raw") or point.get("code"),
            "friendly_name": point.get("name"),
            "tablero": label(network, item["tablero"]) if item.get("tablero") else None,
            "role": item.get("rol"),
            "path": item.get("ruta") or [],
            "aliases": _aliases(point, item, network) if item.get("elemento") else
            [name for name in (point.get("name"), point.get("raw")) if name],
            "mapping_status": _status(item),
            "verification_note": _note(item, point, network, meters),
        })
    by_element = {item["elemento"]: point.get("code") for point, item in zip(points, mapping) if item.get("elemento")}
    drawn = [{
        "meter_id": by_element.get(meter["elemento"]),
        "element": label(network, meter["elemento"]),
        "model": meter.get("equipo"), "ct": meter.get("transformador_corriente"),
        "main_breaker": meter.get("interruptor_general"),
        "in_plan": True, "has_telemetry": meter["elemento"] in by_element,
    } for meter in network.get("medidores_plano", [])]
    telemetry_only = [{
        "meter_id": node["meter_id"], "element": node["tablero"], "model": None, "ct": None, "main_breaker": None,
        "in_plan": False, "has_telemetry": True,
    } for node, item in zip(nodes, mapping) if item.get("elemento") and item["elemento"] not in meters]
    unmetered = _unmetered(network, mapping, energy or {}, period)
    for board in (unmetered or {}).get("boards", []):
        if board["status"] != "inconsistente":
            continue
        for node in nodes:
            if node["tablero"] == board["board"] and node["role"] != "submedidor":
                node["mapping_status"] = "doubtful"
                node["verification_note"] += (
                    f" Ojo: en {period} sus salidas medidas suman {board['measured_outputs_kwh']:,} kWh, más que los "
                    f"{board['energy_kwh']:,} kWh del tablero; revisar este medidor, su TC o qué salidas cuelgan de él.")
    statuses = [node["mapping_status"] for node in nodes]
    return {
        "version": CONTRACT_VERSION,
        "source": "Diagrama unifilar (DWG/DXF) de la sede y puntos de su telemetría",
        "nodes": nodes,
        "meters": drawn + telemetry_only,
        "unmetered_loads": unmetered,
        "validation_summary": {
            "points": len(nodes),
            "confirmed": statuses.count("confirmed"),
            "doubtful": statuses.count("doubtful"),
            "unconfirmed": statuses.count("unconfirmed"),
            "meters_in_plan": len(drawn),
            "points_with_drawn_meter": sum(meter["has_telemetry"] for meter in drawn),
            "unmetered_pct": unmetered["unmetered_pct"] if unmetered else None,
            "period": period,
        },
    }
