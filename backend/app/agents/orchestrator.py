"""Copiloto de energía con herramientas acotadas a la sede activa."""

from __future__ import annotations

import json
import logging
import re
import time
import unicodedata
from functools import lru_cache
from typing import Iterator

from app.agents.tools import TOOL_DECLARATIONS, execute_tool
from app.agents import model_agent, network_answers
from app.agents.conversation import apply_decision, query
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
    "Distingue los importes del recibo de las estimaciones por validar. Limítate a la sede activa "
    "y a las áreas operativas."
)
_AREAS = (
    ("climatizacion", r"aire|climatiz|enfriador|chiller"),
    ("iluminacion", r"ilumin|luces|alumbrado"),
    ("ventilacion", r"ventil|extractor|reactiva"),
    ("servicios", r"servicios|equipos auxiliares"),
)


@lru_cache(maxsize=1)
def _genai_client(api_key: str):
    from google import genai

    return genai.Client(api_key=api_key)


def _intent(question: str) -> tuple[str, dict]:
    text = "".join(ch for ch in unicodedata.normalize("NFD", question.lower()) if not unicodedata.combining(ch))
    if re.search(r"simul|proyect|escala|locales|que pasaria", text):
        count = re.search(r"\b([1-9][0-9]{0,2})\s+(?:locales|sedes|tiendas)\b", text)
        return "simulate_executive_savings", {"num_sites": min(int(count[1]), 300)} if count else {}
    if re.search(
        r"anomalia|30\s*%|sobreconsumo|mes anterior|fantasma|madrugada|puertas cerradas|23:00|11\s*p\.?m|"
        r"hora punta|18:00|6\s*p\.?m|pico.*simult|simult.*pico|dispositivos.*pico|causan.*pico|"
        r"desperdicio|noche|nocturn|picos|oportunidad|medidas",
        text,
    ):
        return "get_peak_and_night_incidents", {}
    for area, pattern in _AREAS:
        if re.search(pattern, text):
            return "query_circuit_metrics", {"area": area}
    return "get_monthly_forensic", {}


def _deterministic(name: str, result: dict) -> str:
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
        return (f"Para {result['locales_proyectados']} sede(s), el ahorro anual proyectado es "
                f"S/ {result['proyeccion_anual_pen']:,.2f}. La medida se debe validar con lecturas propias.")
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
        return "\n".join(sections)
    night = result.get("consumo_nocturno_23_07") or {}
    peak = result.get("pico_hora_punta_18_23") or {}
    return (
        f"El total del período es S/ {result['total_bill_pen']:,.2f}. "
        f"Las oportunidades estimadas suman S/ {result['desperdicio_total_pen']:,.2f} al mes "
        f"(nocturno 23:00–07:00: S/ {night.get('costo_pen', result.get('desperdicio_nocturno_pen', 0)):,.2f} / "
        f"US$ {night.get('costo_usd', result.get('desperdicio_nocturno_usd', 0)):,.2f}; "
        f"pico Hora Punta 18:00–23:00: {peak.get('peak_kw', 0):,.1f} kW; "
        f"alertas +30 %: {result.get('anomalias_30_pct_count', 0)})."
    )


def _gemini(dashboard: dict, tool: str, args: dict, aggregate: dict, stream: bool):
    client = _genai_client(settings.GEMINI_API_KEY)
    common = {"model": settings.GEMINI_MODEL, "system_instruction": SYSTEM_PROMPT,
              "tools": TOOL_DECLARATIONS, "generation_config": {"max_output_tokens": 400}}
    # La entrada libre se clasifica localmente. Solo salen categorías y datos agregados.
    prompt = json.dumps({"consulta": tool, "parametros": args, "sede": "Sede activa", "resumen": aggregate}, ensure_ascii=False)
    interaction = client.interactions.create(**common, input=prompt)
    traces = []
    for round_num in range(2):
        calls = [step for step in (interaction.steps or []) if step.type == "function_call"][:4]
        if not calls:
            return interaction.output_text or "", None, traces
        tool_results = []
        for call in calls:
            result, trace = execute_tool(call.name, dict(call.arguments or {}), dashboard)
            traces.append(trace)
            tool_results.append({"type": "function_result", "call_id": call.id, "name": call.name,
                                 "result": json.dumps(result, ensure_ascii=False)})
        if stream and round_num == 1:
            events = client.interactions.create(**common, input=tool_results, previous_interaction_id=interaction.id, stream=True)
            return "", events, traces
        interaction = client.interactions.create(**common, input=tool_results, previous_interaction_id=interaction.id)
    return interaction.output_text or "", None, traces


