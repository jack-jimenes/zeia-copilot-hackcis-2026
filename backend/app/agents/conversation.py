"""Consultas económicas respaldadas por facturas y lecturas autorizadas."""
from __future__ import annotations

import re
import unicodedata
from collections import defaultdict

from app.agents import network_answers
from app.services.bill import total_pen

MONTHS = (
    "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
)
CHOICES = [
    {"label": "Costo en soles", "question": "¿Qué mes tuvo el mayor costo facturado?"},
    {"label": "Consumo en kWh", "question": "¿Qué equipo medido consumió más energía?"},
    {"label": "Pico en kW", "question": "¿Qué equipo medido tuvo el mayor pico de demanda?"},
]


def _money(value: float) -> str:
    return f"S/ {value:,.2f}"


def _period(period: str) -> str:
    return f"{MONTHS[int(period[5:7]) - 1]} de {period[:4]}"


def _answer(text: str, topic: str | None = None, period: str | None = None, *,
            guide: dict | None = None, options: list | None = None, source: str | None = None) -> dict:
    return {"text": text, "topic": topic, "period": period, "guide": guide, "options": options or [],
            "source": source}


def _words(question: str) -> str:
    return "".join(char for char in unicodedata.normalize("NFD", question.lower())
                   if not unicodedata.combining(char)).replace("setiembre", "septiembre")


def _explicit_months(words: str, year: str) -> list[str]:
    matches = re.findall(r"\b20\d{2}-(?:0[1-9]|1[0-2])\b", words)
    if not matches:
        for month, given_year in re.findall(r"\b(" + "|".join(MONTHS) + r")(?:\s+(?:de\s+)?(20\d{2}))?\b", words):
            matches.append(f"{given_year or year}-{MONTHS.index(month)+1:02d}")
    return list(dict.fromkeys(matches))


def query(question: str, dashboard: dict, scope: str, previous_topic: str | None,
          previous_month: str | None) -> dict | None:
    data = dashboard.get("agent_data")
    if data is None:
        return None
    words = _words(question)
    invoices = {row["ym"]: row for row in data["invoices"]}
    histories = data["history"]
    periods = set(invoices) | set(histories) | {item["ym"] for item in dashboard.get("active_months", [])} | {dashboard["selected_month"]}
    year = (dashboard["selected_month"] or max(periods, default="2026"))[:4]
    requested = _explicit_months(words, year)
    follow_up = bool(re.match(r"\W*(?:y\b|cuanto cambio|cuanto cambia|pagamos mas o menos)", words))
    guide_request = bool(re.search(r"acompana|muestrame|llevame|guiame|abre el recibo|ver en el panel", words))
    selected = requested[-1] if requested else previous_month if (follow_up or guide_request) and previous_month else dashboard["selected_month"]
    if network_answers.asks_network(question):
        return network_answers.answer(question, data, requested, dashboard["selected_month"])
    if re.fullmatch(r"[\s¡!¿?,.]*((hola|buenos dias|buenas tardes|buenas noches)([\s¡!¿?,.]+como estas)?|como estas)[\s¡!¿?,.]*", words):
        return _answer("Hola. Puedo ayudarte a entender qué cargos mueven el gasto de esta sede.", options=CHOICES)
    if re.search(r"que gasto mas|que es lo que mas (gasto|cuesta)", words) and not re.search(r"equipo|circuito|mes|factur|recibo|kwh|pico", words):
        return _answer("¿Quieres comparar costo en soles, energía consumida o pico de demanda?", options=CHOICES)
    if re.search(r"proyecc|proyect|cierre|cerrar el mes|vamos a pagar|pagaremos|proximo mes|siguiente mes|mes que viene", words):
        return _outlook(data.get("outlook"), guide_request)

    if (re.search(r"\bconsum\w*|\bkwh\b", words) and not re.search(r"equipo|circuito|chiller|reactiv|pico|demanda", words)
        and (requested or re.search(r"que mes|cuanto consum", words))):
        comparable = bool(re.search(r"que mes|todo el periodo|todos los recibos", words))
        if any(period not in periods for period in requested):
            return _answer("La sede no tiene datos disponibles para ese periodo.")
        return _consumption(requested or (sorted(invoices) if comparable else [selected]), invoices, histories, dashboard["exchange_rate"], bool(requested))

    if "reactiv" in words:
        topic = "reactive"
    elif re.search(r"apag|dejo de funcionar", words):
        topic = "shutdown"
    elif re.search(r"\b(equipo[s]?|electrodomestico[s]?|chiller[s]?)\b", words) and re.search(r"consum|pico|demanda|gasto|energia|mas", words):
        topic = "equipment_peak" if re.search(r"\bpico|demanda|\bkw\b", words) and "kwh" not in words else "equipment"
    elif re.search(r"recibo|pagamos|cargos?|que mes|mayor costo", words) or (
        "factur" in words and (scope == "all_invoices" or requested or re.search(r"total|cuanto|compar|evolucion", words))
    ):
        topic = "bill"
    elif not (follow_up or guide_request):
        return None
    else:
        topic = previous_topic
    if (follow_up or guide_request) and previous_topic and not re.search(r"reactiv|apag|equipo|chiller|factur|recibo", words):
        topic = previous_topic
    if topic is None and guide_request and requested:
        topic = "bill"
    if topic is None:
        return _answer("Puedo ayudarte a revisar un importe, un consumo medido o un pico de demanda.", options=CHOICES)
    chosen = requested or (
        sorted(invoices) if not follow_up
        and (scope == "all_invoices" or (not guide_request and re.search(r"todo el periodo|entre todos|que mes|evolucion", words)))
        else [selected] if selected else []
    )
    if (follow_up and previous_month and requested and topic in {"bill", "reactive"}
        and re.search(r"cambi|mas o menos|compar", words)):
        chosen = list(dict.fromkeys([previous_month, *chosen]))
    if not chosen:
        return _answer("La sede todavía no tiene un periodo disponible para esta consulta.")
    if any(period not in periods for period in chosen):
        return _answer(f"La sede no tiene datos disponibles para {_period(next(p for p in chosen if p not in periods))}.")
    if topic in {"reactive", "bill"}:
        reply = _billing(topic, chosen, invoices, histories, dashboard["exchange_rate"], guide_request,
                         data.get("outlook"))
        if requested and reply["period"] != dashboard["selected_month"] and not guide_request:
            reply["guide"] = {"kind": "period", "month": reply["period"], "navigate": True}
        return reply
    return _telemetry(topic, chosen, data, dashboard, guide_request) if topic in {"equipment", "equipment_peak", "shutdown"} else None


