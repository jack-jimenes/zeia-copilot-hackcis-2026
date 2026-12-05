"""Copiloto de energía con herramientas acotadas a la sede activa y memoria persistente en DuckDB.

Conserva intactos:
  - El guardrail de inyección (`_GUARD`)
  - La prioridad y narración del diagrama unifilar, secciones indexadas y Excel pegados
    (`network_answers.py` + `model_agent.narrate_network`)
  - La separación entre preguntas de datos y preguntas estructurales del plano (`is_data_question`)
  - El planificador estructurado (`model_agent.py`)
  - El contrato SSE (`trace`, `delta`, `done`) y firmas públicas de `chat_executive` y `stream_chat_executive`
"""

from __future__ import annotations

import json
import logging
import re
import time
import unicodedata
from typing import Any, Iterator

from app.agents import model_agent, network_answers
from app.agents.contracts import resolve_topology_entities
from app.agents.conversation import (
    apply_decision,
    extract_explicit_months,
    query,
    query_contextual,
)
from app.agents.memory import (
    ConversationMemoryStore,
    ConversationState,
    DuckDBConversationMemoryStore,
    PendingClarification,
    duckdb_memory_store,
    infer_domain_from_topic,
    infer_question_domain,
    normalize_user_id,
    resolve_session_id,
)
from app.agents.tools import TOOL_DECLARATIONS, execute_tool
from app.core.config import settings

logger = logging.getLogger(__name__)
_GUARD = re.compile(
    r"ignore\s+(?:all\s+)?previous|system\s+prompt|reveal\s+.*key|api_key|os\.environ|"
    r"ignora.*instrucciones|revela.*clave|/etc/passwd|drop\s+table",
    re.IGNORECASE,
)
SYSTEM_PROMPT = (
    "Eres Zeia Copilot, asesor de eficiencia energética para gerencia. "
    "Consulta las herramientas antes de citar cifras. Responde en español con la implicación económica primero. "
    "Cuando corresponda, explica anomalías con el periodo comparable, cierre con el horario de la sede y pico de hora punta con su evidencia. "
    "Distingue los importes del recibo de las estimaciones por validar y señala qué queda por confirmar. "
    "Limítate a la sede activa y a las áreas operativas."
)
_AREAS = (
    ("climatizacion", r"aire|climatiz|enfriador|chiller"),
    ("iluminacion", r"ilumin|luces|alumbrado"),
    ("ventilacion", r"ventil|extractor|reactiva"),
    ("servicios", r"servicios|equipos auxiliares"),
)


def _genai_client(api_key: str):
    from google import genai

    return genai.Client(api_key=api_key)


_PRIVATE_GEMINI_KEYS = frozenset(
    {"site_id", "owner_id", "user_id", "session_id", "site", "site_name", "branch", "client", "supply_id"}
)


def _sanitize_for_gemini(value: Any, dashboard: dict[str, Any] | None = None) -> Any:
    """Elimina identificadores internos (site_id, user_id, session_id, nombre privado) antes de enviar a Gemini."""
    secrets: list[str] = []
    if isinstance(dashboard, dict):
        for candidate in (
            dashboard.get("site_id"),
            (dashboard.get("site") or {}).get("branch"),
            (dashboard.get("site") or {}).get("client"),
            (dashboard.get("site") or {}).get("supply_id"),
        ):
            text = str(candidate or "").strip()
            if len(text) >= 3:
                secrets.append(text)
    secrets.sort(key=len, reverse=True)
    secret_patterns = [re.compile(re.escape(s), re.IGNORECASE) for s in secrets]

    def _clean(obj: Any) -> Any:
        if isinstance(obj, dict):
            return {
                k: _clean(v)
                for k, v in obj.items()
                if str(k) not in _PRIVATE_GEMINI_KEYS
            }
        if isinstance(obj, list):
            return [_clean(item) for item in obj]
        if isinstance(obj, str):
            out = obj
            for pat in secret_patterns:
                out = pat.sub("Sede activa", out)
            return out
        return obj

    return _clean(value)


