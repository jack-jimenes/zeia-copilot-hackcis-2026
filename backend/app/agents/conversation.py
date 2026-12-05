"""Consultas económicas, causales, de equipos, proyecciones y topología respaldadas por datos y contratos.

Conserva intacta la separación de dominios del último commit en main (preguntas de datos vs.
estructura del plano / secciones indexadas / Excel pegados) y agrega memoria multi-turno,
aclaraciones concretas y la cadena obligatoria de 4 turnos del jurado.
"""
from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from typing import Any

from app.agents import network_answers
from app.agents.contracts import (
    PeriodComparisonContract,
    TopologyNodeContract,
    _mock_salaverry_snapshots,
    get_anomaly_report,
    get_measurement_contract,
    get_month_forecast,
    get_period_comparison,
    get_topology_contract,
    resolve_topology_entities,
    use_mock_analytics,
)
from app.agents.memory import (
    ConversationDomain,
    ConversationState,
    PendingClarification,
    ResolvedTurnContext,
    build_clarification,
    infer_domain_from_topic,
    resolve_followup_context,
)
from app.services.bill import total_pen

MONTHS = (
    "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
)
_MONTH_ABBR = {
    "ene": 1, "feb": 2, "mar": 3, "abr": 4, "may": 5, "jun": 6,
    "jul": 7, "ago": 8, "sep": 9, "set": 9, "oct": 10, "nov": 11, "dic": 12,
}
CHOICES = [
    {"label": "Compara mayo y junio", "question": "Compara mayo y junio"},
    {"label": "Costo en soles", "question": "¿Qué mes tuvo el mayor costo facturado?"},
    {"label": "Consumo en kWh", "question": "¿Qué equipo medido consumió más energía?"},
    {"label": "Proyección de septiembre", "question": "¿Qué esperamos para septiembre?"},
]

_AREA_SYNONYMS: tuple[tuple[str, str], ...] = (
    ("climatizacion", r"\b(?:aire|climatiz\w*|hvac|enfriador\w*|chiller\w*|frio|manejadora\w*|uma[s]?|bomba[s]? de agua)\b"),
    ("iluminacion", r"\b(?:ilumin\w*|luces|luz|alumbrado|luminaria\w*|piso\s*[1-4]|td[\s-]*a[1-4])\b"),
    ("ventilacion", r"\b(?:ventil\w*|extractor\w*|extraccion|tf[\s-]*vm)\b"),
    ("servicios", r"\b(?:servicios?\s*(?:generales|criticos)|fuerza\s*(?:especial|estabilizada)|cajas|escaleras|ascensor\w*|tge|td[\s-]*fe)\b"),
)

_COMPARE_RE = re.compile(
    r"\b(?:compar\w*|versus|\bvs\.?\b|diferencia\s+entre|frente\s+a|contra\b|evolucion\s+entre|de\s+\w+\s+a\s+\w+|variacion\s+entre)\b"
)
_CAUSE_RE = re.compile(
    r"por\s*que\s*(?:cambio|subio|bajo|aumento|disminuyo|vario|se\s+disparo|crecio|paso|fue|ocurrio)|"
    r"a\s*que\s*se\s*debe|cual(?:es)?\s*(?:fue|fueron|es|son)\s*la[s]?\s*causa[s]?|"
    r"que\s*(?:lo\s*)?explica|explica\s*(?:el\s*cambio|la\s*variacion|la\s*diferencia|eso)|"
    r"causa[s]?\s*(?:del\s*cambio|de\s*la\s*variacion|de\s*la\s*subida|del\s*alza)|"
    r"tarifa\s*(?:vs\.?|o)\s*consumo|efecto\s*(?:mercado|tarifa)"
)
_EQUIPMENT_ATTR_RE = re.compile(
    r"en\s*que\s*equipo|en\s*que\s*tablero|en\s*que\s*circuito|donde\s*se\s*ve|"
    r"que\s*equipo[s]?\s*(?:se\s*ve|lo\s*explica|explica|causo|genera|impulso|subio|cambio|concentra)|"
    r"que\s*circuito[s]?\s*(?:se\s*ve|lo\s*explica|causo|subio|cambio)|"
    r"que\s*carga[s]?\s*(?:explican|causaron|subieron)|desagrega\w*\s*por\s*equipo"
)
_FORECAST_RE = re.compile(
    r"que\s*esperamos|espera(?:mos)?\s*(?:para|en)|proyecc?i[oó]n|proyecta(?:r|mos|do)?|pronostico|"
    r"estimad[oa]\s*para|cuanto\s*(?:vamos\s*a\s*pagar|se\s*espera|consumiremos|gastaremos|cerrara|cerraria)|"
    r"prevision|contrasta\w*\s*(?:con\s*lo\s*observado|septiembre)|cierre\s*(?:estimado|proyectado)"
)
_ANOMALY_RE = re.compile(
    r"anomal\w*|atipic\w*|inusual\w*|alerta[s]?|alarma[s]?|evento[s]?|sobreconsumo|umbral\s*(?:del\s*)?30|30\s*%|"
    r"que\s*paso\s*raro|comportamiento[s]?\s*raro[s]?|incidencia[s]?"
)


def _money(value: float) -> str:
    return f"S/ {value:,.2f}"


def _signed_money(value: float) -> str:
    sign = "+" if value > 0 else ("-" if value < 0 else "")
    return f"{sign}S/ {abs(value):,.2f}"


def _period(period: str) -> str:
    if period and re.fullmatch(r"20\d{2}-(?:0[1-9]|1[0-2])", period):
        return f"{MONTHS[int(period[5:7]) - 1]} de {period[:4]}"
    return period or "el periodo activo"


def _prev_ym(ym: str) -> str:
    year, month = int(ym[:4]), int(ym[5:7])
    return f"{year - 1}-12" if month == 1 else f"{year}-{month - 1:02d}"


def _answer(
    text: str,
    topic: str | None = None,
    period: str | None = None,
    *,
    guide: dict | None = None,
    options: list | None = None,
    source: str | None = None,
    periods: list[str] | None = None,
    equipment: list[str] | None = None,
    boards: list[str] | None = None,
    area: str | None = None,
    metric: str | None = None,
    domain: ConversationDomain | None = None,
    clarification: PendingClarification | None = None,
    data_origin: str | None = None,
    peak_demand: dict[str, Any] | None = None,
    tool_payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "text": text,
        "topic": topic,
        "period": period,
        "guide": guide,
        "options": options or [],
        "source": source,
        "periods": list(dict.fromkeys(p for p in (periods or ([period] if period else [])) if p)),
        "equipment": list(dict.fromkeys(e for e in (equipment or []) if e)),
        "boards": list(dict.fromkeys(b for b in (boards or []) if b)),
        "area": area,
        "metric": metric,
        "domain": domain or infer_domain_from_topic(topic),
        "clarification": clarification,
        "data_origin": data_origin,
    }
    if peak_demand is not None:
        payload["peak_demand"] = peak_demand
    if tool_payload is not None:
        payload["tool_payload"] = tool_payload
    return payload


def _extract_peak_hp_summary(
    dashboard: dict[str, Any],
    target_ym: str | None = None,
    load_month=None,
) -> dict[str, Any] | None:
    """Extrae el pico de Hora Punta (18:00-23:00) desde el dashboard o el mes cargado."""
    report = dashboard
    if target_ym and target_ym != dashboard.get("selected_month") and callable(load_month):
        try:
            loaded = load_month(target_ym)
            if isinstance(loaded, dict):
                report = loaded
        except Exception:
            report = dashboard

    selected = report.get("selected_month")
    peak_hp = (report.get("peak_demand_hp") or {}) if (not target_ym or target_ym == selected) else {}
    peak_kw = float(peak_hp.get("peak_kw") or 0.0)

    forensic = next(
        (r for r in (report.get("monthly_forensic") or []) if not target_ym or r.get("ym") == target_ym),
        None,
    )
    invoice = next(
        (inv for inv in ((report.get("agent_data") or {}).get("invoices") or []) if not target_ym or inv.get("ym") == target_ym),
        None,
    )
    max_hp_kw = float(
        (forensic or {}).get("demanda_max_hp_kw")
        or (invoice or {}).get("demanda_max_hp_kw")
        or peak_kw
        or 0.0
    )
    coinc_kw = float(
        (forensic or {}).get("demanda_coincidente_kw")
        or (invoice or {}).get("demanda_coincidente_kw")
        or 0.0
    )
    effective_peak_kw = peak_kw or max_hp_kw or coinc_kw
    if effective_peak_kw <= 0 and use_mock_analytics() and target_ym:
        snap = _mock_salaverry_snapshots(float(report.get("exchange_rate") or 3.75)).get(target_ym)
        if snap is not None:
            max_hp_kw = snap.demanda_max_hp_kw
            coinc_kw = snap.demanda_coincidente_kw
            effective_peak_kw = max_hp_kw or coinc_kw
    if effective_peak_kw <= 0:
        return None

    return {
        "window": str(peak_hp.get("window") or "18:00 a 23:00"),
        "peak_kw": round(effective_peak_kw, 1),
        "demanda_max_hp_kw": round(max_hp_kw, 1),
        "demanda_coincidente_kw": round(coinc_kw, 1),
        "peak_timestamp": peak_hp.get("peak_timestamp"),
        "recoverable_peak_kw": round(float(peak_hp.get("recoverable_peak_kw") or 0.0), 1),
        "recoverable_peak_pen": round(float(peak_hp.get("recoverable_peak_pen") or 0.0), 2),
        "recoverable_peak_usd": round(float(peak_hp.get("recoverable_peak_usd") or 0.0), 2),
        "devices": [
            {
                "circuit_id": d.get("circuit_id"),
                "circuit_code": d.get("circuit_code"),
                "friendly_name": d.get("friendly_name"),
                "area_id": d.get("area_id"),
                "kw": d.get("kw"),
                "share_pct": d.get("share_pct"),
            }
            for d in (peak_hp.get("devices") or [])[:5]
        ],
        "impact_explanation": str(peak_hp.get("impact_explanation") or ""),
    }


def _measurement_warnings(dashboard: dict[str, Any] | None) -> list[str]:
    mc = get_measurement_contract(dashboard)
    if mc is None:
        return []
    return list(
        dict.fromkeys([*(mc.warnings or []), *([mc.missing_data_notice] if mc.missing_data_notice else [])])
    )


def _attach_contract_to_reply(reply: dict[str, Any], dashboard: dict[str, Any] | None) -> dict[str, Any]:
    mc = get_measurement_contract(dashboard)
    if mc is None:
        return reply
    payload = dict(reply.get("tool_payload") or {})
    payload["contrato_medicion"] = mc.model_dump()
    alerts = _measurement_warnings(dashboard)
    if alerts:
        payload["advertencias_medicion"] = alerts
    return {**reply, "tool_payload": payload}


def _wants_peak_hp(words: str) -> bool:
    return bool(re.search(r"pico|demanda\s*max|hora\s*punta|\bpeak_demand\b|\bhp\b", words))


def _words(question: str) -> str:
    cleaned = "".join(
        char for char in unicodedata.normalize("NFD", question.lower()) if not unicodedata.combining(char)
    )
    return cleaned.replace("setiembre", "septiembre")


def extract_explicit_months(question: str, default_year: str = "2026") -> list[str]:
    """Extrae meses en formato AAAA-MM desde nombres completos, abreviaturas o ISO."""
    words = _words(question)
    found: list[str] = []

    for iso in re.findall(r"\b(20\d{2}-(?:0[1-9]|1[0-2]))\b", words):
        found.append(iso)

    if not found:
        full_pattern = r"\b(" + "|".join(MONTHS) + r")(?:\s+(?:de\s+|del\s+)?(20\d{2}))?\b"
        for month, given_year in re.findall(full_pattern, words):
            found.append(f"{given_year or default_year}-{MONTHS.index(month) + 1:02d}")

    if not found:
        abbr_pattern = r"\b(" + "|".join(_MONTH_ABBR) + r")\.?(?:\s+(?:de\s+)?(20\d{2}))?\b"
        for abbr, given_year in re.findall(abbr_pattern, words):
            if abbr in {"mar", "set"} and not given_year and not re.search(
                r"compar|mes|vs|contra|para|en\s+" + abbr, words
            ):
                continue
            found.append(f"{given_year or default_year}-{_MONTH_ABBR[abbr]:02d}")

    return list(dict.fromkeys(found))


