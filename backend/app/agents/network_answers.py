"""Respuestas del copiloto sobre el diagrama unifilar, sus puntos de medición y el balance de energía."""
from __future__ import annotations

import re
import unicodedata

from app.services.electrical_network import energy_balance, find, label, map_measurements, path_to

MONTHS = ("enero", "febrero", "marzo", "abril", "mayo", "junio",
          "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre")
SOURCE = "Diagrama unifilar (DWG/DXF) y telemetría de la sede"
_ASKS = re.compile(
    r"unifilar|diagrama|topolog|punto[s]? (?:principal(?:es)? )?de medicion|medidor|medicion(?:es)? principal|"
    r"submedid|analizador|que se mide|que no se mide|sin medicion|de donde (?:se )?(?:alimenta|viene)|"
    r"(?:se )?alimenta(?:do)?|aguas arriba|cuelga|conectad|transformador|grupo electrogeno|transferencia|"
    r"balance|cuadra|doble conteo|cobertura de medicion|tablero general|tableros generales|acometida"
)


def _words(text: str) -> str:
    return "".join(ch for ch in unicodedata.normalize("NFD", text.lower()) if not unicodedata.combining(ch))


def asks_network(question: str) -> bool:
    return bool(_ASKS.search(_words(question)))


def _period(ym: str) -> str:
    return f"{MONTHS[int(ym[5:7]) - 1]} de {ym[:4]}"


def _kwh(value: float) -> str:
    return f"{value:,.0f} kWh"


def _pretty(name: str | None) -> str:
    if not name:
        return ""
    if name.isupper():
        name = re.sub(r"(?<=[A-Z])(?=\d)", " ", name).capitalize()
    return name


def _reply(text: str, topic: str = "network", period: str | None = None) -> dict:
    return {"text": text, "topic": topic, "period": period, "guide": None, "options": [], "source": SOURCE}


def _points(data: dict) -> list[dict]:
    return [{"code": row.get("normalized_code"), "name": row.get("friendly_name"), "raw": row.get("raw_code")}
            for row in data.get("catalog", [])]


def _overview(network: dict) -> str:
    sources = {source["id"]: source for source in network["fuentes"]}
    boards = {board["id"]: board for board in network["tableros"]}
    lines = []
    grid = sources.get("red", {}).get("nombre", "la red")
    mains = [board for board in boards.values() if board["tipo"] == "general"]
    parts = []
    for board in mains:
        source = sources.get(board.get("alimentado_por") or "")
        detail = f" (potencia instalada {board['potencia_instalada_kw']:,.0f} kW)" if board.get("potencia_instalada_kw") else ""
        parts.append(f"**{label(network, source['id']) if source else 'origen no dibujado'} → {board['codigo']}**{detail}")
    lines.append(f"Según el unifilar, la sede se alimenta desde {grid} y reparte la energía así: " + "; ".join(parts) + ".")
    for board in boards.values():
        if board["tipo"] == "transferencia":
            normal = boards.get(board.get("alimentado_por") or "")
            output = next((b for b in boards.values() if b.get("alimentado_por") == board["id"]), None)
            generator = next((source for source in sources.values() if source["tipo"] == "generador"), None)
            backup = "el grupo electrógeno" + (f" de {generator['kw']:g} kW" if generator and generator.get("kw") else "")
            if board.get("entrada_emergencia") in boards:
                backup += f" (tablero {boards[board['entrada_emergencia']]['codigo']})"
            lines.append(f"La transferencia automática **{board['codigo']}** toma la entrada normal de la barra de "
                         f"**{normal['codigo'] if normal else 'su tablero general'}** y la de respaldo de {backup}; "
                         f"su salida alimenta **{output['codigo'] if output else 'el tablero de emergencia'}**.")
    summary = network["resumen"]
    lines.append(f"Identifiqué {summary['tableros']} tableros y {summary['alimentadores']} alimentadores; "
                 f"{summary['tableros_con_origen']} tableros tienen su origen trazado en el plano.")
    return " ".join(lines)


def _meters(network: dict, mapping: list[dict]) -> str:
    lines = ["**Puntos principales de medición dibujados en el unifilar:**"]
    for meter in network.get("medidores_plano", []):
        extras = ", ".join(item for item in (meter.get("transformador_corriente") and f"TC {meter['transformador_corriente']}",
                                             meter.get("interruptor_general") and f"interruptor general {meter['interruptor_general']}") if item)
        lines.append(f"- **{label(network, meter['elemento'])}**: {meter['equipo']}" + (f" ({extras})" if extras else "") + ".")
    located = [item for item in mapping if item.get("elemento")]
    if located:
        principal = [item for item in located if item["rol"] in {"principal", "general de emergencia", "transferencia"}]
        others = [item for item in located if item not in principal]
        lines.append(f"**La telemetría tiene {len(located)} puntos ubicados en el plano.**")
        if principal:
            lines.append("- Cabecera: " + "; ".join(f"{item['nombre'] or item['punto']} → {' › '.join(item['ruta'][1:])}"
                                                     for item in principal) + ".")
        if others:
            lines.append("- Submedidores: " + ", ".join(f"{item['nombre'] or item['punto']} ({item['ruta'][-1]})" for item in others) + ".")
    missing = [item["nombre"] or item["punto"] for item in mapping if not item.get("elemento")]
    if missing:
        lines.append("- Sin ubicar en el plano: " + ", ".join(missing) + ".")
    nested = [item for item in located if item["rol"] == "general de emergencia"]
    for item in nested:
        lines.append(f"Ojo: **{item['ruta'][-1]}** cuelga de {item['ruta'][-3]} a través de {item['ruta'][-2]}, "
                     "así que su energía ya está dentro del medidor general y no se debe sumar aparte.")
    return "\n".join(lines)