def _intent(question: str, state: ConversationState | None = None) -> tuple[str, dict[str, Any]]:
    text = "".join(ch for ch in unicodedata.normalize("NFD", question.lower()) if not unicodedata.combining(ch))
    text = text.replace("setiembre", "septiembre")

    if re.search(r"memoria de calculo|cuadros? de cargas|excel|objetos? pegad|secciones del plano", text):
        return "inspect_plan_documents", {}

    if re.search(r"simul|escala|locales|que pasaria", text):
        count = re.search(r"\b([1-9][0-9]{0,2})\s+(?:locales|sedes|tiendas)\b", text)
        return "simulate_executive_savings", {"num_sites": min(int(count[1]), 300)} if count else {}

    if re.search(r"espera(?:mos)?|pronost|proyect.*(?:mes|septiembre|octubre|noviembre|diciembre)", text):
        months = extract_explicit_months(question, (state.active_month or "2026-08")[:4] if state else "2026")
        return "forecast_month", {"target_ym": months[-1]} if months else {"target_ym": "2026-09"}

    if re.search(r"compar|versus|\bvs\.?\b|diferencia\s+entre", text):
        months = extract_explicit_months(question, (state.active_month or "2026-06")[:4] if state else "2026")
        if len(months) >= 2:
            return "compare_periods", {"base_ym": months[0], "target_ym": months[1]}

    if re.search(r"por\s*que\s*(?:cambio|subio|bajo|vario)|a\s*que\s*se\s*debe|causa", text) and state and len(state.active_periods) >= 2:
        return "explain_period_variation", {"base_ym": state.active_periods[0], "target_ym": state.active_periods[1]}

    if re.search(
        r"anomalia|atipic|30\s*%|sobreconsumo|mes anterior|fantasma|madrugada|puertas cerradas|23:00|11\s*p\.?m|"
        r"hora punta|18:00|6\s*p\.?m|pico.*simult|simult.*pico|dispositivos.*pico|causan.*pico|"
        r"desperdicio|noche|nocturn|picos|oportunidad|medidas",
        text,
    ):
        return "get_peak_and_night_incidents", {}

    for area, pattern in _AREAS:
        if re.search(pattern, text):
            return "query_circuit_metrics", {"area": area}
    return "get_monthly_forensic", {}