def _responses(question: str, dashboard: dict, stream: bool, scope: str = "month",
               previous_topic: str | None = None, previous_month: str | None = None,
               previous_targets: list[str] | None = None, load_month=None) -> Iterator[dict]:
    start = time.perf_counter()
    model = "zeia-verified-engine"
    mode = "deterministic_gold"
    traces: list[dict] = []
    metadata = {}
    guarded = bool(_GUARD.search(question))
    # Las preguntas del unifilar van directo a una sola llamada que redacta sobre hechos del plano.
    network_first = not guarded and bool(dashboard.get("agent_data", {}).get("red_electrica"))         and network_answers.asks_network(question)
    plan = None if guarded or network_first else         model_agent.decide(question, dashboard, previous_topic, previous_month, previous_targets)
    if guarded:
        mode, model = "security_guardrail", "zeia-policy-guard"
        yield {"type": "delta", "text": "Puedo ayudarte con el consumo y las oportunidades de ahorro de la sede activa."}
    elif (reply := (apply_decision(plan[0], dashboard, load_month, question) if plan else
                    query(question, dashboard, scope, previous_topic, previous_month))) is not None:
        if plan:
            mode, model = "gemini_dynamic", plan[1]
        if reply["topic"] == "network":
            data = dashboard.get("agent_data", {})
            facts = network_answers.facts(data, [reply["period"]] if reply["period"] else [], dashboard["selected_month"])
            written = model_agent.narrate_network(question, facts, reply["text"]) if facts else None
            if written:
                reply = {**reply, "text": written[0]}
                mode, model = "gemini_grounded", written[1]
        metadata = {key: reply[key] for key in ("topic", "period", "guide", "options")}
        if reply["source"]:
            trace = {"agent": "Analista de energía", "tool": reply["topic"], "args": {},
                     "source": reply["source"], "duration_ms": 0}
            traces.append(trace)
            yield {"type": "trace", "step": trace}
        yield {"type": "delta", "text": reply["text"]}
    elif scope == "all_invoices":
        yield {"type": "delta", "text": "Para todos los recibos puedo comparar el total facturado, el cargo por reactiva o el consumo medido por equipo."}
    elif not re.search(r"factur|precio|soles|gasto|consumo|mes|luz|energia|recibo|cost|ahorro|reactiv|pico|demanda|aire|climat|chiller|ventil|ilumin|simul|proyect|locales|noche", question, re.IGNORECASE):
        yield {"type": "delta", "text": "Puedo ayudarte a revisar los costos, el consumo o los picos de demanda de la sede activa."}
    else:
        tool, args = _intent(question)
        result, local_trace = execute_tool(tool, args, dashboard)
        emitted = False
        if settings.GEMINI_API_KEY and not settings.GEMINI_DYNAMIC_AGENT:
            try:
                answer, events, model_traces = _gemini(dashboard, tool, args, result, stream)
                if answer.strip() or events is not None:
                    traces = model_traces or [local_trace]
                    for trace in traces:
                        yield {"type": "trace", "step": trace}
                    if events is not None:
                        for event in events:
                            if event.event_type == "step.delta" and getattr(event.delta, "type", None) == "text":
                                if event.delta.text:
                                    emitted = True
                                    yield {"type": "delta", "text": event.delta.text}
                    else:
                        emitted = True
                        yield {"type": "delta", "text": answer}
            except Exception:
                logger.warning("El proveedor del copiloto no completó la respuesta.")
        if emitted:
            mode, model = "gemini", settings.GEMINI_MODEL
        else:
            if not traces:
                traces = [local_trace]
                yield {"type": "trace", "step": local_trace}
            yield {"type": "delta", "text": _deterministic(tool, result)}
    yield {"type": "done", "mode": mode, "model": model, "month": dashboard["selected_month"],
           "site_id": dashboard["site_id"], "tool_trace": traces, "latency_ms": round((time.perf_counter() - start) * 1000, 1),
           **metadata}


def chat_executive(question: str, dashboard: dict, scope: str = "month", previous_topic: str | None = None,
                   previous_month: str | None = None, previous_targets: list[str] | None = None, load_month=None) -> dict:
    answer = []
    for event in _responses(question, dashboard, False, scope, previous_topic, previous_month, previous_targets, load_month):
        if event["type"] == "delta":
            answer.append(event["text"])
    return {key: value for key, value in event.items() if key != "type"} | {"answer": "".join(answer)}


def stream_chat_executive(question: str, dashboard: dict, scope: str = "month", previous_topic: str | None = None,
                          previous_month: str | None = None, previous_targets: list[str] | None = None, load_month=None) -> Iterator[str]:
    for event in _responses(question, dashboard, True, scope, previous_topic, previous_month, previous_targets, load_month):
        yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