def _path(network: dict, question: str, mapping: list[dict]) -> str | None:
    found = find(network, question)
    if not found:
        return None
    kind, identity = found
    nodes = {item["id"]: item for item in [*network["fuentes"], *network["tableros"]]}
    feeders = {item["id"]: item for item in network["alimentadores"]}
    if kind == "alimentador":
        feeder = feeders[identity]
        chain = [label(network, item) for item in path_to(network, feeder["tablero_origen"])]
        capacity = (feeder.get("capacidad_plano") or {}).get("potencia_kw")
        step = feeder["codigo"] + (f" ({capacity:g} kW en plano)" if capacity else "")
        if feeder.get("destino"):
            step += f" → {label(network, feeder['destino'])}"
        name = _pretty(feeder.get("equipo")) or feeder["codigo"]
        text = f"**{name}** se alimenta así: " + " → ".join([*chain, step]) + "."
    else:
        node = nodes[identity]
        chain = [label(network, item) for item in path_to(network, identity)]
        text = f"**{label(network, identity)}** se alimenta así: " + " → ".join(chain) + "."
        if node.get("via"):
            text += f" Llega por {node['via']}."
        if node.get("regla"):
            text += f" Evidencia: {node['regla']}"
        children = [f for f in network["alimentadores"] if f["tablero_origen"] == identity
                    and (f.get("destino") or (f.get("equipo") or "").upper() != "RESERVA")]
        if children:
            text += f" De él salen {len(children)} alimentadores: " + ", ".join(
                f"{f['codigo']} → {label(network, f['destino']) if f.get('destino') else _pretty(f.get('equipo'))}" for f in children[:12]) + "."
    meter = next((item for item in mapping if item.get("elemento") == identity
                  or (kind == "nodo" and item.get("tablero") == identity and item.get("tipo") == "tablero")), None)
    text += f" Se mide con el punto «{meter['nombre'] or meter['punto']}»." if meter else " No tiene un punto de telemetría propio."
    return text


def _balance(network: dict, mapping: list[dict], data: dict, month: str) -> str:
    circuits = data.get("history", {}).get(month, {}).get("circuits", {})
    energy = {code: stats["energy_kwh"] for code, stats in circuits.items() if "energy_kwh" in stats}
    if not energy:
        return f"No hay lecturas por punto de medición en {_period(month)} para hacer el balance."
    result = energy_balance(network, mapping, energy)
    lines = [f"**Balance de energía por tablero en {_period(month)}** (medidor del tablero vs. suma de sus salidas medidas):"]
    for item in result["balances"]:
        verdict = {"cuadra": "cuadra", "parcial": "cobertura parcial",
                   "inconsistente": "no cuadra: las salidas superan al medidor general"}[item["estado"]]
        lines.append(f"- **{item['nombre']}**: {_kwh(item['energia_kwh'])}; sus salidas medidas suman "
                     f"{_kwh(item['salidas_medidas_kwh'])} ({item['cobertura_pct']:.1f} %), {verdict}.")
        if item["estado"] == "inconsistente":
            lines.append("  Revisa la relación del transformador de corriente o la ubicación de ese medidor general.")
        elif item["estado"] == "parcial" and item["salidas_sin_medicion"]:
            lines.append("  Sin medición: " + ", ".join(item["salidas_sin_medicion"][:6])
                         + ("…" if len(item["salidas_sin_medicion"]) > 6 else "") + ".")
    roots = " + ".join(label(network, node) for node in result["puntos_raiz"])
    lines.append(f"Total de la sede según el unifilar: **{_kwh(result['total_sede_kwh'])}** ({roots}).")
    for item in result["contenidos_en_otro_medidor"]:
        lines.append(f"{label(network, item['tablero'])} ya está incluido en {label(network, item['incluido_en'])}; "
                     "sumarlo aparte duplicaría su consumo.")
    invoice = next((row for row in data.get("invoices", []) if row.get("ym") == month and row.get("medidor_kwh")), None)
    if invoice and result["total_sede_kwh"]:
        share = result["total_sede_kwh"] / invoice["medidor_kwh"] * 100
        if share >= 30:
            lines.append(f"Frente al medidor de la distribuidora ({_kwh(invoice['medidor_kwh'])}), "
                         f"los medidores generales cubren {share:.1f} %; el resto no tiene medición propia.")
        else:
            lines.append("Las lecturas de ese periodo están incompletas, así que no las comparo con el recibo.")
    return "\n".join(lines)