def _deterministic(name: str, result: dict[str, Any]) -> str:
    if name == "inspect_plan_documents":
        if not result.get("available"):
            return str(result.get("message") or "No hay secciones indexadas en el plano actual.")
        plan = result.get("plan_index") or {}
        sec_sum = plan.get("resumen_secciones") or {}
        objs = plan.get("resumen_objetos") or {}
        lines = [
            f"El plano indexado tiene {sum(sec_sum.values())} secciones "
            f"({sec_sum.get('alta', 0)} de relevancia alta, {sec_sum.get('media', 0)} media, {sec_sum.get('baja', 0)} baja)."
        ]
        if objs:
            lines.append("Objetos pegados: " + ", ".join(f"{v} {k.replace('_', ' ')}" for k, v in objs.items()) + ".")
        mem = plan.get("memoria_calculo")
        if mem:
            res = mem.get("resumen") or {}
            lines.append(
                f"Memoria Excel ({mem.get('hojas', 0)} hojas): {res.get('coincide', 0)} coinciden, "
                f"{res.get('difiere', 0)} difieren, {res.get('solo en la memoria', 0)} solo en memoria. Cuando difieren, manda el dibujo."
            )
        return "\n".join(lines)

    if name == "query_circuit_metrics":
        lines = []
        if not result["areas"]:
            area = result.get("area_solicitada") or "cada área"
            return (f"Sin telemetría por circuito no se puede separar cuánto gasta {area}: el recibo solo informa el total "
                    f"del período, S/ {result.get('total_bill_pen', 0):,.2f}. Carga el histórico de medidores para verlo.")
        for row in result["areas"]:
            lines.append(
                f"{row['area']}: S/ {row['cost_pen']:,.2f} del recibo según su energía medida"
                + (f" y S/ {row['monthly_savings_pen']:,.2f} al mes evitables." if row["monthly_savings_pen"] > 0 else ".")
            )
            for anom in row.get("anomalias_30_pct") or []:
                lines.append(
                    f"  • Alerta +30 % en {anom['circuito']} ({anom['codigo']}): +{anom['variacion_pct']}% "
                    f"({anom['consumo_actual']} vs. {anom['promedio_mes_anterior']} {anom['unit']} mes previo)."
                )
            for nc in row.get("consumo_alto_madrugada_23_07") or []:
                lines.append(
                    f"  • Consumo alto de madrugada (23:00–07:00) en {nc['circuito']}: {nc['night_avg_kw']} kW prom. "
                    f"(S/ {nc['costo_pen']:,.2f} / US$ {nc['costo_usd']:,.2f})."
                )
        return "\n".join(lines)

    if name == "simulate_executive_savings":
        return (
            f"Para {result['locales_proyectados']} sede(s), el ahorro anual proyectado es "
            f"S/ {result['proyeccion_anual_pen']:,.2f}. La medida se debe validar con lecturas propias."
        )

    if name in {"compare_periods", "explain_period_variation"}:
        if result.get("data_available") is False or result.get("data_origin") == "insufficient_data":
            return str(result.get("missing_data_notice") or result.get("primary_cause") or "Faltan datos reales suficientes.")
        lines = [
            f"Comparativa {result['base_label']} vs {result['target_label']}: "
            f"variación de factura S/ {result['delta_bill_pen']:+,.2f} ({result['delta_bill_pct']:+.1f}%) y "
            f"consumo {result['delta_kwh']:+,.0f} kWh ({result['delta_kwh_pct']:+.1f}%).",
            result.get("primary_cause", ""),
        ]
        pending = result.get("pending_confirmation") or []
        if pending:
            lines.append("Por confirmar: " + " ".join(pending[:2]))
        return "\n".join(line for line in lines if line)

    if name == "forecast_month":
        if result.get("data_available") is False or result.get("data_origin") == "insufficient_data":
            return str(result.get("missing_data_notice") or "Faltan datos reales suficientes para proyectar ese período.")
        text = (
            f"Proyección para {result['target_label']} (corte {result['cutoff_label']}): "
            f"{result['projected_kwh']:,.0f} kWh y S/ {result['projected_bill_pen']:,.2f}."
        )
        contrast = result.get("observed_contrast") or {}
        if contrast.get("explanation"):
            text += f" {contrast['explanation']}"
        return text

    if name == "get_peak_and_night_incidents":
        sections: list[str] = []
        anom30 = result.get("anomalias_30_pct") or []
        if anom30:
            top30 = "; ".join(
                f"{a['circuito']} ({a['codigo']}): +{a['variacion_pct']}% ({a['consumo_actual']} vs. {a['promedio_mes_anterior']} {a['unit']})"
                for a in anom30[:4]
            )
            sections.append(f"Alertas +30 % sobre el mes anterior: {top30}.")
        else:
            sections.append("Alertas +30 %: ningún circuito superó el umbral de +30 % frente al mes anterior disponible.")

        night = result.get("consumo_nocturno_23_07") or {}
        flags = []
        if night.get("iluminacion_consumo_alto"):
            flags.append("Iluminación")
        if night.get("aire_acondicionado_consumo_alto"):
            flags.append("Aire Acondicionado")
        night_detail = (
            f"Con puertas cerradas (23:00 a 07:00) se consumieron {night.get('night_kwh', 0):,.0f} kWh; "
            f"S/ {night.get('costo_pen', 0):,.2f} (US$ {night.get('costo_usd', 0):,.2f}) superan las noches más "
            f"eficientes de cada circuito"
        )
        if flags:
            circs = ", ".join(
                f"{c['circuito']} ({c['night_avg_kw']} kW)" for c in (night.get("circuitos_altos") or [])[:4]
            )
            night_detail += f", con consumo alto en {' y '.join(flags)}" + (f" ({circs})" if circs else "")
        sections.append(night_detail + ".")

        peak = result.get("pico_hora_punta_18_23") or {}
        if peak.get("peak_kw", 0) > 0:
            devs = peak.get("dispositivos_responsables") or []
            dev_text = (
                ", ".join(f"{d['nombre']} ({d['kw']} kW, {d['share_pct']}%)" for d in devs[:4])
                if devs
                else "pendiente de desagregación por dispositivo (requiere histórico 15-min)"
            )
            when = f" el {peak['peak_timestamp']}" if peak.get("peak_timestamp") else ""
            sections.append(
                f"Pico en Hora Punta (18:00 a 23:00): {peak['peak_kw']:,.1f} kW{when}. "
                f"Dispositivos responsables: {dev_text}. "
                f"{peak.get('evidencia_demanda_coincidente', '')} "
                f"(evitable en potencia: S/ {peak.get('recoverable_peak_pen', 0):,.2f} / US$ {peak.get('recoverable_peak_usd', 0):,.2f} al mes)."
            )

        opps = result.get("oportunidades") or []
        if opps:
            sections.append(
                "Oportunidades mensuales: "
                + "; ".join(f"{row['area']}: S/ {row['ahorro_mensual_pen']:,.2f}" for row in opps)
                + "."
            )
        med_warnings = result.get("advertencias_medicion") or []
        if med_warnings:
            sections.append("Advertencia de medición: " + " ".join(str(w) for w in med_warnings[:2]))
        return "\n".join(sections)

    night = result.get("consumo_nocturno_23_07") or {}
    peak = result.get("pico_hora_punta_18_23") or {}
    text = (
        f"El total del período es S/ {result['total_bill_pen']:,.2f}. "
        f"Las oportunidades estimadas suman S/ {result['desperdicio_total_pen']:,.2f} al mes "
        f"(nocturno 23:00–07:00: S/ {night.get('costo_pen', result.get('desperdicio_nocturno_pen', 0)):,.2f} / "
        f"US$ {night.get('costo_usd', result.get('desperdicio_nocturno_usd', 0)):,.2f}; "
        f"pico Hora Punta 18:00–23:00: {peak.get('peak_kw', 0):,.1f} kW; "
        f"alertas +30 %: {result.get('anomalias_30_pct_count', 0)})."
    )
    med_warnings = result.get("advertencias_medicion") or []
    if med_warnings:
        text += "\nAdvertencia de medición: " + " ".join(str(w) for w in med_warnings[:2])
    return text