def _outlook(outlook: dict | None, navigate: bool) -> dict:
    """Cierre proyectado del mes en curso y del siguiente, desde la telemetría."""
    if not outlook:
        return _answer("Aún no hay lecturas suficientes para proyectar el mes. Se proyecta desde el primer corte medido.")
    current, following = outlook["current"], outlook.get("next")
    target = current["ym"]
    if not (outlook["tariff"].get("priced", True) and outlook["tariff"].get("source_ym")) and not outlook.get("reconciliation"):
        # Sin recibo no hay tarifa: se responde en kWh, sin inventar un precio.
        kwh = lambda value: f"{value:,.0f} kWh"
        text = (f"Aún no hay un recibo con tarifa para valorizar {_period(target)}. Con lo medido "
                f"({kwh(current['actual']['kwh'])}), el mes {'cerró' if current['complete'] else 'cerraría'} en "
                f"**{kwh(current['kwh'])}**." + (f" Para {_period(following['ym'])} se proyectan {kwh(following['kwh'])}."
                                                  if following else "") + " Sube un recibo para expresarlo en soles.")
        return _answer(text, "bill", target, guide={"kind": "bill", "month": target, "navigate": navigate},
                       source="Telemetría medida (sin tarifa)")
    if outlook.get("reconciliation"):
        rec = outlook["reconciliation"]
        text = (f"{_period(target).capitalize()} ya tiene recibo: **{_money(rec['invoice_pen'])}**. "
                f"Zeia lo estimó en {_money(rec['estimated_pen'])} con la tarifa del mes anterior.")
    elif current["complete"]:
        text = f"{_period(target).capitalize()} cerró con un gasto estimado de **{_money(current['cost_pen'])}**. Recibo pendiente."
    else:
        text = (f"Con lo medido hasta el {int(current['as_of'][8:])} de {MONTHS[int(target[5:7]) - 1]} "
                f"({_money(current['actual']['cost_pen'])} gastados), {_period(target)} cerraría en "
                f"**{_money(current['cost_pen'])}** (rango probable {_money(current['low_pen'])} a {_money(current['high_pen'])}).")
    if following:
        text += f" Para {_period(following['ym'])} se proyectan **{_money(following['cost_pen'])}** si se mantiene el patrón actual."
    source = outlook["tariff"].get("source_ym")
    return _answer(text, "bill", target, guide={"kind": "bill", "month": target, "navigate": navigate},
                   source=f"Telemetría y tarifa de {_period(source)}")