def _explicit_months(words: str, year: str) -> list[str]:
    return extract_explicit_months(words, year)


def _extract_area(words: str) -> str | None:
    for area_id, pattern in _AREA_SYNONYMS:
        if re.search(pattern, words):
            return area_id
    return None


def _ensure_agent_data(dashboard: dict[str, Any]) -> dict[str, Any]:
    """Garantiza un bloque `agent_data` utilizable tanto en modo propietario como en modo Salaverry."""
    existing = dashboard.get("agent_data")
    if isinstance(existing, dict):
        return existing

    topo = get_topology_contract(dashboard)
    invoices = []
    for row in dashboard.get("monthly_forensic") or []:
        if not row.get("ym"):
            continue
        invoices.append(
            {
                "ym": row["ym"],
                "label": row.get("label") or row["ym"],
                "total_pen": float(row.get("total_pen_raw") or row.get("total_bill_pen") or 0.0),
                "total_usd": float(row.get("total_usd") or 0.0) if row.get("total_pen_raw") is not None else 0.0,
                "medidor_kwh": float(row.get("medidor_kwh") or 0.0),
                "reactiva_pen_con_igv": float(row.get("desperdicio_reactiva_pen") or 0.0),
                "demanda_coincidente_kw": float(row.get("demanda_coincidente_kw") or 0.0),
                "demanda_max_hp_kw": float(row.get("demanda_max_hp_kw") or 0.0),
                "pu_efectivo_hp_usd_mwh": float(row.get("pu_efectivo_hp_usd_mwh") or 0.0),
                "pu_efectivo_hfp_usd_mwh": float(row.get("pu_efectivo_hfp_usd_mwh") or 0.0),
            }
        )

    selected = dashboard.get("selected_month")
    circuits_map: dict[str, dict[str, Any]] = {}
    for c in dashboard.get("pareto_circuits") or []:
        cid = c.get("circuit_id")
        if cid:
            circuits_map[cid] = {
                "energy_kwh": float(c.get("total_kwh") or 0.0),
                "peak_kw": float(c.get("peak_hp_kw") or 0.0),
                "night_kwh": float(c.get("night_kwh") or 0.0),
            }
    history: dict[str, Any] = {}
    if selected and circuits_map:
        history[selected] = {
            "site": {
                "energy_kwh": float((dashboard.get("current_kpis") or {}).get("sum3_kwh") or 0.0),
            },
            "circuits": circuits_map,
        }

    catalog = [
        {
            "normalized_code": node.id,
            "raw_code": node.dwg_code,
            "friendly_name": node.friendly_name,
            "parent_code": node.parent_id,
            "area_id": node.area_id,
            "floor_number": node.floor_number,
            "tablero": node.tablero,
        }
        for node in topo.nodes
    ]
    return {"invoices": invoices, "history": history, "catalog": catalog, "events": []}


def _available_months(dashboard: dict[str, Any], data: dict[str, Any]) -> list[str]:
    periods = (
        {row["ym"] for row in data.get("invoices", []) if row.get("ym")}
        | set(data.get("history", {}))
        | {item["ym"] for item in dashboard.get("active_months", []) if item.get("ym")}
        | {row["ym"] for row in dashboard.get("monthly_forensic", []) if row.get("ym")}
    )
    if dashboard.get("selected_month"):
        periods.add(dashboard["selected_month"])
    return sorted(p for p in periods if p)


def _site_label(dashboard: dict[str, Any], state: ConversationState | None) -> str:
    if state and state.site_name:
        return state.site_name
    branch = (dashboard.get("site") or {}).get("branch")
    return branch or dashboard.get("site_id") or "Sede activa"


def _network_reply_with_context(
    question: str,
    data: dict[str, Any],
    requested: list[str],
    dashboard: dict[str, Any],
    *,
    force_documents: bool = False,
) -> dict[str, Any] | None:
    """Ejecuta `network_answers.answer` conservando entidades mencionadas para futuros turnos."""
    effective_question = f"memoria de calculo {question}" if force_documents else question
    raw_reply = network_answers.answer(effective_question, data, requested, dashboard.get("selected_month"))
    if raw_reply is None:
        return None
    matched = resolve_topology_entities(question, dashboard=dashboard)
    return {
        **raw_reply,
        "periods": [raw_reply["period"]] if raw_reply.get("period") else list(requested),
        "equipment": [n.id for n in matched[:4]],
        "boards": [n.tablero for n in matched[:4] if n.tablero],
        "area": matched[0].area_id if matched else None,
        "domain": "network",
    }


def _format_topology_network_fallback(
    question: str,
    dashboard: dict[str, Any],
    site_name: str,
) -> dict[str, Any]:
    """Responde preguntas estructurales usando `topology_map.json` y `contrato_medicion` cuando no hay DWG en `agent_data`."""
    topo = get_topology_contract(dashboard)
    mc = get_measurement_contract(dashboard)
    words = _words(question)
    matched = resolve_topology_entities(question, topo)

    if not topo.nodes and (mc is None or (not mc.nodes and not mc.meters and not mc.missing_points)) and not use_mock_analytics():
        notice = (
            (mc.missing_data_notice if mc and mc.missing_data_notice else "")
            or f"Faltan datos reales del diagrama unifilar o contrato de medición para **{site_name}**."
        )
        return _attach_contract_to_reply(
            _answer(
                notice,
                topic="network",
                period=dashboard.get("selected_month"),
                source="Sin datos reales suficientes (USE_MOCK_ANALYTICS=false)",
                domain="network",
                data_origin="insufficient_data",
                tool_payload={"data_available": False, "missing_data_notice": notice},
            ),
            dashboard,
        )

    if matched:
        node = matched[0]
        parent = next((n for n in topo.nodes if n.id == node.parent_id), None)
        children = [n for n in topo.nodes if n.parent_id == node.id]
        lines = [
            f"Según el mapa validado de **{site_name}**, **{node.friendly_name}** (`{node.dwg_code}`):",
            f"- **Tablero y alimentación:** {node.tablero or 'Sin tablero asignado'}"
            + (f", aguas abajo de **{parent.friendly_name}** (`{parent.dwg_code}`)" if parent else " (alimentador principal)")
            + (f", tensión nominal **{node.voltage_nominal} V**" if node.voltage_nominal else "")
            + ".",
            f"- **Medición CSV:** punto `{node.punto_csv or 'sin punto CSV'}` · estado de asociación **{node.mapping_status}**"
            + (" · incluido en total SUM3." if node.included_in_total else " · subcircuito/overlap (no se suma aparte del total SUM3)."),
        ]
        if node.aliases:
            lines.append(f"- **Alias reconocidos:** {', '.join(node.aliases[:8])}.")
        if children:
            lines.append(
                "- **Salidas dependientes:** "
                + ", ".join(f"**{c.friendly_name}** (`{c.dwg_code}`)" for c in children[:6])
                + "."
            )
        if node.verification_note:
            lines.append(f"- **Nota de verificación:** {node.verification_note}")
        if mc is not None and not mc.has_energy_readings:
            lines.append("- **Lecturas de energía:** aún no hay lecturas de energía disponibles para calcular el balance sin medir.")
        return _attach_contract_to_reply(
            _answer(
                "\n".join(lines),
                topic="network",
                period=dashboard.get("selected_month"),
                source="Contrato de medición y topología validada (Persona 1)",
                equipment=[node.id],
                boards=[node.tablero] if node.tablero else [],
                area=node.area_id,
                domain="network",
            ),
            dashboard,
        )

    if re.search(r"medici|medidor|mide|sin medicion|cobertura|doble conteo|balance|contrato|alias", words):
        if mc is not None:
            lines = [f"**Contrato de medición en {site_name}:**"]
            if mc.measured_points:
                lines.append(f"- **Puntos medidos ({len(mc.measured_points)}):** {', '.join(mc.measured_points[:8])}.")
            if mc.confirmed_points or mc.doubtful_points or mc.unconfirmed_points:
                lines.append(
                    f"- **Estado de validación:** {len(mc.confirmed_points)} confirmados, "
                    f"{len(mc.doubtful_points)} dudosos, {len(mc.unconfirmed_points)} sin confirmar."
                )
            if mc.doubtful_points:
                lines.append(f"- **Puntos dudosos por revisar:** {', '.join(mc.doubtful_points[:6])}.")
            if mc.unconfirmed_points:
                lines.append(f"- **Puntos sin ubicar en el plano:** {', '.join(mc.unconfirmed_points[:6])}.")
            if mc.missing_points:
                lines.append(f"- **Medidores/puntos faltantes sin telemetría:** {', '.join(mc.missing_points[:6])}.")
            if mc.has_energy_readings:
                pct_txt = f"{mc.unmetered_pct:.1f}%" if mc.unmetered_pct is not None else "N/D"
                kwh_txt = f" ({mc.unmetered_kwh:,.0f} kWh)" if mc.unmetered_kwh is not None else ""
                lines.append(f"- **Energía sin medir:** {pct_txt}{kwh_txt}.")
                if mc.outputs_without_meter:
                    lines.append(f"- **Salidas sin medición propia:** {', '.join(mc.outputs_without_meter[:6])}.")
                if mc.inconsistent_boards:
                    lines.append(f"- **Tableros inconsistentes (salidas > tablero):** {', '.join(mc.inconsistent_boards)}.")
            else:
                lines.append("- **Energía sin medir:** faltan lecturas reales de energía para calcular el balance.")
            if not mc.nodes and not mc.measured_points and not mc.meters and not mc.missing_points:
                lines.append("- **Aviso:** no hay puntos de medición registrados en el contrato.")
            return _attach_contract_to_reply(
                _answer(
                    "\n".join(lines),
                    topic="network",
                    period=dashboard.get("selected_month"),
                    source=mc.source or "Contrato de medición (Persona 1)",
                    domain="network",
                ),
                dashboard,
            )

        feeders = [n for n in topo.nodes if n.level == "feeder"]
        overlaps = [n for n in topo.nodes if n.level == "overlap"]
        lines = [
            f"**Puntos principales de medición en {site_name}:**",
            "- **Alimentadores SUM3 (incluidos en el total):** "
            + ", ".join(f"**{f.dwg_code}** ({f.friendly_name}, {f.voltage_nominal or '—'} V)" for f in feeders)
            + ".",
        ]
        if overlaps:
            lines.append(
                "- **Excluidos del total para evitar doble conteo:** "
                + ", ".join(f"**{o.dwg_code}** ({o.friendly_name})" for o in overlaps)
                + "."
            )
        note = topo.site.get("unmetered_share_note")
        if note:
            lines.append(f"- **Cobertura y cargas sin submedidor:** {note}")
        return _answer(
            "\n".join(lines),
            topic="network",
            period=dashboard.get("selected_month"),
            source="Mapa validado de topología y puntos de medición (Persona 1)",
            domain="network",
        )

    feeders = [n for n in topo.nodes if n.level == "feeder"]
    summary = topo.validation_summary
    unmetered_note = (
        f"~{summary.unmetered_share_pct:.1f}% sin submedidor individual."
        if (mc is None or mc.has_energy_readings)
        else "sin lecturas de energía disponibles para calcular la energía sin medir."
    )
    text = (
        f"En **{site_name}**, la red validada cuenta con **{len(topo.nodes)} nodos** organizados bajo "
        f"{len(feeders)} alimentadores principales ("
        + ", ".join(f"**{f.dwg_code}**" for f in feeders)
        + f"). Estado de validación: {summary.confirmed_count} confirmados, "
        f"{summary.doubtful_count} dudosos, {summary.unconfirmed_count} sin confirmar y {unmetered_note}"
    )
    return _attach_contract_to_reply(
        _answer(
            text,
            topic="network",
            period=dashboard.get("selected_month"),
            source="Mapa validado de topología y puntos de medición (Persona 1)",
            domain="network",
        ),
        dashboard,
    )