def _gemini(
    dashboard: dict,
    tool: str,
    args: dict,
    aggregate: dict,
    stream: bool,
    *,
    memory_context: dict[str, Any] | None = None,
    load_month=None,
    owner_id: str | None = None,
    api_key: str | None = None,
):
    effective_key = (api_key or settings.GEMINI_API_KEY or "").strip()
    client = _genai_client(effective_key)
    common = {
        "model": settings.GEMINI_MODEL,
        "system_instruction": SYSTEM_PROMPT,
        "tools": TOOL_DECLARATIONS,
        "generation_config": {"max_output_tokens": 450},
    }
    # La entrada libre se clasifica localmente. Solo salen categorías, memoria resumida y datos agregados sin IDs internos.
    prompt = json.dumps(
        {
            "consulta": tool,
            "parametros": args,
            "sede": "Sede activa",
            "memoria": _sanitize_for_gemini(memory_context or {}, dashboard),
            "resumen": _sanitize_for_gemini(aggregate, dashboard),
        },
        ensure_ascii=False,
    )
    interaction = client.interactions.create(**common, input=prompt)
    traces = []
    for round_num in range(2):
        calls = [step for step in (interaction.steps or []) if step.type == "function_call"][:4]
        if not calls:
            return interaction.output_text or "", None, traces
        tool_results = []
        for call in calls:
            result, trace = execute_tool(
                call.name,
                dict(call.arguments or {}),
                dashboard,
                load_month=load_month,
                owner_id=owner_id,
            )
            traces.append(trace)
            tool_results.append(
                {
                    "type": "function_result",
                    "call_id": call.id,
                    "name": call.name,
                    "result": json.dumps(_sanitize_for_gemini(result, dashboard), ensure_ascii=False),
                }
            )
        if stream and round_num == 1:
            events = client.interactions.create(
                **common, input=tool_results, previous_interaction_id=interaction.id, stream=True
            )
            return "", events, traces
        interaction = client.interactions.create(
            **common, input=tool_results, previous_interaction_id=interaction.id
        )
    return interaction.output_text or "", None, traces


def _extract_targets(reply: dict[str, Any]) -> list[str] | None:
    guide = reply.get("guide")
    if not isinstance(guide, dict):
        return None
    if isinstance(guide.get("targets"), list) and guide["targets"]:
        return [str(t) for t in guide["targets"]]
    if guide.get("kind"):
        return [str(guide["kind"])]
    return None