def _billing(topic: str, chosen: list[str], invoices: dict, history: dict, rate: float, navigate: bool,
             outlook: dict | None = None) -> dict:
    target = chosen[-1]
    reactive = topic == "reactive"
    concept = "exceso de energía reactiva" if reactive else "total facturado"
    recorded = {}
    for period in chosen:
        row = invoices.get(period)
        if row is None:
            continue
        if reactive:
            if "reactiva_pen_con_igv" in row or "reactive_usd" in row:
                recorded[period] = row.get("reactiva_pen_con_igv", 0) + row.get("reactive_usd", 0) * rate
        else:
            recorded[period] = total_pen(row, rate)
    if target not in recorded or len(recorded) != len(chosen):
        if len(chosen) > 1:
            missing = ", ".join(_period(ym) for ym in chosen if ym not in recorded)
            return _answer(f"Para comparar el {concept} falta el dato de {missing}.", topic, target)
        status = "Recibo pendiente" if target not in invoices else f"El recibo no desglosa {concept}"
        measured = history.get(target, {}).get("site", {})
        reading = "reactive_kvarh" if reactive else "energy_kwh"
        unit = "kVArh" if reactive else "kWh"
        detail = f" La medición disponible suma {measured[reading]:,.1f} {unit}." if reading in measured else ""
        if not reactive and outlook and outlook["current"]["ym"] == target and outlook["current"]["days_measured"]:
            detail += f" Con la telemetría, Zeia proyecta un cierre de {_money(outlook['current']['cost_pen'])}."
        guide = {"kind": "reactive" if reactive else "bill", "month": target, "navigate": True} if navigate else None
        return _answer(f"{status} en {_period(target)}.{detail} El costo se confirma con la factura.", topic, target, guide=guide)
    if len(recorded) == 1:
        value = recorded[target]
        text = f"En {_period(target)}, el {concept} fue de **{_money(value)}**{' con IGV' if reactive else ''}."
    elif len(recorded) == 2:
        base = chosen[0]
        diff = recorded[target] - recorded[base]
        variation = f"{_money(abs(diff))} {'más' if diff > 0 else 'menos'} que en {_period(base)}" if diff else f"igual que en {_period(base)}"
        text = (f"En {_period(target)}, el {concept} fue de **{_money(recorded[target])}**, {variation}. "
                f"El importe de {_period(base)} fue {_money(recorded[base])}.")
        if not reactive:
            components = (("energía", "subtotal_energia_usd", rate * 1.18),
                          ("potencia", "potencia_usd", rate * 1.18),
                          ("peajes y cargos regulados", "total_peajes_pen", 1.0))
            changes = [((invoices[target][key] - invoices[base][key]) * factor, name)
                       for name, key, factor in components
                       if key in invoices[base] and key in invoices[target]]
            if changes:
                delta, name = max(changes, key=lambda item: abs(item[0]))
                if delta:
                    text += f" La mayor variación entre esos conceptos fue en {name}: {_money(abs(delta))} {'de aumento' if delta > 0 else 'de reducción'}."
    else:
        target = max(recorded, key=recorded.get)
        text = (f"Entre {_period(chosen[0])} y {_period(chosen[-1])}, el mayor {concept} fue en "
                f"**{_period(target)}**, con **{_money(recorded[target])}**. "
                f"El total de los {len(recorded)} recibos para este concepto fue {_money(sum(recorded.values()))}.")
    guide = {"kind": "reactive" if reactive else "bill", "month": target, "navigate": navigate}
    return _answer(text, topic, target, guide=guide, source="Recibos de Kallpa")