def _comparison_peak_struct(
    comp: PeriodComparisonContract,
    dashboard: dict[str, Any] | None = None,
    load_month=None,
) -> dict[str, Any]:
    base_hp = comp.base.demanda_max_hp_kw or comp.base.demanda_coincidente_kw
    target_hp = comp.target.demanda_max_hp_kw or comp.target.demanda_coincidente_kw
    dash_peak = _extract_peak_hp_summary(dashboard, comp.target_ym, load_month=load_month) if dashboard else None
    peak_kw_val = (dash_peak or {}).get("peak_kw") or target_hp
    return {
        "window": (dash_peak or {}).get("window") or "18:00 a 23:00",
        "peak_kw": round(float(peak_kw_val or 0.0), 1),
        "base_max_hp_kw": round(float(base_hp), 1),
        "target_max_hp_kw": round(float(target_hp), 1),
        "base_coincident_kw": round(float(comp.base.demanda_coincidente_kw), 1),
        "target_coincident_kw": round(float(comp.target.demanda_coincidente_kw), 1),
        "delta_peak_kw": round(float(comp.delta_peak_kw), 1),
        "peak_timestamp": (dash_peak or {}).get("peak_timestamp"),
        "devices": (dash_peak or {}).get("devices") or [],
    }


def _format_comparison_reply(
    comp: PeriodComparisonContract,
    site_name: str,
    *,
    navigate: bool = False,
    dashboard: dict[str, Any] | None = None,
    load_month=None,
) -> dict[str, Any]:
    if not comp.data_available or comp.data_origin == "insufficient_data":
        notice = comp.missing_data_notice or (
            f"Faltan datos reales suficientes en **{site_name}** para comparar "
            f"**{_period(comp.base_ym)}** y **{_period(comp.target_ym)}**."
        )
        return _attach_contract_to_reply(
            _answer(
                notice,
                topic="comparison",
                period=comp.target_ym,
                source=comp.source,
                periods=[comp.base_ym, comp.target_ym],
                domain="data",
                data_origin="insufficient_data",
                tool_payload={"data_available": False, "missing_data_notice": notice},
            ),
            dashboard,
        )

    direction = "subió" if comp.delta_bill_pen > 0 else ("bajó" if comp.delta_bill_pen < 0 else "se mantuvo igual")
    kwh_dir = "aumentó" if comp.delta_kwh > 0 else ("bajó" if comp.delta_kwh < 0 else "se mantuvo igual")

    peak_struct = _comparison_peak_struct(comp, dashboard, load_month=load_month)
    target_hp = peak_struct["target_max_hp_kw"] or peak_struct["peak_kw"]
    peak_ts = peak_struct.get("peak_timestamp")
    peak_devs = peak_struct.get("devices") or []

    peak_dev_text = (
        " · responsables: " + ", ".join(f"{d['friendly_name']} ({d['kw']} kW)" for d in peak_devs[:3])
        if peak_devs
        else ""
    )
    hp_detail = (
        f"- **Demanda y pico en Hora Punta (18:00–23:00):** demanda coincidente de "
        f"**{comp.base.demanda_coincidente_kw:,.1f} kW** a **{comp.target.demanda_coincidente_kw:,.1f} kW** "
        f"({comp.delta_peak_kw:+.1f} kW); pico máximo HP **{target_hp:,.1f} kW**"
        + (f" (corte {peak_ts})" if peak_ts else "")
        + peak_dev_text
        + "."
    )

    lines = [
        f"En **{site_name}**, entre **{_period(comp.base_ym)}** y **{_period(comp.target_ym)}** la factura {direction} "
        f"en **{_signed_money(comp.delta_bill_pen)}** ({comp.delta_bill_pct:+.1f}%): pasó de "
        f"**{_money(comp.base.total_bill_pen)}** a **{_money(comp.target.total_bill_pen)}**.",
        (
            f"- **Consumo activo (medidor):** {kwh_dir} de **{comp.base.medidor_kwh:,.0f} kWh** a "
            f"**{comp.target.medidor_kwh:,.0f} kWh** ({comp.delta_kwh:+,.0f} kWh / {comp.delta_kwh_pct:+.1f}%)."
        ),
        hp_detail,
        (
            f"- **Descomposición preliminar:** tarifa y peajes **{_signed_money(comp.tariff_effect_pen)}**, "
            f"consumo **{_signed_money(comp.consumption_effect_pen)}**, potencia **{_signed_money(comp.demand_effect_pen)}** "
            f"y energía reactiva **{_signed_money(comp.reactive_effect_pen)}**."
        ),
    ]
    if comp.equipment_deltas:
        top_eq = ", ".join(
            f"**{item.friendly_name}** ({item.dwg_code}: {item.delta_kwh:+,.0f} kWh)"
            for item in comp.equipment_deltas[:2]
        )
        lines.append(f"- **Principales equipos involucrados:** {top_eq}.")
    warnings = _measurement_warnings(dashboard)
    if warnings:
        lines.append(f"- **Advertencia de medición:** {' '.join(warnings[:2])}")
    if comp.data_origin == "mock_contract":
        lines.append("_Nota: calculado con el contrato analítico de respaldo (`USE_MOCK_ANALYTICS=true`)._")

    top_equip_ids = [d.circuit_id for d in comp.equipment_deltas[:4]]
    top_boards = [d.tablero for d in comp.equipment_deltas[:4] if d.tablero]
    guide = {"kind": "bill", "month": comp.target_ym, "navigate": navigate}
    return _attach_contract_to_reply(
        _answer(
            "\n".join(lines),
            topic="comparison",
            period=comp.target_ym,
            guide=guide,
            options=[
                {"label": "¿Por qué cambió?", "question": "¿Por qué cambió?"},
                {"label": "¿En qué equipo se ve?", "question": "¿En qué equipo se ve?"},
                {"label": "¿Qué esperamos para septiembre?", "question": "¿Qué esperamos para septiembre?"},
            ],
            source=comp.source,
            periods=[comp.base_ym, comp.target_ym],
            equipment=top_equip_ids,
            boards=top_boards,
            metric="bill",
            domain="data",
            data_origin=comp.data_origin,
            peak_demand=peak_struct,
            tool_payload={
                "base_ym": comp.base_ym,
                "target_ym": comp.target_ym,
                "delta_bill_pen": comp.delta_bill_pen,
                "delta_kwh": comp.delta_kwh,
                "peak_demand": peak_struct,
                "data_origin": comp.data_origin,
            },
        ),
        dashboard,
    )


def _format_cause_reply(
    comp: PeriodComparisonContract,
    site_name: str,
    *,
    dashboard: dict[str, Any] | None = None,
    load_month=None,
    include_peak_hp: bool = False,
) -> dict[str, Any]:
    if not comp.data_available or comp.data_origin == "insufficient_data":
        notice = comp.missing_data_notice or (
            f"Faltan datos reales suficientes en **{site_name}** para explicar la variación entre "
            f"**{_period(comp.base_ym)}** y **{_period(comp.target_ym)}**."
        )
        return _attach_contract_to_reply(
            _answer(
                notice,
                topic="cause_analysis",
                period=comp.target_ym,
                source=comp.source,
                periods=[comp.base_ym, comp.target_ym],
                domain="data",
                data_origin="insufficient_data",
                tool_payload={"data_available": False, "missing_data_notice": notice},
            ),
            dashboard,
        )

    lines = [
        f"En **{site_name}**, la variación de **{_signed_money(comp.delta_bill_pen)}** ({comp.delta_bill_pct:+.1f}%) "
        f"entre **{_period(comp.base_ym)}** y **{_period(comp.target_ym)}** se explica por cuatro factores:",
    ]
    for driver in comp.drivers:
        tag = "verificado" if driver.confirmed else "por confirmar"
        lines.append(
            f"- **{driver.label} ({_signed_money(driver.impact_pen)} · {driver.impact_pct_of_delta:.1f}% del cambio, {tag}):** "
            f"{driver.explanation}"
        )

    peak_struct = _comparison_peak_struct(comp, dashboard, load_month=load_month)
    if include_peak_hp or peak_struct["peak_kw"] > 0:
        if peak_struct["peak_kw"] > 0:
            peak_devs = peak_struct.get("devices") or []
            dev_txt = (
                " · responsables: " + ", ".join(f"{d['friendly_name']} ({d['kw']} kW)" for d in peak_devs[:3])
                if peak_devs
                else ""
            )
            ts_txt = f" (corte {peak_struct['peak_timestamp']})" if peak_struct.get("peak_timestamp") else ""
            if include_peak_hp:
                lines.append(
                    f"- **Pico en Hora Punta ({peak_struct['window']}):** **{peak_struct['peak_kw']:,.1f} kW**{ts_txt} "
                    f"(coincidente {peak_struct['base_coincident_kw']:,.1f} → {peak_struct['target_coincident_kw']:,.1f} kW, "
                    f"{peak_struct['delta_peak_kw']:+.1f} kW){dev_txt}."
                )
        elif include_peak_hp:
            lines.append("- **Pico en Hora Punta (18:00–23:00):** aún faltan datos reales de pico de demanda para ese período.")

    if comp.confirmed_findings:
        lines.append("**Confirmado con recibos y telemetría:** " + " ".join(comp.confirmed_findings[:2]))
    if comp.pending_confirmation:
        lines.append("**Qué queda por confirmar:** " + " ".join(comp.pending_confirmation[:3]))

    top_equip_ids = [d.circuit_id for d in comp.equipment_deltas[:4]]
    top_boards = [d.tablero for d in comp.equipment_deltas[:4] if d.tablero]
    return _attach_contract_to_reply(
        _answer(
            "\n".join(lines),
            topic="cause_analysis",
            period=comp.target_ym,
            guide={"kind": "bill", "month": comp.target_ym, "navigate": False},
            options=[
                {"label": "¿En qué equipo se ve?", "question": "¿En qué equipo se ve?"},
                {"label": "¿Qué anomalías hubo?", "question": f"¿Qué anomalías hubo en {_period(comp.target_ym)}?"},
                {"label": "¿Qué esperamos para septiembre?", "question": "¿Qué esperamos para septiembre?"},
            ],
            source=comp.source,
            periods=[comp.base_ym, comp.target_ym],
            equipment=top_equip_ids,
            boards=top_boards,
            metric="cause",
            domain="data",
            data_origin=comp.data_origin,
            peak_demand=peak_struct if peak_struct["peak_kw"] > 0 else None,
            tool_payload={
                "base_ym": comp.base_ym,
                "target_ym": comp.target_ym,
                "delta_bill_pen": comp.delta_bill_pen,
                "peak_demand": peak_struct if peak_struct["peak_kw"] > 0 else None,
                "data_origin": comp.data_origin,
            },
        ),
        dashboard,
    )