def _persist_turn(
    state: ConversationState,
    *,
    question: str,
    dashboard: dict[str, Any],
    reply: dict[str, Any] | None,
    fallback_topic: str | None = None,
    fallback_text: str = "",
    user_id: str | None = None,
    owner_id: str | None = None,
    last_tool_payload: dict[str, Any] | None = None,
) -> ConversationState:
    eff_user = normalize_user_id(user_id or state.user_id, owner_id)
    site_id = str(dashboard.get("site_id") or state.site_id or "salaverry")
    site_name = str((dashboard.get("site") or {}).get("branch") or state.site_name or site_id)
    matched_nodes = resolve_topology_entities(question, dashboard=dashboard)

    if reply is not None:
        clarification = reply.get("clarification")
        pending = clarification if isinstance(clarification, PendingClarification) else None
        resolved_topic = reply.get("topic") or fallback_topic
        resolved_domain = reply.get("domain") or infer_domain_from_topic(resolved_topic)
        periods = list(reply.get("periods") or ([reply["period"]] if reply.get("period") else []))
        equipment = list(reply.get("equipment") or [n.id for n in matched_nodes])
        boards = list(reply.get("boards") or [n.tablero for n in matched_nodes if n.tablero])
        payload_to_save = (
            last_tool_payload
            if last_tool_payload is not None
            else reply.get("tool_payload")
            or ({"peak_demand": reply["peak_demand"]} if reply.get("peak_demand") is not None else None)
        )
        return duckdb_memory_store.record_turn(
            state.session_id,
            site_id=site_id,
            site_name=site_name,
            question=question,
            topic=resolved_topic,
            domain=resolved_domain,
            metric=reply.get("metric"),
            periods=periods or None,
            equipment=equipment or None,
            boards=boards or None,
            area=reply.get("area"),
            targets=_extract_targets(reply),
            summary=str(reply.get("text") or fallback_text)[:280],
            pending_clarification=pending,
            clear_clarification=(pending is None),
            user_id=eff_user,
            last_tool_payload=payload_to_save,
        )

    explicit_months = extract_explicit_months(
        question, str(dashboard.get("selected_month") or "2026")[:4]
    )
    resolved_domain = infer_domain_from_topic(fallback_topic)
    return duckdb_memory_store.record_turn(
        state.session_id,
        site_id=site_id,
        site_name=site_name,
        question=question,
        topic=fallback_topic,
        domain=resolved_domain,
        periods=explicit_months or None,
        equipment=[n.id for n in matched_nodes] or None,
        boards=[n.tablero for n in matched_nodes if n.tablero] or None,
        summary=fallback_text[:280],
        clear_clarification=True,
        user_id=eff_user,
        last_tool_payload=last_tool_payload,
    )