def _telemetry(topic: str, chosen: list[str], data: dict, dashboard: dict, navigate: bool, equipment: str = "") -> dict:
    target = chosen[-1]
    catalog = {row["normalized_code"]: row for row in data["catalog"]}
    cutoff = dashboard.get("iot_status", {}).get("replay_as_of")
    if topic == "shutdown":
        events = [event for event in data["events"] if event["at"][:7] in chosen
                  and (not cutoff or event["confirmed_at"] < cutoff[:19])]
        if not events:
            return _answer(f"No hay un apagado verificable en {_period(target)}. Un hueco de datos deja el estado desconocido.",
                           topic, target)
        event = events[0]
        code = event["code"]
        asset = catalog.get(code, {})
        name = asset.get("friendly_name", code)
        text = (f"**Apagado probable de {name}** el {event['at'].replace('T', ' ')}. "
                f"Antes de la caída registró {event['before_kw']:.1f} kW en promedio, y la corriente bajó "
                "mientras el punto conservó voltaje. El costo evitado requiere una línea base comparable.")
        return _answer(text, topic, event["at"][:7], source="Lecturas por minuto de potencia, corriente y voltaje")

    peak = topic == "equipment_peak"
    metric = "peak_kw" if peak else "energy_kwh"
    monthly = defaultdict(dict)
    for period in chosen:
        for code, stats in data["history"].get(period, {}).get("circuits", {}).items():
            point = catalog.get(code)
            if point and (point.get("parent_code") or code.startswith("chiller")) and metric in stats:
                monthly[code][period] = stats[metric]
    comparable = {code: values for code, values in monthly.items()
                  if len(values) == len(chosen) and (not equipment or code == equipment)}
    if not comparable:
        return _answer("Hace falta telemetría comparable de los equipos o circuitos para identificar el mayor impacto del periodo.",
                       topic, target)
    aggregate = max if peak else sum
    code = max(comparable, key=lambda key: aggregate(comparable[key].values()))
    values = comparable[code]
    point = catalog[code]
    target = max(values, key=values.get)
    value = aggregate(values.values())
    window = _period(chosen[0]) if len(chosen) == 1 else f"{_period(chosen[0])} a {_period(chosen[-1])}"
    text = (f"**{point['friendly_name']}** registró "
            f"{'un pico' if peak else 'un consumo'}{' máximo entre puntos comparables' if not equipment else ''} en {window}, con "
            f"**{value:,.1f} {'kW' if peak else 'kWh'}**. Es un punto prioritario para revisar "
            f"{'el cargo por demanda' if peak else 'el costo de energía'} de la sede.")
    guide = {"kind": "equipment", "month": target, "circuit": code, "label": point["friendly_name"],
             "area": point["area_id"], "floor": point.get("floor_number"), "navigate": navigate,
             "value": round(value, 1), "unit": "kW" if peak else "kWh", "window": window}
    return _answer(text, topic, target, guide=guide, source="Histórico de circuitos medidos")


def _consumption(months: list[str], invoices: dict, history: dict, rate: float, explicit: bool) -> dict:
    if not months:
        return _answer("La sede aún no tiene recibos de meses completos para comparar.")
    values = {month: invoices[month].get("medidor_kwh", 0) for month in months if month in invoices}
    target = months[-1]
    if len(values) == len(months) and all(value > 0 for value in values.values()):
        target = max(values, key=values.get)
        text = (f"De {_period(min(months))} a {_period(max(months))}, el mayor consumo fue en {_period(target)}, "
                f"con **{values[target]:,.1f} kWh** registrados en el medidor."
                if len(months) > 1 else f"En {_period(target)}, el medidor registró **{values[target]:,.1f} kWh**.")
        invoice = invoices[target]
        total = total_pen(invoice, rate)
        if total > 0:
            text += f" La factura de ese mes fue de **{_money(total)}**."
        guide = {"kind": "consumption", "month": target, "navigate": True, "change_period": explicit}
        return _answer(text, "consumption", target, guide=guide, source="Energía activa del medidor en los recibos")
    value = history.get(target, {}).get("site", {}).get("energy_kwh")
    if len(months) > 1:
        return _answer("Faltan lecturas de meses completos para comparar el consumo.", "consumption", target)
    text = (f"En {_period(target)}, los alimentadores registran **{value:,.1f} kWh** hasta el corte disponible. Recibo pendiente."
            if value is not None else f"Aún no hay lecturas disponibles en {_period(target)}. Recibo pendiente.")
    return _answer(text, "consumption", target, source="Histórico de alimentadores" if value is not None else None)