def _format_equipment_attribution_reply(
    comp: PeriodComparisonContract,
    site_name: str,
    *,
    equipment_filter: list[str] | None = None,
    navigate: bool = False,
    dashboard: dict[str, Any] | None = None,
    load_month=None,
    include_peak_hp: bool = False,
) -> dict[str, Any]:
    if not comp.data_available or comp.data_origin == "insufficient_data":
        notice = comp.missing_data_notice or (
            f"Faltan datos reales suficientes en **{site_name}** para atribuir cambios por equipo entre "
            f"**{_period(comp.base_ym)}** y **{_period(comp.target_ym)}**."
        )
        return _attach_contract_to_reply(
            _answer(
                notice,
                topic="equipment_attribution",
                period=comp.target_ym,
                periods=[comp.base_ym, comp.target_ym],
                source=comp.source,
                domain="data",
                data_origin="insufficient_data",
                tool_payload={"data_available": False, "missing_data_notice": notice},
            ),
            dashboard,
        )

    peak_struct = _comparison_peak_struct(comp, dashboard, load_month=load_month)
    deltas = list(comp.equipment_deltas)
    if equipment_filter:
        filtered = [d for d in deltas if d.circuit_id in equipment_filter]
        if filtered:
            deltas = filtered

    if not deltas:
        msg = (
            f"En **{site_name}** entre **{_period(comp.base_ym)}** y **{_period(comp.target_ym)}** no hay telemetría "
            "comparable por subcircuito para desagregar el cambio por equipo. "
            "**Por confirmar:** se requiere la serie 15-min completa de ambos meses para atribuirlo a cada tablero."
        )
        if include_peak_hp:
            if peak_struct["peak_kw"] > 0:
                msg += f" El **pico en Hora Punta ({peak_struct['window']})** fue de **{peak_struct['peak_kw']:,.1f} kW**."
            else:
                msg += " En **Hora Punta (18:00–23:00)**, aún faltan datos reales de pico de demanda."
        return _attach_contract_to_reply(
            _answer(
                msg,
                topic="equipment_attribution",
                period=comp.target_ym,
                periods=[comp.base_ym, comp.target_ym],
                source=comp.source,
                domain="data",
                data_origin=comp.data_origin,
                peak_demand=peak_struct if peak_struct["peak_kw"] > 0 else None,
            ),
            dashboard,
        )

    lines = [
        f"En **{site_name}**, el cambio entre **{_period(comp.base_ym)}** y **{_period(comp.target_ym)}** "
        f"({comp.delta_kwh:+,.0f} kWh / {_signed_money(comp.delta_bill_pen)}) se concentra en estos equipos:"
    ]
    for item in deltas[:4]:
        status_note = ""
        if item.mapping_status == "doubtful":
            status_note = " *(asociación dudosa en unifilar: validar en sitio)*"
        elif item.mapping_status == "unconfirmed":
            status_note = " *(asociación sin confirmar en unifilar)*"
        detail_parts = [f"{item.delta_kwh:+,.0f} kWh ({item.delta_pct:+.1f}%)"]
        if abs(item.delta_cost_pen) >= 1:
            detail_parts.append(f"impacto est. {_signed_money(item.delta_cost_pen)}")
        if abs(item.delta_peak_kw) >= 2:
            detail_parts.append(f"pico {item.delta_peak_kw:+.1f} kW")
        if abs(item.night_delta_kwh) >= 100:
            detail_parts.append(f"madrugada {item.night_delta_kwh:+,.0f} kWh")
        board_tag = f" · tablero {item.tablero}" if item.tablero else ""
        lines.append(
            f"- **{item.friendly_name}** (`{item.dwg_code}`{board_tag}): {', '.join(detail_parts)}. "
            f"{item.explanation}{status_note}"
        )

    if include_peak_hp:
        if peak_struct["peak_kw"] > 0:
            peak_devs = peak_struct.get("devices") or []
            dev_txt = (
                " · responsables: " + ", ".join(f"{d['friendly_name']} ({d['kw']} kW)" for d in peak_devs[:3])
                if peak_devs
                else ""
            )
            lines.append(
                f"- **Pico en Hora Punta ({peak_struct['window']}):** **{peak_struct['peak_kw']:,.1f} kW** "
                f"({peak_struct['delta_peak_kw']:+.1f} kW){dev_txt}."
            )
        else:
            lines.append("- **Pico en Hora Punta (18:00–23:00):** aún faltan datos reales de pico de demanda para ese período.")

    if comp.target.unmetered_pct > 0:
        lines.append(
            f"**Qué queda por confirmar:** el **{comp.target.unmetered_pct:.1f}%** de la sede no tiene submedidor "
            "individual por equipo (cargas auxiliares y pérdidas de transformación), y conviene validar en campo "
            "el ajuste operativo de los tableros señalados."
        )

    top = deltas[0]
    guide = {
        "kind": "equipment",
        "month": comp.target_ym,
        "circuit": top.circuit_id,
        "label": top.friendly_name,
        "area": top.area_id,
        "navigate": navigate,
        "value": round(top.target_kwh, 1),
        "unit": "kWh",
        "window": f"{_period(comp.base_ym)} a {_period(comp.target_ym)}",
    }
    return _attach_contract_to_reply(
        _answer(
            "\n".join(lines),
            topic="equipment_attribution",
            period=comp.target_ym,
            guide=guide,
            options=[
                {"label": "¿Qué esperamos para septiembre?", "question": "¿Qué esperamos para septiembre?"},
                {"label": f"Ver anomalías de {_period(comp.target_ym)}", "question": f"¿Qué anomalías hubo en {_period(comp.target_ym)}?"},
                {"label": f"¿De dónde se alimenta {top.dwg_code}?", "question": f"¿De dónde se alimenta {top.dwg_code}?"},
            ],
            source=comp.source,
            periods=[comp.base_ym, comp.target_ym],
            equipment=[d.circuit_id for d in deltas[:4]],
            boards=[d.tablero for d in deltas[:4] if d.tablero],
            area=top.area_id,
            metric="equipment_delta",
            domain="data",
            data_origin=comp.data_origin,
            peak_demand=peak_struct if peak_struct["peak_kw"] > 0 else None,
            tool_payload={
                "base_ym": comp.base_ym,
                "target_ym": comp.target_ym,
                "peak_demand": peak_struct if peak_struct["peak_kw"] > 0 else None,
                "data_origin": comp.data_origin,
            },
        ),
        dashboard,
    )


def _format_forecast_reply(
    target_ym: str,
    cutoff_ym: str | None,
    dashboard: dict[str, Any],
    site_name: str,
    *,
    owner_id: str | None = None,
) -> dict[str, Any]:
    fc = get_month_forecast(target_ym, dashboard, cutoff_ym=cutoff_ym, owner_id=owner_id)
    if not fc.data_available or fc.data_origin == "insufficient_data":
        notice = fc.missing_data_notice or (
            f"Faltan datos reales históricos suficientes en **{site_name}** para proyectar **{_period(fc.target_ym)}**."
        )
        return _answer(
            notice,
            topic="forecast",
            period=fc.target_ym,
            source=fc.source,
            periods=[fc.target_ym],
            metric="forecast",
            domain="data",
            data_origin="insufficient_data",
            tool_payload={"data_available": False, "missing_data_notice": notice},
        )

    lines = [
        f"Para **{_period(fc.target_ym)}** en **{site_name}** (estimado únicamente con datos hasta **{_period(fc.cutoff_ym)}**):",
        (
            f"- **Consumo proyectado:** **{fc.projected_kwh:,.0f} kWh** "
            f"(rango esperado: {fc.projected_kwh_low:,.0f}–{fc.projected_kwh_high:,.0f} kWh)."
        ),
        (
            f"- **Factura base estimada:** **{_money(fc.projected_bill_pen)}** "
            f"(rango {_money(fc.projected_bill_low_pen)}–{_money(fc.projected_bill_high_pen)}); "
            f"pico esperado en Hora Punta: **{fc.projected_peak_kw:,.1f} kW**."
        ),
    ]
    if fc.projected_savings_pen > 0:
        lines.append(
            f"- **Escenario con plan de ahorro:** bajaría a **{_money(fc.optimized_bill_pen)}** "
            f"(ahorro potencial de **{_money(fc.projected_savings_pen)}**)."
        )
    if fc.risk_drivers:
        lines.append("- **Principales focos de riesgo:** " + "; ".join(fc.risk_drivers[:2]) + ".")

    contrast = fc.observed_contrast
    if contrast.available and contrast.actual_kwh is not None and contrast.actual_bill_pen is not None:
        lines.append(
            f"- **Contraste con lo observado en {_period(fc.target_ym)}:** {contrast.explanation}"
        )
    else:
        lines.append(f"- **Contraste con lo observado:** {contrast.explanation}")

    if fc.pending_confirmation:
        lines.append("**Qué queda por confirmar:** " + " ".join(fc.pending_confirmation[:2]))

    return _attach_contract_to_reply(
        _answer(
            "\n".join(lines),
            topic="forecast",
            period=fc.target_ym,
            guide={"kind": "opportunities", "month": fc.cutoff_ym, "navigate": False},
            options=[
                {"label": "Simular ahorro", "question": "¿Cuánto ahorramos si escalonamos los chillers y apagamos iluminación nocturna?"},
                {"label": "Ver anomalías recientes", "question": f"¿Qué anomalías hubo en {_period(fc.cutoff_ym)}?"},
            ],
            source=fc.source,
            periods=[fc.target_ym],
            metric="forecast",
            domain="data",
            data_origin=fc.data_origin,
        ),
        dashboard,
    )


def _format_anomalies_reply(
    ym: str,
    dashboard: dict[str, Any],
    site_name: str,
    *,
    equipment: str | None = None,
    area_id: str | None = None,
    owner_id: str | None = None,
    load_month=None,
    include_peak_hp: bool = False,
) -> dict[str, Any]:
    report = get_anomaly_report(ym, dashboard, equipment=equipment, area_id=area_id, owner_id=owner_id)
    if not report.data_available or report.data_origin == "insufficient_data":
        notice = report.missing_data_notice or (
            f"Faltan datos reales suficientes en **{site_name}** para auditar anomalías en **{_period(ym)}**."
        )
        return _attach_contract_to_reply(
            _answer(
                notice,
                topic="anomalies",
                period=ym,
                periods=[ym] if ym else [],
                area=area_id,
                equipment=[equipment] if equipment else [],
                source=report.source,
                domain="data",
                data_origin="insufficient_data",
                tool_payload={"data_available": False, "missing_data_notice": notice},
            ),
            dashboard,
        )

    peak_info = report.peak_demand_hp or _extract_peak_hp_summary(dashboard, ym, load_month=load_month)

    if not report.anomalies:
        msg = (
            f"No se detectaron comportamientos atípicos relevantes en **{site_name}** para **{_period(ym)}** "
            "con el filtro actual."
        )
        if include_peak_hp:
            if peak_info is not None and float(peak_info.get("peak_kw") or 0) > 0:
                devs = peak_info.get("devices") or []
                dev_str = (
                    " · responsables: " + ", ".join(f"{d['friendly_name']} ({d['kw']} kW)" for d in devs[:3])
                    if devs
                    else ""
                )
                msg += (
                    f" En **Hora Punta ({peak_info.get('window', '18:00 a 23:00')})**, el pico registrado fue de "
                    f"**{float(peak_info['peak_kw']):,.1f} kW**{dev_str}."
                )
            else:
                msg += " En **Hora Punta (18:00 a 23:00)**, aún faltan datos reales de pico de demanda para ese período."
        return _attach_contract_to_reply(
            _answer(
                msg,
                topic="anomalies",
                period=ym,
                periods=[ym],
                area=area_id,
                equipment=[equipment] if equipment else [],
                source=report.source,
                domain="data",
                data_origin=report.data_origin,
                peak_demand=peak_info,
                tool_payload={
                    "ym": ym,
                    "total_count": 0,
                    "peak_demand_hp": peak_info,
                    "data_origin": report.data_origin,
                },
            ),
            dashboard,
        )

    # Asegurar que el pico de Hora Punta nunca quede excluido por truncamiento de la lista
    displayed = list(report.anomalies[:4])
    peak_anoms = [a for a in report.anomalies if a.category == "PICO_HORA_PUNTA" and a not in displayed]
    if peak_anoms:
        displayed.extend(peak_anoms)

    lines = [f"**Anomalías detectadas en {site_name} ({_period(ym)}):** {report.confirmed_summary}"]
    for anom in displayed:
        where = f"**{anom.friendly_name}** (`{anom.dwg_code}`" + (f", {anom.tablero}" if anom.tablero else "") + ")"
        impact = f" · impacto estimado **{_money(anom.est_impact_pen)}**" if anom.est_impact_pen > 0 else ""
        lines.append(
            f"- **{anom.occurred_at}** — {where}: {anom.title}{impact}. {anom.explanation}"
        )
    has_peak_in_text = any(a.category == "PICO_HORA_PUNTA" for a in displayed)
    if include_peak_hp and not has_peak_in_text:
        if peak_info is not None and float(peak_info.get("peak_kw") or 0) > 0:
            devs = peak_info.get("devices") or []
            dev_str = (
                " · responsables: " + ", ".join(f"{d['friendly_name']} ({d['kw']} kW)" for d in devs[:3])
                if devs
                else ""
            )
            when = f" el {peak_info['peak_timestamp']}" if peak_info.get("peak_timestamp") else ""
            lines.append(
                f"- **Pico en Hora Punta ({peak_info.get('window', '18:00 a 23:00')}):** "
                f"**{float(peak_info['peak_kw']):,.1f} kW**{when}{dev_str}."
            )
        else:
            lines.append("- **Pico en Hora Punta (18:00 a 23:00):** aún faltan datos reales de pico de demanda para ese período.")

    if report.pending_confirmation:
        lines.append("**Qué queda por confirmar:** " + " ".join(report.pending_confirmation[:3]))

    return _attach_contract_to_reply(
        _answer(
            "\n".join(lines),
            topic="anomalies",
            period=ym,
            guide={"kind": "anomalies", "month": ym, "navigate": False},
            options=[
                {"label": "Compara mayo y junio", "question": "Compara mayo y junio"},
                {"label": "¿Qué esperamos para septiembre?", "question": "¿Qué esperamos para septiembre?"},
            ],
            source=report.source,
            periods=[ym],
            equipment=[a.circuit_id for a in displayed if a.circuit_id],
            boards=[a.tablero for a in displayed if a.tablero],
            area=area_id or (report.anomalies[0].area_id if report.anomalies else None),
            metric="anomalies",
            domain="data",
            data_origin=report.data_origin,
            peak_demand=peak_info,
            tool_payload={
                "ym": ym,
                "total_count": report.total_count,
                "peak_demand_hp": peak_info,
                "data_origin": report.data_origin,
            },
        ),
        dashboard,
    )