def _responses(
    question: str,
    dashboard: dict,
    stream: bool,
    scope: str = "month",
    previous_topic: str | None = None,
    previous_month: str | None = None,
    previous_targets: list[str] | None = None,
    load_month=None,
    session_id: str | None = None,
    owner_id: str | None = None,
    user_id: str | None = None,
    api_key: str | None = None,
) -> Iterator[dict]:
    start = time.perf_counter()
    model = "zeia-verified-engine"
    mode = "deterministic_gold"
    traces: list[dict] = []
    metadata: dict[str, Any] = {}

    eff_user_id = normalize_user_id(user_id, owner_id)
    site_id = str(dashboard.get("site_id") or "salaverry")
    site_name = str((dashboard.get("site") or {}).get("branch") or site_id)
    resolved_sid = resolve_session_id(session_id, site_id=site_id, user_id=eff_user_id)
    state = duckdb_memory_store.get_or_create(
        resolved_sid,
        site_id=site_id,
        site_name=site_name,
        selected_month=dashboard.get("selected_month"),
        previous_topic=previous_topic,
        previous_month=previous_month,
        previous_targets=previous_targets,
        user_id=eff_user_id,
    )

    eff_prev_topic = state.last_topic or previous_topic
    eff_prev_month = state.active_month or previous_month
    eff_prev_targets = state.last_targets or previous_targets

    # Respetar separación de dominios de main: no arrastrar `network` a preguntas de datos
    if (
        eff_prev_topic == "network"
        and network_answers.is_data_question(question)
        and not network_answers.asks_network(question)
    ):
        eff_prev_topic = None

    guarded = bool(_GUARD.search(question))
    has_network = bool((dashboard.get("agent_data") or {}).get("red_electrica"))
    is_network_followup = (
        has_network
        and state.last_domain == "network"
        and not network_answers.is_data_question(question)
        and infer_question_domain(question, previous_domain=state.last_domain) == "network"
    )
    # Las preguntas del unifilar / secciones indexadas / Excel pegados van directo a hechos del plano.
    network_first = not guarded and has_network and (
        network_answers.asks_network(question) or is_network_followup
    )

    # Consultas de la cadena del jurado, seguimiento con memoria, contratos P1/P2 y aclaraciones
    contextual_reply = (
        None
        if guarded or network_first
        else query_contextual(
            question,
            dashboard,
            state=state,
            load_month=load_month,
            owner_id=owner_id,
        )
    )
    if guarded or network_first or contextual_reply is not None:
        plan = None
    elif api_key:
        plan = model_agent.decide(
            question, dashboard, eff_prev_topic, eff_prev_month, eff_prev_targets, api_key=api_key
        )
    else:
        plan = model_agent.decide(question, dashboard, eff_prev_topic, eff_prev_month, eff_prev_targets)

    updated_state = state

    if guarded:
        mode, model = "security_guardrail", "zeia-policy-guard"
        yield {
            "type": "delta",
            "text": "Puedo ayudarte con el consumo y las oportunidades de ahorro de la sede activa.",
        }
    elif (
        reply := (
            contextual_reply
            if contextual_reply is not None
            else (
                apply_decision(plan[0], dashboard, load_month, question, state=state, owner_id=owner_id)
                if plan
                else query(
                    question,
                    dashboard,
                    scope,
                    eff_prev_topic,
                    eff_prev_month,
                    state=state,
                    load_month=load_month,
                    owner_id=owner_id,
                )
            )
        )
    ) is not None:
        if plan and contextual_reply is None:
            mode, model = "gemini_dynamic", plan[1]
        elif reply.get("data_origin") == "mock_contract":
            mode, model = "contract_mock", "zeia-contract-engine"

        if reply.get("topic") == "network":
            data = dashboard.get("agent_data", {})
            if data.get("red_electrica"):
                facts = network_answers.facts(
                    data, [reply["period"]] if reply.get("period") else [], dashboard["selected_month"]
                )
                if facts:
                    written = (
                        model_agent.narrate_network(question, facts, reply["text"], api_key=api_key)
                        if api_key
                        else model_agent.narrate_network(question, facts, reply["text"])
                    )
                else:
                    written = None
                if written:
                    reply = {**reply, "text": written[0]}
                    mode, model = "gemini_grounded", written[1]

        metadata = {key: reply.get(key) for key in ("topic", "period", "guide", "options")}
        if reply.get("peak_demand") is not None:
            metadata["peak_demand"] = reply["peak_demand"]
        if reply.get("data_origin"):
            metadata["data_origin"] = reply["data_origin"]
        if reply.get("source"):
            trace = {
                "agent": "Analista de energía",
                "tool": reply.get("topic") or "conversation",
                "args": {
                    k: v
                    for k, v in (
                        ("periods", reply.get("periods")),
                        ("equipment", reply.get("equipment")),
                    )
                    if v
                },
                "source": reply["source"],
                "duration_ms": round((time.perf_counter() - start) * 1000, 1),
            }
            traces.append(trace)
            yield {"type": "trace", "step": trace}
        yield {"type": "delta", "text": reply["text"]}
        updated_state = _persist_turn(
            state,
            question=question,
            dashboard=dashboard,
            reply=reply,
            user_id=eff_user_id,
        )

    elif scope == "all_invoices":
        msg = "Para todos los recibos puedo comparar el total facturado, el cargo por reactiva o el consumo medido por equipo."
        yield {"type": "delta", "text": msg}
        updated_state = _persist_turn(
            state,
            question=question,
            dashboard=dashboard,
            reply=None,
            fallback_topic="help",
            fallback_text=msg,
            user_id=eff_user_id,
        )

    elif not re.search(
        r"factur|precio|soles|gasto|consumo|mes|luz|energia|recibo|cost|ahorro|reactiv|pico|demanda|aire|climat|chiller|ventil|ilumin|simul|proyect|locales|noche|tablero|equipo|circuito|anomal|excel|plano",
        question,
        re.IGNORECASE,
    ):
        msg = "Puedo ayudarte a comparar meses, explicar por qué varió el recibo, ubicar qué equipo lo causa, revisar el plano unifilar o proyectar el próximo mes."
        yield {"type": "delta", "text": msg}
        updated_state = _persist_turn(
            state,
            question=question,
            dashboard=dashboard,
            reply=None,
            fallback_topic="help",
            fallback_text=msg,
            user_id=eff_user_id,
        )

    else:
        tool, args = _intent(question, state)
        result, local_trace = execute_tool(
            tool, args, dashboard, load_month=load_month, owner_id=owner_id
        )
        if result.get("pico_hora_punta_18_23") is not None:
            metadata["peak_demand"] = result["pico_hora_punta_18_23"]
        elif result.get("peak_demand_hp") is not None:
            metadata["peak_demand"] = result["peak_demand_hp"]
        elif isinstance(result.get("target"), dict) and result["target"].get("demanda_max_hp_kw"):
            metadata["peak_demand"] = {
                "window": "18:00 a 23:00",
                "peak_kw": result["target"]["demanda_max_hp_kw"],
                "demanda_coincidente_kw": result["target"].get("demanda_coincidente_kw", 0),
            }
        effective_api_key = (api_key or settings.GEMINI_API_KEY or "").strip()
        emitted = False
        collected_chunks: list[str] = []
        if effective_api_key and not settings.GEMINI_DYNAMIC_AGENT:
            try:
                answer, events, model_traces = _gemini(
                    dashboard,
                    tool,
                    args,
                    result,
                    stream,
                    memory_context=state.to_llm_context(),
                    load_month=load_month,
                    owner_id=owner_id,
                    api_key=effective_api_key,
                )
                if answer.strip() or events is not None:
                    traces = model_traces or [local_trace]
                    for trace in traces:
                        yield {"type": "trace", "step": trace}
                    if events is not None:
                        for event in events:
                            if event.event_type == "step.delta" and getattr(event.delta, "type", None) == "text":
                                if event.delta.text:
                                    emitted = True
                                    collected_chunks.append(event.delta.text)
                                    yield {"type": "delta", "text": event.delta.text}
                    else:
                        emitted = True
                        collected_chunks.append(answer)
                        yield {"type": "delta", "text": answer}
            except Exception:
                logger.warning("El proveedor del copiloto no completó la respuesta.")
        if emitted:
            mode, model = "gemini", settings.GEMINI_MODEL
        else:
            if not traces:
                traces = [local_trace]
                yield {"type": "trace", "step": local_trace}
            det_text = _deterministic(tool, result)
            collected_chunks.append(det_text)
            yield {"type": "delta", "text": det_text}
        updated_state = _persist_turn(
            state,
            question=question,
            dashboard=dashboard,
            reply=None,
            fallback_topic=tool,
            fallback_text="".join(collected_chunks),
            user_id=eff_user_id,
            last_tool_payload=result,
        )

    yield {
        "type": "done",
        "mode": mode,
        "model": model,
        "month": dashboard["selected_month"],
        "site_id": site_id,
        "user_id": updated_state.user_id,
        "session_id": updated_state.session_id,
        "memory": updated_state.to_prompt_context(),
        "tool_trace": traces,
        "latency_ms": round((time.perf_counter() - start) * 1000, 1),
        **metadata,
    }