def apply_decision(plan, dashboard: dict, load_month, question: str) -> dict:
    data = dashboard["agent_data"]
    active = dashboard["selected_month"]
    invoices = {entry["ym"]: entry for entry in data["invoices"]}
    periods = set(invoices) | set(data["history"]) | {entry["ym"] for entry in dashboard.get("active_months", [])} | {active}
    words = _words(question)
    literal_months = _explicit_months(words, (active or max(periods, default="2026"))[:4])
    requested = literal_months or list(dict.fromkeys(plan.months))
    compare_complete = plan.compare_complete and not (len(literal_months) == 1)
    if any(not re.fullmatch(r"20\d{2}-(?:0[1-9]|1[0-2])", month) or month not in periods for month in requested):
        return _answer("La sede no tiene datos disponibles para ese periodo. Puedo consultar otro mes del panel.")
    chosen = sorted(month for month in (requested or invoices) if month in invoices) if compare_complete else requested or [active]
    if not chosen:
        return _answer("La sede aún no tiene recibos de meses completos para comparar.")
    target = chosen[-1]
    topic = plan.topic
    if topic == "equipment_peak" and re.search(r"\bconsum\w*|\bkwh\b", question, re.IGNORECASE) and not re.search(
        r"\bpico\b|\bdemanda\b|\bpotencia\b|\bkw\b", question, re.IGNORECASE
    ):
        topic = "equipment"
    guide = None
    if topic == "network" or network_answers.asks_network(question):
        reply = network_answers.answer(question, data, requested, active)
    elif topic in {"help", "general", "clarify"}:
        reply = _answer(plan.text or "Puedo ayudarte a entender cargos y consumo, y mostrarte la evidencia en el panel.", topic, target)
    elif topic in {"bill", "reactive"}:
        reply = _billing(topic, chosen, invoices, data["history"], dashboard["exchange_rate"], plan.navigate)
    elif topic == "consumption":
        reply = _consumption(chosen, invoices, data["history"], dashboard["exchange_rate"], bool(literal_months and not compare_complete))
    elif topic in {"equipment", "equipment_peak", "shutdown"}:
        reply = _telemetry(topic, chosen, data, dashboard, plan.navigate, plan.equipment)
    else:
        report = load_month(target) if load_month and target != active else dashboard
        if topic == "peak":
            peak = report.get("peak_demand_hp") or {}
            devices = ", ".join(item["friendly_name"] for item in (peak.get("devices") or [])[:3])
            value = peak.get("peak_kw", 0)
            text = (f"En {_period(target)}, el pico en hora punta fue de **{value:,.1f} kW**."
                    + (f" Los puntos con mayor demanda en ese corte fueron {devices}." if devices else "")) if value else "Aún no hay un pico medido en hora punta para este periodo."
        elif topic == "night":
            closed = report.get("closed_doors_analysis") or {}
            value = closed.get("total_night_energy_pen", 0)
            total = closed.get("night_kwh", 0)
            text = (f"En {_period(target)}, el consumo de cierre ({closed.get('window', '23:00 a 07:00')}) sumó "
                    f"**{total:,.1f} kWh**, con un costo estimado de **{_money(value)}**.") if total else "Aún no hay lecturas del horario de cierre para este periodo."
            if total and closed.get("evitable_night_kwh", 0) > 0:
                text += f" De ese consumo, el costo potencialmente evitable es **{_money(closed['cost_pen'])}**."
        elif topic == "anomalies":
            rows = report.get("circuit_anomalies_30pct") or []
            events = [row for row in (report.get("anomaly_report") or {}).get("events", []) if row["kind"] == "exceso"]
            parts = []
            if events:
                impact = sum(row["impact_pen"] or 0 for row in events)
                parts.append(f"Detecté **{len(events)} comportamientos atípicos** en {_period(target)}"
                             + (f", con un impacto estimado de **{_money(impact)}**" if impact else "") + ". "
                             + events[0]["summary"])
            if rows:
                parts.append(f"Además, **{len(rows)} circuitos** superaron en +30 % su consumo diario del mes anterior: "
                             + ", ".join(item["friendly_name"] for item in rows[:3]) + ".")
            text = " ".join(parts) or "El panel no registra comportamientos atípicos para ese periodo."
        elif topic == "savings":
            value = (report.get("current_kpis") or {}).get("desperdicio_total_pen", 0)
            text = f"El ahorro mensual estimado para revisar en {_period(target)} es **{_money(value)}**."
        else:
            text = "Puedo guiarte al simulador para que evalúes el ahorro con los parámetros de la sede."
        reply = _answer(text, topic, target, source="Indicadores verificados del panel")

    guide = reply.get("guide")
    target = reply.get("period") or target
    if plan.targets:
        eligible = [item for item in dict.fromkeys(plan.targets) if item != "equipment" or (guide and guide.get("circuit"))]
        if eligible:
            guide = {**(guide or {}), "kind": eligible[0], "month": target,
                     "navigate": plan.navigate, "targets": eligible}
    if topic in {"consumption", "equipment", "equipment_peak"} and guide and guide.get("kind") in {"consumption", "equipment"}:
        guide["navigate"] = True
    if not guide and requested and target != active:
        guide = {"kind": "period", "month": target, "navigate": True}
    elif guide and requested and target != active and not guide.get("navigate"):
        guide = {"kind": "period", "month": target, "navigate": True}
    elif guide and not guide.get("navigate") and not plan.targets:
        guide = None
    reply["guide"] = guide
    reply["options"] = [{"label": question[:100], "question": question[:135]} for question in plan.suggestions[:2] if question.strip()]
    return reply