def _format_combined_incidents_reply(
    dashboard: dict[str, Any],
    site_name: str,
    period: str | None,
    *,
    load_month=None,
) -> dict[str, Any]:
    """Formatea la consulta combinada de anomalías +30 %, consumo nocturno (23:00-07:00) y pico en Hora Punta (18:00-23:00)."""
    target_ym = str(period or dashboard.get("selected_month") or "")
    closed = dashboard.get("closed_doors_analysis") or {}
    peak_hp = dict(dashboard.get("peak_demand_hp") or {})
    if float(peak_hp.get("peak_kw") or 0) <= 0:
        fallback_peak = _extract_peak_hp_summary(dashboard, target_ym or None, load_month=load_month)
        if fallback_peak is not None:
            peak_hp = fallback_peak
    anomalies_30 = dashboard.get("circuit_anomalies_30pct") or []
    savings_ledger = dashboard.get("savings_ledger") or []

    has_any_real = bool(
        anomalies_30
        or float(closed.get("night_kwh") or 0) > 0
        or float(closed.get("cost_pen") or 0) > 0
        or float(peak_hp.get("peak_kw") or 0) > 0
        or savings_ledger
    )
    if not has_any_real and not use_mock_analytics():
        notice = (
            f"Faltan datos reales suficientes en **{site_name}** para evaluar anomalías +30 %, "
            f"consumo nocturno y pico en Hora Punta para **{_period(target_ym)}**."
        )
        return _attach_contract_to_reply(
            _answer(
                notice,
                topic="anomalies",
                period=target_ym,
                periods=[target_ym] if target_ym else [],
                source="Sin datos reales suficientes (USE_MOCK_ANALYTICS=false)",
                domain="data",
                data_origin="insufficient_data",
                tool_payload={"data_available": False, "missing_data_notice": notice},
            ),
            dashboard,
        )

    sections: list[str] = []
    if anomalies_30:
        top30 = "; ".join(
            f"{a['friendly_name']} ({a['circuit_code']}): +{a['variacion_pct']}% "
            f"({a['consumo_actual']} vs. {a['promedio_mes_anterior']} {a['unit']})"
            for a in anomalies_30[:4]
        )
        sections.append(f"Alertas +30 % sobre el mes anterior: {top30}.")
    else:
        sections.append("Alertas +30 %: ningún circuito superó el umbral de +30 % frente al mes anterior disponible.")

    flags = []
    if closed.get("lighting_high_night"):
        flags.append("Iluminación")
    if closed.get("hvac_high_night"):
        flags.append("Aire Acondicionado")
    night_detail = (
        f"Con puertas cerradas (23:00 a 07:00) se consumieron {float(closed.get('night_kwh') or 0):,.0f} kWh; "
        f"S/ {float(closed.get('cost_pen') or 0):,.2f} (US$ {float(closed.get('cost_usd') or 0):,.2f}) superan las noches más "
        f"eficientes de cada circuito"
    )
    if flags:
        circs = ", ".join(
            f"{c['friendly_name']} ({c['night_avg_kw']} kW)"
            for c in (closed.get("high_consumption_circuits") or [])[:4]
        )
        night_detail += f", con consumo alto en {' y '.join(flags)}" + (f" ({circs})" if circs else "")
    sections.append(night_detail + ".")

    peak_kw = float(peak_hp.get("peak_kw") or 0.0)
    if peak_kw > 0:
        devs = peak_hp.get("devices") or []
        dev_text = (
            ", ".join(f"{d['friendly_name']} ({d['kw']} kW, {d['share_pct']}%)" for d in devs[:4])
            if devs
            else "pendiente de desagregación por dispositivo (requiere histórico 15-min)"
        )
        when = f" el {peak_hp['peak_timestamp']}" if peak_hp.get("peak_timestamp") else ""
        sections.append(
            f"Pico en Hora Punta ({peak_hp.get('window', '18:00 a 23:00')}): {peak_kw:,.1f} kW{when}. "
            f"Dispositivos responsables: {dev_text}. "
            + (f"{peak_hp['basis']} " if peak_hp.get("basis") else "")
            + f"(evitable en potencia: S/ {float(peak_hp.get('recoverable_peak_pen') or 0):,.2f} / "
            f"US$ {float(peak_hp.get('recoverable_peak_usd') or 0):,.2f} al mes)."
        )
    else:
        sections.append(
            "Pico en Hora Punta (18:00 a 23:00): aún no hay lecturas suficientes de demanda máxima en Hora Punta para este período."
        )

    warnings = _measurement_warnings(dashboard)
    if warnings:
        sections.append("Advertencia de medición: " + " ".join(warnings[:2]))

    peak_struct = {
        "window": peak_hp.get("window", "18:00 a 23:00"),
        "peak_kw": round(peak_kw, 1),
        "peak_timestamp": peak_hp.get("peak_timestamp"),
        "recoverable_peak_kw": round(float(peak_hp.get("recoverable_peak_kw") or 0.0), 1),
        "recoverable_peak_pen": round(float(peak_hp.get("recoverable_peak_pen") or 0.0), 2),
        "recoverable_peak_usd": round(float(peak_hp.get("recoverable_peak_usd") or 0.0), 2),
        "devices": list(peak_hp.get("devices") or [])[:5],
    }
    return _attach_contract_to_reply(
        _answer(
            "\n".join(sections),
            topic="anomalies",
            period=target_ym or None,
            guide={"kind": "anomalies", "month": target_ym, "navigate": False} if target_ym else None,
            source="Auditoría de anomalías +30 %, consumo nocturno (23:00–07:00) y Hora Punta (18:00–23:00)",
            periods=[target_ym] if target_ym else [],
            equipment=[a["circuit_id"] for a in anomalies_30[:4] if a.get("circuit_id")],
            metric="anomalies",
            domain="data",
            peak_demand=peak_struct,
            tool_payload={
                "anomalias_30_pct": anomalies_30,
                "consumo_nocturno_23_07": closed,
                "pico_hora_punta_18_23": peak_struct,
                "advertencias_medicion": warnings,
            },
        ),
        dashboard,
    )


def _enrich_reply_with_peak_hp(
    reply: dict[str, Any],
    dashboard: dict[str, Any],
    load_month=None,
) -> dict[str, Any]:
    """Agrega el detalle y payload estructurado del pico de Hora Punta a una respuesta de consumo."""
    target_ym = reply.get("period") or dashboard.get("selected_month")
    peak_info = _extract_peak_hp_summary(dashboard, target_ym, load_month=load_month)
    text = reply["text"]
    if peak_info is not None:
        devs = peak_info.get("devices") or []
        dev_str = (
            " · responsables: " + ", ".join(f"{d['friendly_name']} ({d['kw']} kW)" for d in devs[:3])
            if devs
            else ""
        )
        when = f" el {peak_info['peak_timestamp']}" if peak_info.get("peak_timestamp") else ""
        text += (
            f" Además, el **pico de Hora Punta ({peak_info['window']})** fue de "
            f"**{peak_info['peak_kw']:,.1f} kW**{when}{dev_str}."
        )
        if peak_info.get("recoverable_peak_pen", 0) > 0:
            text += (
                f" Evitable en potencia: **{_money(peak_info['recoverable_peak_pen'])}**/mes."
                + (f" {peak_info['basis']}" if peak_info.get("basis") else "")
            )
    else:
        text += " En **Hora Punta (18:00 a 23:00)**, aún faltan datos reales de pico de demanda para ese período."
    warnings = _measurement_warnings(dashboard)
    if warnings:
        text += " " + " ".join(warnings[:2])
    return _attach_contract_to_reply(
        {
            **reply,
            "text": text,
            "peak_demand": peak_info,
            "tool_payload": {
                **(reply.get("tool_payload") or {}),
                "period": target_ym,
                "peak_demand": peak_info,
                "advertencias_medicion": warnings,
            },
        },
        dashboard,
    )


def _format_topology_entity_reply(
    matched_nodes: list[TopologyNodeContract],
    dashboard: dict[str, Any],
    site_name: str,
    period: str | None,
) -> dict[str, Any]:
    node = matched_nodes[0]
    status_map = {
        "confirmed": "confirmada contra plano",
        "doubtful": "dudosa (requiere verificación en sitio)",
        "unconfirmed": "sin confirmar en plano",
        "unmetered": "sin submedidor dedicado",
    }
    pareto_by_id = {c["circuit_id"]: c for c in (dashboard.get("pareto_circuits") or [])}
    metrics = pareto_by_id.get(node.id)
    target_period = period or dashboard.get("selected_month")
    history_circuits = ((dashboard.get("agent_data") or {}).get("history") or {}).get(target_period or "", {}).get("circuits") or {}
    hist_metrics = history_circuits.get(node.id)

    lines = [
        f"**{node.friendly_name}** (`{node.dwg_code}`) en **{site_name}**:",
        f"- **Tablero / ubicación:** {node.tablero or 'No especificado'} · área operativa **{node.area_id}**"
        + (f" · tensión nominal **{node.voltage_nominal} V**" if node.voltage_nominal else "")
        + ".",
        f"- **Medición y validación:** punto CSV `{node.punto_csv or 'sin punto CSV'}` · asociación **{status_map.get(node.mapping_status, node.mapping_status)}**.",
    ]
    if node.aliases:
        lines.append(f"- **Alias reconocidos:** {', '.join(node.aliases[:6])}.")
    if metrics:
        lines.append(
            f"- **Lectura en {_period(target_period or '')}:** "
            f"**{metrics.get('total_kwh', 0):,.0f} kWh**, costo estimado **{_money(float(metrics.get('est_cost_pen') or 0))}**, "
            f"pico HP **{metrics.get('peak_hp_kw', 0):,.1f} kW** y promedio nocturno **{metrics.get('night_avg_kw', 0):,.1f} kW**."
        )
    elif hist_metrics:
        kwh = float(hist_metrics.get("energy_kwh") or 0.0)
        peak = float(hist_metrics.get("peak_kw") or 0.0)
        lines.append(
            f"- **Lectura en {_period(target_period or '')}:** **{kwh:,.1f} kWh**"
            + (f" y pico máximo de **{peak:,.1f} kW**." if peak > 0 else ".")
        )
    if node.electrician_check:
        lines.append(f"- **Acción técnica sugerida:** {node.electrician_check}")
    if node.verification_note:
        lines.append(f"- **Nota de verificación:** {node.verification_note}")

    return _attach_contract_to_reply(
        _answer(
            "\n".join(lines),
            topic="equipment",
            period=target_period,
            guide={
                "kind": "equipment",
                "month": target_period,
                "circuit": node.id,
                "label": node.friendly_name,
                "area": node.area_id,
                "floor": node.floor_number,
                "navigate": False,
            },
            options=[
                {"label": "Ver en el unifilar", "question": f"¿De dónde se alimenta {node.dwg_code}?"},
                {"label": "Compara mayo y junio", "question": "Compara mayo y junio"},
            ],
            source="Mapa validado de topología y telemetría de la sede",
            periods=[target_period] if target_period else [],
            equipment=[node.id],
            boards=[node.tablero] if node.tablero else [],
            area=node.area_id,
            metric="equipment",
            domain="data",
        ),
        dashboard,
    )