def chat_executive(
    question: str,
    dashboard: dict,
    scope: str = "month",
    previous_topic: str | None = None,
    previous_month: str | None = None,
    previous_targets: list[str] | None = None,
    load_month=None,
    *,
    session_id: str | None = None,
    owner_id: str | None = None,
    user_id: str | None = None,
    api_key: str | None = None,
) -> dict:
    answer: list[str] = []
    last_event: dict[str, Any] = {}
    for event in _responses(
        question,
        dashboard,
        False,
        scope,
        previous_topic,
        previous_month,
        previous_targets,
        load_month,
        session_id=session_id,
        owner_id=owner_id,
        user_id=user_id,
        api_key=api_key,
    ):
        last_event = event
        if event["type"] == "delta":
            answer.append(event["text"])
    return {key: value for key, value in last_event.items() if key != "type"} | {"answer": "".join(answer)}


def stream_chat_executive(
    question: str,
    dashboard: dict,
    scope: str = "month",
    previous_topic: str | None = None,
    previous_month: str | None = None,
    previous_targets: list[str] | None = None,
    load_month=None,
    *,
    session_id: str | None = None,
    owner_id: str | None = None,
    user_id: str | None = None,
    api_key: str | None = None,
) -> Iterator[str]:
    for event in _responses(
        question,
        dashboard,
        True,
        scope,
        previous_topic,
        previous_month,
        previous_targets,
        load_month,
        session_id=session_id,
        owner_id=owner_id,
        user_id=user_id,
        api_key=api_key,
    ):
        yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"