def _month(data: dict, months: list[str], selected: str | None) -> str | None:
    """Mes pedido; si no se pidió y el mes activo no tiene lecturas por punto, el último que sí tenga."""
    if months:
        return months[-1]
    history = data.get("history", {})
    measured = [ym for ym, row in history.items() if row.get("circuits")]
    if selected and selected in measured:
        return selected
    return max(measured, default=selected or max(history, default=None))


def _clean(item: dict, keys: tuple[str, ...]) -> dict:
    return {key: item[key] for key in keys if item.get(key) not in (None, "", [], {})}


def facts(data: dict, months: list[str], selected: str | None) -> dict | None:
    """Hechos verificados del plano y la telemetría que el modelo puede usar para redactar, sin evidencia cruda."""
    network = data.get("red_electrica")
    if not network:
        return None
    mapping = map_measurements(network, _points(data))
    month = _month(data, months, selected)
    boards = [_clean(board, ("codigo", "tipo", "alimentado_por", "entrada_emergencia", "via", "potencia_instalada_kw",
                              "maxima_demanda_kw", "interruptor_general")) for board in network["tableros"]]
    feeders = [{**_clean(feeder, ("tablero_origen", "codigo", "destino")),
                **({"equipo": _pretty(feeder["equipo"])} if feeder.get("equipo") else {}),
                **({"kw_plano": feeder["capacidad_plano"]["potencia_kw"]}
                   if (feeder.get("capacidad_plano") or {}).get("potencia_kw") else {})}
               for feeder in network["alimentadores"]]
    result = {
        "fuentes": [_clean(source, ("id", "codigo", "nombre", "tipo", "kva", "kw", "tension")) for source in network["fuentes"]],
        "tableros_con_origen": [board for board in boards if board.get("alimentado_por")],
        "tableros_sin_origen_en_esta_hoja": [board["codigo"] for board in boards if not board.get("alimentado_por")],
        "alimentadores": feeders,
        "medidores_dibujados": [{"en": label(network, meter["elemento"]),
                                 **_clean(meter, ("equipo", "transformador_corriente", "interruptor_general"))}
                                for meter in network.get("medidores_plano", [])],
        "telemetria_en_el_plano": [{"punto": item["nombre"] or item["punto"], "rol": item["rol"],
                                    "ruta": " > ".join(item.get("ruta") or [])} for item in mapping],
    }
    circuits = data.get("history", {}).get(month or "", {}).get("circuits", {})
    energy = {code: stats["energy_kwh"] for code, stats in circuits.items() if "energy_kwh" in stats}
    if month and energy:
        balance = energy_balance(network, mapping, energy)
        result["balance"] = {
            "periodo": _period(month),
            "tableros": [{**_clean(item, ("nombre", "estado", "salidas_sin_medicion")),
                          "energia_kwh": round(item["energia_kwh"]), "salidas_medidas_kwh": round(item["salidas_medidas_kwh"]),
                          "cobertura_pct": round(item["cobertura_pct"], 1)} for item in balance["balances"]],
            "total_sede_kwh": round(balance["total_sede_kwh"]),
            "medidores_que_suman_el_total": [label(network, node) for node in balance["puntos_raiz"]],
            "ya_incluidos_en_otro_medidor": [f"{label(network, item['tablero'])} dentro de {label(network, item['incluido_en'])}"
                                            for item in balance["contenidos_en_otro_medidor"]],
        }
    return result


def answer(question: str, data: dict, months: list[str], selected: str | None) -> dict | None:
    network = data.get("red_electrica")
    if not network:
        return _reply("La sede aún no tiene un diagrama unifilar en DWG o DXF procesado. "
                      "Súbelo desde Administración para ubicar tableros y puntos de medición.")
    words = _words(question)
    mapping = map_measurements(network, _points(data))
    month = _month(data, months, selected)
    if re.search(r"balance|cuadra|doble conteo|duplic|suma de|total de la sede|cobertura", words):
        if not month:
            return _reply("No hay un periodo con lecturas para hacer el balance.")
        return _reply(_balance(network, mapping, data, month), period=month)
    if re.search(r"de donde|alimenta|aguas arriba|cuelga|viene|ruta|conectad", words):
        text = _path(network, question, mapping)
        if text:
            return _reply(text)
    if re.search(r"medici|medidor|mide|analizador|submedid|pinza", words):
        return _reply(_meters(network, mapping))
    text = _path(network, question, mapping) if re.search(r"\bt[dgf]\w*-|chiller|uma|tablero", words) else None
    return _reply(text or _overview(network))