def query_contextual(
    question: str,
    dashboard: dict[str, Any],
    *,
    state: ConversationState | None = None,
    load_month=None,
    owner_id: str | None = None,
) -> dict[str, Any] | None:
    """Resuelve cadena del jurado, memoria multi-turno, anomalías, proyecciones y aclaraciones.

    Respeta estrictamente la separación de main: si la pregunta pertenece a estructura del plano,
    secciones indexadas o memoria Excel pegada, cede el paso al flujo `network_answers`.
    """
    data = _ensure_agent_data(dashboard)
    words = _words(question)
    wants_peak_hp = _wants_peak_hp(words)
    available = _available_months(dashboard, data)
    default_year = (dashboard.get("selected_month") or (available[-1] if available else "2026"))[:4]
    explicit_months = extract_explicit_months(question, default_year)
    topo = get_topology_contract(dashboard)
    matched_nodes = resolve_topology_entities(question, topo)
    explicit_equipment = [n.id for n in matched_nodes]
    explicit_area = _extract_area(words)
    site_name = _site_label(dashboard, state)

    resolved: ResolvedTurnContext | None = None
    if state is not None:
        resolved = resolve_followup_context(
            state,
            question,
            explicit_months=explicit_months,
            explicit_equipment=explicit_equipment,
            explicit_area=explicit_area,
            selected_month=dashboard.get("selected_month"),
        )
        effective_periods = resolved.periods
        effective_equipment = resolved.equipment
        effective_area = resolved.area
    else:
        effective_periods = explicit_months
        effective_equipment = explicit_equipment
        effective_area = explicit_area

    # Si es una consulta estructural o seguimiento sobre documentos/Excel del plano, delegar al dominio network
    if network_answers.asks_network(question) or (resolved and resolved.is_plan_document_followup):
        if data.get("red_electrica"):
            return _network_reply_with_context(
                question,
                data,
                explicit_months,
                dashboard,
                force_documents=bool(resolved and resolved.is_plan_document_followup and not network_answers.asks_network(question)),
            )
        if (not isinstance(dashboard.get("agent_data"), dict) and topo.nodes) or get_measurement_contract(dashboard) is not None:
            return _format_topology_network_fallback(question, dashboard, site_name)
        return None

    guide_request = bool(re.search(r"acompana|muestrame|llevame|guiame|abre el recibo|ver en el panel", words))

    # 1. Reanudación directa de aclaración pendiente
    if resolved and resolved.resumed_from_clarification and resolved.resumed_topic:
        resumed_topic = resolved.resumed_topic
        if resumed_topic in {"comparison", "cause_analysis", "equipment_attribution"}:
            if len(effective_periods) >= 2:
                comp = get_period_comparison(
                    effective_periods[0], effective_periods[1], dashboard, load_month=load_month, owner_id=owner_id
                )
                if resumed_topic == "cause_analysis":
                    return _format_cause_reply(
                        comp, site_name, dashboard=dashboard, load_month=load_month, include_peak_hp=wants_peak_hp
                    )
                if resumed_topic == "equipment_attribution":
                    return _format_equipment_attribution_reply(
                        comp, site_name, navigate=guide_request, dashboard=dashboard, load_month=load_month, include_peak_hp=wants_peak_hp
                    )
                return _format_comparison_reply(
                    comp, site_name, navigate=guide_request, dashboard=dashboard, load_month=load_month
                )
            if len(effective_periods) == 1:
                comp = get_period_comparison(
                    _prev_ym(effective_periods[0]), effective_periods[0], dashboard, load_month=load_month, owner_id=owner_id
                )
                return (
                    _format_cause_reply(
                        comp, site_name, dashboard=dashboard, load_month=load_month, include_peak_hp=wants_peak_hp
                    )
                    if resumed_topic == "cause_analysis"
                    else _format_comparison_reply(comp, site_name, dashboard=dashboard, load_month=load_month)
                )
        elif resumed_topic == "equipment" and matched_nodes:
            reply = _format_topology_entity_reply(matched_nodes, dashboard, site_name, resolved.primary_month)
            return _enrich_reply_with_peak_hp(reply, dashboard, load_month=load_month) if wants_peak_hp else reply

    # 2a. Cierre del mes en curso (y el siguiente) proyectado desde la telemetría medida, con la tarifa del recibo.
    #     Si se pide otro mes, o no hay telemetría, responde el pronóstico por contratos (2b).
    outlook = data.get("outlook")
    if outlook and re.search(
        r"proyecc|proyect|pronostic|cierre|cerrar el mes|vamos a pagar|pagaremos|proximo mes|siguiente mes|mes que viene",
        words,
    ):
        horizon = {outlook["current"]["ym"], (outlook.get("next") or {}).get("ym")}
        if not explicit_months or set(explicit_months) <= horizon:
            return _outlook(outlook, guide_request)

    # 2b. Proyecciones (Turno 4 del jurado: «¿Qué esperamos para septiembre?»)
    if _FORECAST_RE.search(words) or (
        explicit_months
        and explicit_months[-1] == "2026-09"
        and re.search(r"espera|viene|cierre|proximo|siguiente|pronost|proyect|estim", words)
    ):
        if explicit_months:
            target_ym = explicit_months[-1]
        elif re.search(r"septiembre|setiembre", words):
            target_ym = f"{default_year}-09"
        else:
            latest = available[-1] if available else (dashboard.get("selected_month") or "2026-08")
            year, mon = int(latest[:4]), int(latest[5:7])
            target_ym = f"{year + 1}-01" if mon == 12 else f"{year}-{mon + 1:02d}"

        cutoff_match = re.search(r"hasta\s+(" + "|".join(MONTHS) + r")(?:\s+(?:de\s+)?(20\d{2}))?", words)
        if cutoff_match:
            c_month = MONTHS.index(cutoff_match.group(1)) + 1
            c_year = cutoff_match.group(2) or default_year
            cutoff_ym = f"{c_year}-{c_month:02d}"
        else:
            cutoff_ym = _prev_ym(target_ym)
        return _format_forecast_reply(target_ym, cutoff_ym, dashboard, site_name, owner_id=owner_id)

    # 3. Análisis de causa (Turno 2 del jurado: «¿Por qué cambió?»)
    if _CAUSE_RE.search(words) or (resolved and resolved.is_cause_followup):
        if len(effective_periods) >= 2:
            comp = get_period_comparison(
                effective_periods[0], effective_periods[1], dashboard, load_month=load_month, owner_id=owner_id
            )
            return _format_cause_reply(
                comp, site_name, dashboard=dashboard, load_month=load_month, include_peak_hp=wants_peak_hp
            )
        if len(effective_periods) == 1:
            target_ym = effective_periods[0]
            base_ym = _prev_ym(target_ym)
            if base_ym in available or use_mock_analytics():
                comp = get_period_comparison(
                    base_ym, target_ym, dashboard, load_month=load_month, owner_id=owner_id
                )
                return _format_cause_reply(
                    comp, site_name, dashboard=dashboard, load_month=load_month, include_peak_hp=wants_peak_hp
                )
        clar = build_clarification(
            "periods",
            original_question=question,
            intended_topic="cause_analysis",
            available_months=available,
        )
        return _answer(
            clar.prompt,
            topic="clarify",
            period=dashboard.get("selected_month"),
            options=clar.options,
            clarification=clar,
            domain="general",
        )

    # 4. Atribución a equipos/tableros (Turno 3 del jurado: «¿En qué equipo se ve?»)
    if _EQUIPMENT_ATTR_RE.search(words) or (resolved and resolved.is_equipment_followup):
        if len(effective_periods) >= 2:
            comp = get_period_comparison(
                effective_periods[0], effective_periods[1], dashboard, load_month=load_month, owner_id=owner_id
            )
            return _format_equipment_attribution_reply(
                comp,
                site_name,
                equipment_filter=explicit_equipment or None,
                navigate=guide_request,
                dashboard=dashboard,
                load_month=load_month,
                include_peak_hp=wants_peak_hp,
            )
        if len(effective_periods) == 1:
            target_ym = effective_periods[0]
            base_ym = _prev_ym(target_ym)
            if base_ym in available or use_mock_analytics():
                comp = get_period_comparison(
                    base_ym, target_ym, dashboard, load_month=load_month, owner_id=owner_id
                )
                return _format_equipment_attribution_reply(
                    comp,
                    site_name,
                    equipment_filter=explicit_equipment or None,
                    navigate=guide_request,
                    dashboard=dashboard,
                    load_month=load_month,
                    include_peak_hp=wants_peak_hp,
                )
        if dashboard.get("selected_month"):
            return _format_anomalies_reply(
                dashboard["selected_month"],
                dashboard,
                site_name,
                equipment=effective_equipment[0] if effective_equipment else None,
                area_id=effective_area,
                owner_id=owner_id,
                load_month=load_month,
                include_peak_hp=wants_peak_hp,
            )
        clar = build_clarification(
            "periods",
            original_question=question,
            intended_topic="equipment_attribution",
            available_months=available,
        )
        return _answer(clar.prompt, topic="clarify", options=clar.options, clarification=clar, domain="general")

    # 5. Comparativa de dos meses (Turno 1 del jurado: «Compara mayo y junio»)
    if _COMPARE_RE.search(words) and not re.search(r"reactiv", words):
        if len(effective_periods) >= 2:
            m1, m2 = effective_periods[0], effective_periods[1]
            if not use_mock_analytics() and any(m not in available for m in (m1, m2)):
                missing = [m for m in (m1, m2) if m not in available]
                return _answer(
                    f"La sede **{site_name}** no tiene datos cargados para **{_period(missing[0])}**. "
                    f"Los meses disponibles son: {', '.join(_period(m) for m in available[-5:])}.",
                    topic="clarify",
                    period=dashboard.get("selected_month"),
                    options=[{"label": "Compara mayo y junio", "question": "Compara mayo y junio"}],
                    domain="general",
                )
            comp = get_period_comparison(m1, m2, dashboard, load_month=load_month, owner_id=owner_id)
            return _format_comparison_reply(
                comp, site_name, navigate=guide_request, dashboard=dashboard, load_month=load_month
            )

        if not re.search(r"todo el periodo|todos los recibos|que mes|mayor costo", words):
            clar = build_clarification(
                "periods",
                original_question=question,
                intended_topic="comparison",
                available_months=available,
                partial_periods=effective_periods,
            )
            return _answer(
                clar.prompt,
                topic="clarify",
                period=dashboard.get("selected_month"),
                options=clar.options,
                clarification=clar,
                domain="general",
            )

    # 6. Consulta combinada de anomalías +30 %, consumo nocturno (23:00-07:00) y pico en Hora Punta (18:00-23:00)
    if (
        re.search(r"nocturn|madrugada|puertas cerradas|23:00", words)
        and wants_peak_hp
    ):
        target_ym = (
            effective_periods[-1]
            if effective_periods
            else (resolved.primary_month if resolved and resolved.primary_month else dashboard.get("selected_month"))
        )
        return _format_combined_incidents_reply(dashboard, site_name, target_ym, load_month=load_month)

    # 6b. Detección de anomalías / eventos / alarmas (con contrato Persona 2)
    if _ANOMALY_RE.search(words):
        target_ym = (
            effective_periods[-1]
            if effective_periods
            else (resolved.primary_month if resolved and resolved.primary_month else dashboard.get("selected_month"))
        )
        return _format_anomalies_reply(
            target_ym or "2026-06",
            dashboard,
            site_name,
            equipment=effective_equipment[0] if effective_equipment else None,
            area_id=effective_area,
            owner_id=owner_id,
            load_month=load_month,
            include_peak_hp=wants_peak_hp,
        )

    # 7. Consulta directa por equipo/tablero (explícito o heredado al cambiar de dominio plano -> datos)
    resolved_nodes = list(matched_nodes)
    if not resolved_nodes and resolved and resolved.switched_domain and resolved.domain == "data" and effective_equipment:
        node_map = {n.id: n for n in topo.nodes}
        resolved_nodes = [node_map[eid] for eid in effective_equipment if eid in node_map]

    if resolved_nodes and not re.search(
        r"que\s+equipo\s+(?:consumio|tuvo)|mayor\s+(?:consumo|pico)|apag", words
    ):
        if len(effective_periods) >= 2:
            comp = get_period_comparison(
                effective_periods[0], effective_periods[1], dashboard, load_month=load_month, owner_id=owner_id
            )
            return _format_equipment_attribution_reply(
                comp,
                site_name,
                equipment_filter=[n.id for n in resolved_nodes],
                navigate=guide_request,
                dashboard=dashboard,
                load_month=load_month,
                include_peak_hp=wants_peak_hp,
            )
        target_period = (
            effective_periods[-1]
            if effective_periods
            else (resolved.primary_month if resolved else dashboard.get("selected_month"))
        )
        reply = _format_topology_entity_reply(resolved_nodes, dashboard, site_name, target_period)
        return _enrich_reply_with_peak_hp(reply, dashboard, load_month=load_month) if wants_peak_hp else reply

    return None


def query(
    question: str,
    dashboard: dict,
    scope: str,
    previous_topic: str | None,
    previous_month: str | None,
    *,
    state: ConversationState | None = None,
    load_month=None,
    owner_id: str | None = None,
) -> dict | None:
    data = _ensure_agent_data(dashboard)
    words = _words(question)
    invoices = {row["ym"]: row for row in data.get("invoices", []) if row.get("ym")}
    histories = data.get("history", {})
    periods = set(_available_months(dashboard, data))
    year = (dashboard.get("selected_month") or max(periods, default="2026"))[:4]
    requested = _explicit_months(words, year)
    follow_up = bool(re.match(r"\W*(?:y\b|cuanto cambio|cuanto cambia|pagamos mas o menos)", words))
    guide_request = bool(re.search(r"acompana|muestrame|llevame|guiame|abre el recibo|ver en el panel", words))

    effective_prev_month = previous_month or (state.active_month if state else None)
    effective_prev_topic = previous_topic or (state.last_topic if state else None)
    if effective_prev_topic == "network" and network_answers.is_data_question(question) and not network_answers.asks_network(question):
        effective_prev_topic = None

    selected = (
        requested[-1]
        if requested
        else effective_prev_month
        if (follow_up or guide_request) and effective_prev_month
        else dashboard.get("selected_month")
    )

    if network_answers.asks_network(question):
        if data.get("red_electrica"):
            return _network_reply_with_context(question, data, requested, dashboard)
        if not isinstance(dashboard.get("agent_data"), dict) or get_measurement_contract(dashboard) is not None:
            return _format_topology_network_fallback(question, dashboard, _site_label(dashboard, state))
        return network_answers.answer(question, data, requested, dashboard.get("selected_month"))

    if re.fullmatch(
        r"[\s¡!¿?,.]*((hola|buenos dias|buenas tardes|buenas noches)([\s¡!¿?,.]+como estas)?|como estas)[\s¡!¿?,.]*",
        words,
    ):
        return _answer(
            f"Hola. Estoy conectado a **{_site_label(dashboard, state)}**. "
            "Puedo comparar meses, explicar por qué cambió la factura, ubicar el equipo responsable, revisar el plano unifilar o proyectar el siguiente mes.",
            topic="help",
            period=dashboard.get("selected_month"),
            options=CHOICES,
            domain="general",
        )

    # Primero evaluar consultas contextuales / cadena del jurado / contratos Persona 1 y 2
    contextual = query_contextual(
        question, dashboard, state=state, load_month=load_month, owner_id=owner_id
    )
    if contextual is not None:
        return contextual

    if re.search(r"que gasto mas|que es lo que mas (gasto|cuesta)", words) and not re.search(
        r"equipo|circuito|mes|factur|recibo|kwh|pico", words
    ):
        clar = build_clarification("metric", original_question=question, intended_topic="bill")
        return _answer(clar.prompt, topic="clarify", options=clar.options, clarification=clar, domain="general")

    wants_peak_hp = _wants_peak_hp(words)
    if (
        re.search(r"\bconsum\w*|\bkwh\b", words)
        and not re.search(r"equipo|circuito|chiller|reactiv", words)
        and (requested or re.search(r"que mes|cuanto consum|pico|hora\s*punta|demanda", words))
    ):
        comparable = bool(re.search(r"que mes|todo el periodo|todos los recibos", words))
        if any(period not in periods for period in requested):
            missing = next(p for p in requested if p not in periods)
            if missing >= max(periods, default="2026-08"):
                return _format_forecast_reply(
                    missing, _prev_ym(missing), dashboard, _site_label(dashboard, state), owner_id=owner_id
                )
            return _answer("La sede no tiene datos disponibles para ese periodo.")
        reply = _consumption(
            requested or (sorted(invoices) if comparable else ([selected] if selected else [])),
            invoices,
            histories,
            dashboard["exchange_rate"],
            bool(requested),
        )
        if wants_peak_hp:
            return _enrich_reply_with_peak_hp(reply, dashboard, load_month=load_month)
        return _attach_contract_to_reply(reply, dashboard)

    if "reactiv" in words:
        topic = "reactive"
    elif re.search(r"apag|dejo de funcionar", words):
        topic = "shutdown"
    elif re.search(r"\b(equipo[s]?|electrodomestico[s]?|chiller[s]?)\b", words) and re.search(
        r"consum|pico|demanda|gasto|energia|mas", words
    ):
        topic = "equipment_peak" if re.search(r"\bpico|demanda|\bkw\b", words) and "kwh" not in words else "equipment"
    elif re.search(r"recibo|pagamos|cargos?|que mes|mayor costo", words) or (
        "factur" in words and (scope == "all_invoices" or requested or re.search(r"total|cuanto|compar|evolucion", words))
    ):
        topic = "bill"
    elif not (follow_up or guide_request):
        return None
    else:
        topic = effective_prev_topic

    if (follow_up or guide_request) and effective_prev_topic and not re.search(
        r"reactiv|apag|equipo|chiller|factur|recibo", words
    ):
        topic = effective_prev_topic
    if topic is None and guide_request and requested:
        topic = "bill"
    if topic is None:
        clar = build_clarification("metric", original_question=question, intended_topic="bill")
        return _answer(clar.prompt, topic="clarify", options=clar.options, clarification=clar, domain="general")

    if topic == "forecast" and requested:
        return _format_forecast_reply(
            requested[-1], _prev_ym(requested[-1]), dashboard, _site_label(dashboard, state), owner_id=owner_id
        )

    chosen = requested or (
        sorted(invoices)
        if not follow_up
        and (scope == "all_invoices" or (not guide_request and re.search(r"todo el periodo|entre todos|que mes|evolucion", words)))
        else [selected] if selected else []
    )
    if (
        follow_up
        and effective_prev_month
        and requested
        and topic in {"bill", "reactive", "comparison"}
        and re.search(r"cambi|mas o menos|compar|frente|contra", words)
    ):
        chosen = list(dict.fromkeys([effective_prev_month, *chosen]))

    if not chosen:
        return _answer("La sede todavía no tiene un periodo disponible para esta consulta.")
    if any(period not in periods for period in chosen):
        missing = next(p for p in chosen if p not in periods)
        if missing >= max(periods, default="2026-08"):
            return _format_forecast_reply(
                missing, _prev_ym(missing), dashboard, _site_label(dashboard, state), owner_id=owner_id
            )
        return _answer(f"La sede no tiene datos disponibles para {_period(missing)}.")

    if topic in {"reactive", "bill"}:
        reply = _billing(topic, chosen, invoices, histories, dashboard["exchange_rate"], guide_request,
                         data.get("outlook"))
        if requested and reply["period"] != dashboard["selected_month"] and not guide_request:
            reply["guide"] = {"kind": "period", "month": reply["period"], "navigate": True}
        if wants_peak_hp:
            return _enrich_reply_with_peak_hp(reply, dashboard, load_month=load_month)
        return _attach_contract_to_reply(reply, dashboard)
    if topic in {"equipment", "equipment_peak", "shutdown"}:
        reply = _telemetry(topic, chosen, data, dashboard, guide_request)
        if wants_peak_hp and reply.get("peak_demand") is None:
            return _enrich_reply_with_peak_hp(reply, dashboard, load_month=load_month)
        return _attach_contract_to_reply(reply, dashboard)
    return None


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
        return _answer(
            f"{status} en {_period(target)}.{detail} El costo se confirma con la factura.",
            topic,
            target,
            guide=guide,
            periods=chosen,
            domain="data",
        )
    if len(recorded) == 1:
        value = recorded[target]
        text = f"En {_period(target)}, el {concept} fue de **{_money(value)}**{' con IGV' if reactive else ''}."
    elif len(recorded) == 2:
        base = chosen[0]
        diff = recorded[target] - recorded[base]
        variation = (
            f"{_money(abs(diff))} {'más' if diff > 0 else 'menos'} que en {_period(base)}"
            if diff
            else f"igual que en {_period(base)}"
        )
        text = (
            f"En {_period(target)}, el {concept} fue de **{_money(recorded[target])}**, {variation}. "
            f"El importe de {_period(base)} fue {_money(recorded[base])}."
        )
        if not reactive:
            components = (
                ("energía", "subtotal_energia_usd", rate * 1.18),
                ("potencia", "potencia_usd", rate * 1.18),
                ("peajes y cargos regulados", "total_peajes_pen", 1.0),
            )
            changes = [
                ((invoices[target][key] - invoices[base][key]) * factor, name)
                for name, key, factor in components
                if key in invoices[base] and key in invoices[target]
            ]
            if changes:
                delta, name = max(changes, key=lambda item: abs(item[0]))
                if delta:
                    text += (
                        f" La mayor variación entre esos conceptos fue en {name}: "
                        f"{_money(abs(delta))} {'de aumento' if delta > 0 else 'de reducción'}."
                    )
    else:
        target = max(recorded, key=recorded.get)
        text = (
            f"Entre {_period(chosen[0])} y {_period(chosen[-1])}, el mayor {concept} fue en "
            f"**{_period(target)}**, con **{_money(recorded[target])}**. "
            f"El total de los {len(recorded)} recibos para este concepto fue {_money(sum(recorded.values()))}."
        )
    guide = {"kind": "reactive" if reactive else "bill", "month": target, "navigate": navigate}
    return _answer(text, topic, target, guide=guide, source="Recibos de Kallpa", periods=chosen, metric=topic, domain="data")


def _telemetry(
    topic: str,
    chosen: list[str],
    data: dict,
    dashboard: dict,
    navigate: bool,
    equipment: str = "",
) -> dict:
    target = chosen[-1]
    catalog = {row["normalized_code"]: row for row in data.get("catalog", [])}
    cutoff = dashboard.get("iot_status", {}).get("replay_as_of")
    if topic == "shutdown":
        events = [
            event
            for event in data.get("events", [])
            if event["at"][:7] in chosen and (not cutoff or event["confirmed_at"] < cutoff[:19])
        ]
        if not events:
            return _answer(
                f"No hay un apagado verificable en {_period(target)}. Un hueco de datos deja el estado desconocido.",
                topic,
                target,
                periods=chosen,
                domain="data",
            )
        event = events[0]
        code = event["code"]
        asset = catalog.get(code, {})
        name = asset.get("friendly_name", code)
        text = (
            f"**Apagado probable de {name}** el {event['at'].replace('T', ' ')}. "
            f"Antes de la caída registró {event['before_kw']:.1f} kW en promedio, y la corriente bajó "
            "mientras el punto conservó voltaje. El costo evitado requiere una línea base comparable."
        )
        return _answer(
            text,
            topic,
            event["at"][:7],
            source="Lecturas por minuto de potencia, corriente y voltaje",
            periods=chosen,
            equipment=[code],
            domain="data",
        )

    peak = topic == "equipment_peak"
    metric = "peak_kw" if peak else "energy_kwh"
    monthly = defaultdict(dict)
    for period in chosen:
        for code, stats in data.get("history", {}).get(period, {}).get("circuits", {}).items():
            point = catalog.get(code)
            if point and (point.get("parent_code") or code.startswith("chiller")) and metric in stats:
                monthly[code][period] = stats[metric]
    comparable = {
        code: values
        for code, values in monthly.items()
        if len(values) == len(chosen) and (not equipment or code == equipment)
    }
    if not comparable:
        return _answer(
            "Hace falta telemetría comparable de los equipos o circuitos para identificar el mayor impacto del periodo.",
            topic,
            target,
            periods=chosen,
            domain="data",
        )
    aggregate = max if peak else sum
    code = max(comparable, key=lambda key: aggregate(comparable[key].values()))
    values = comparable[code]
    point = catalog[code]
    target = max(values, key=values.get)
    value = aggregate(values.values())
    window = _period(chosen[0]) if len(chosen) == 1 else f"{_period(chosen[0])} a {_period(chosen[-1])}"
    text = (
        f"**{point['friendly_name']}** registró "
        f"{'un pico' if peak else 'un consumo'}{' máximo entre puntos comparables' if not equipment else ''} en {window}, con "
        f"**{value:,.1f} {'kW' if peak else 'kWh'}**. Es un punto prioritario para revisar "
        f"{'el cargo por demanda' if peak else 'el costo de energía'} de la sede."
    )
    guide = {
        "kind": "equipment",
        "month": target,
        "circuit": code,
        "label": point["friendly_name"],
        "area": point["area_id"],
        "floor": point.get("floor_number"),
        "navigate": navigate,
        "value": round(value, 1),
        "unit": "kW" if peak else "kWh",
        "window": window,
    }
    return _answer(
        text,
        topic,
        target,
        guide=guide,
        source="Histórico de circuitos medidos",
        periods=chosen,
        equipment=[code],
        boards=[point["tablero"]] if point.get("tablero") else [],
        area=point.get("area_id"),
        metric=metric,
        domain="data",
    )


def _consumption(months: list[str], invoices: dict, history: dict, rate: float, explicit: bool) -> dict:
    if not months:
        return _answer("La sede aún no tiene recibos de meses completos para comparar.")
    values = {month: invoices[month].get("medidor_kwh", 0) for month in months if month in invoices}
    target = months[-1]
    if len(values) == len(months) and all(value > 0 for value in values.values()):
        target = max(values, key=values.get)
        text = (
            f"De {_period(min(months))} a {_period(max(months))}, el mayor consumo fue en {_period(target)}, "
            f"con **{values[target]:,.1f} kWh** registrados en el medidor."
            if len(months) > 1
            else f"En {_period(target)}, el medidor registró **{values[target]:,.1f} kWh**."
        )
        invoice = invoices[target]
        total = total_pen(invoice, rate)
        if total > 0:
            text += f" La factura de ese mes fue de **{_money(total)}**."
        guide = {"kind": "consumption", "month": target, "navigate": True, "change_period": explicit}
        return _answer(
            text,
            "consumption",
            target,
            guide=guide,
            source="Energía activa del medidor en los recibos",
            periods=months,
            metric="consumption",
            domain="data",
        )
    value = history.get(target, {}).get("site", {}).get("energy_kwh")
    if len(months) > 1:
        return _answer(
            "Faltan lecturas de meses completos para comparar el consumo.",
            "consumption",
            target,
            periods=months,
            domain="data",
        )
    text = (
        f"En {_period(target)}, los alimentadores registran **{value:,.1f} kWh** hasta el corte disponible. Recibo pendiente."
        if value is not None
        else f"Aún no hay lecturas disponibles en {_period(target)}. Recibo pendiente."
    )
    return _answer(
        text,
        "consumption",
        target,
        source="Histórico de alimentadores" if value is not None else None,
        periods=months,
        metric="consumption",
        domain="data",
    )


def apply_decision(
    plan,
    dashboard: dict,
    load_month,
    question: str,
    *,
    state: ConversationState | None = None,
    owner_id: str | None = None,
) -> dict:
    # Mantener prioridad sobre la cadena contextual y los contratos nuevos incluso cuando decide Gemini
    contextual = query_contextual(
        question, dashboard, state=state, load_month=load_month, owner_id=owner_id
    )
    if contextual is not None:
        return contextual

    data = _ensure_agent_data(dashboard)
    active = dashboard["selected_month"]
    invoices = {entry["ym"]: entry for entry in data["invoices"]}
    periods = set(_available_months(dashboard, data))
    words = _words(question)
    literal_months = _explicit_months(words, (active or max(periods, default="2026"))[:4])
    requested = literal_months or list(dict.fromkeys(plan.months))
    compare_complete = plan.compare_complete and not (len(literal_months) == 1)
    if any(not re.fullmatch(r"20\d{2}-(?:0[1-9]|1[0-2])", month) or month not in periods for month in requested):
        future = next(
            (m for m in requested if re.fullmatch(r"20\d{2}-(?:0[1-9]|1[0-2])", m) and m > max(periods, default="2026-08")),
            None,
        )
        if future:
            return _format_forecast_reply(
                future, _prev_ym(future), dashboard, _site_label(dashboard, state), owner_id=owner_id
            )
        return _answer("La sede no tiene datos disponibles para ese periodo. Puedo consultar otro mes del panel.")

    chosen = (
        sorted(month for month in (requested or invoices) if month in invoices)
        if compare_complete
        else requested or ([active] if active else [])
    )
    if not chosen:
        return _answer("La sede aún no tiene recibos de meses completos para comparar.")
    target = chosen[-1]
    topic = plan.topic
    if (
        topic == "equipment_peak"
        and re.search(r"\bconsum\w*|\bkwh\b", question, re.IGNORECASE)
        and not re.search(r"\bpico\b|\bdemanda\b|\bpotencia\b|\bkw\b", question, re.IGNORECASE)
    ):
        topic = "equipment"

    # Conservado exactamente del último commit en main: preguntas de datos NO van a network
    if topic == "network" and network_answers.is_data_question(question) and not network_answers.asks_network(question):
        topic = "anomalies" if re.search(r"evento|anomal|alarma", words) else "consumption"

    wants_peak_hp = _wants_peak_hp(words)
    if topic == "network" or network_answers.asks_network(question):
        if data.get("red_electrica"):
            reply = _network_reply_with_context(question, data, requested, dashboard)
        elif not isinstance(dashboard.get("agent_data"), dict) or get_measurement_contract(dashboard) is not None:
            reply = _format_topology_network_fallback(question, dashboard, _site_label(dashboard, state))
        else:
            reply = network_answers.answer(question, data, requested, active)
    elif topic in {"help", "general", "clarify"}:
        reply = _answer(
            plan.text or "Puedo ayudarte a entender cargos y consumo, y mostrarte la evidencia en el panel.",
            topic,
            target,
            periods=chosen,
            domain="general",
        )
    elif topic in {"bill", "reactive"}:
        reply = _billing(topic, chosen, invoices, data["history"], dashboard["exchange_rate"], plan.navigate)
        if wants_peak_hp:
            reply = _enrich_reply_with_peak_hp(reply, dashboard, load_month=load_month)
        else:
            reply = _attach_contract_to_reply(reply, dashboard)
    elif topic == "consumption":
        reply = _consumption(
            chosen, invoices, data["history"], dashboard["exchange_rate"], bool(literal_months and not compare_complete)
        )
        if wants_peak_hp:
            reply = _enrich_reply_with_peak_hp(reply, dashboard, load_month=load_month)
        else:
            reply = _attach_contract_to_reply(reply, dashboard)
    elif topic in {"equipment", "equipment_peak", "shutdown"}:
        reply = _telemetry(topic, chosen, data, dashboard, plan.navigate, plan.equipment)
        if wants_peak_hp and reply.get("peak_demand") is None:
            reply = _enrich_reply_with_peak_hp(reply, dashboard, load_month=load_month)
        else:
            reply = _attach_contract_to_reply(reply, dashboard)
    else:
        report = load_month(target) if load_month and target != active else dashboard
        extra_peak = None
        if topic == "peak":
            peak = report.get("peak_demand_hp") or {}
            extra_peak = _extract_peak_hp_summary(report, target, load_month=load_month)
            devices = ", ".join(item["friendly_name"] for item in (peak.get("devices") or [])[:3])
            value = peak.get("peak_kw", 0)
            text = (
                (
                    f"En {_period(target)}, el pico en hora punta (18:00 a 23:00) fue de **{value:,.1f} kW**."
                    + (f" Los puntos con mayor demanda en ese corte fueron {devices}." if devices else "")
                )
                if value
                else "Aún no hay un pico medido en hora punta para este periodo."
            )
        elif topic == "night":
            closed = report.get("closed_doors_analysis") or {}
            value = closed.get("total_night_energy_pen", 0)
            total = closed.get("night_kwh", 0)
            text = (
                f"En {_period(target)}, el consumo de cierre ({closed.get('window', '23:00 a 07:00')}) sumó "
                f"**{total:,.1f} kWh**, con un costo estimado de **{_money(value)}**."
                if total
                else "Aún no hay lecturas del horario de cierre para este periodo."
            )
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
        reply = _answer(
            text,
            topic,
            target,
            source="Indicadores verificados del panel",
            periods=chosen,
            domain="data",
            peak_demand=extra_peak,
        )
        if wants_peak_hp and reply.get("peak_demand") is None and topic in {"night", "anomalies", "savings"}:
            reply = _enrich_reply_with_peak_hp(reply, report, load_month=load_month)
        else:
            reply = _attach_contract_to_reply(reply, report)

    guide = reply.get("guide")
    target = reply.get("period") or target
    if plan.targets:
        eligible = [
            item for item in dict.fromkeys(plan.targets) if item != "equipment" or (guide and guide.get("circuit"))
        ]
        if eligible:
            guide = {**(guide or {}), "kind": eligible[0], "month": target, "navigate": plan.navigate, "targets": eligible}
    if topic in {"consumption", "equipment", "equipment_peak"} and guide and guide.get("kind") in {"consumption", "equipment"}:
        guide["navigate"] = True
    if not guide and requested and target != active:
        guide = {"kind": "period", "month": target, "navigate": True}
    elif guide and requested and target != active and not guide.get("navigate"):
        guide = {"kind": "period", "month": target, "navigate": True}
    elif guide and not guide.get("navigate") and not plan.targets:
        guide = None
    reply["guide"] = guide
    if plan.suggestions:
        reply["options"] = [
            {"label": suggestion[:100], "question": suggestion[:135]}
            for suggestion in plan.suggestions[:2]
            if suggestion.strip()
        ]
    return reply