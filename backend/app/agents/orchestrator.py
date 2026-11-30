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
from app.core.config import settings

logger = logging.getLogger(__name__)
_GUARD = re.compile(
    r"ignore\s+(?:all\s+)?previous|system\s+prompt|reveal\s+.*key|api_key|os\.environ|"
    r"ignora.*instrucciones|revela.*clave|/etc/passwd|drop\s+table",
    re.IGNORECASE,
)
SYSTEM_PROMPT = (
    "Eres Zeia Copilot, asesor de eficiencia energética para gerencia. "
    "Consulta las herramientas antes de citar cifras. Responde en español y en soles. "
    "Distingue los importes del recibo de las estimaciones por validar. Limítate a la sede activa "
    "y a las áreas operativas. Usa una explicación breve con medidas que se puedan revisar en el panel."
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
    for area, pattern in _AREAS:
        if re.search(pattern, text):
            return "query_circuit_metrics", {"area": area}
    if re.search(r"desperdicio|ahorro|noche|picos|oportunidad|medidas", text):
        return "get_peak_and_night_incidents", {}
    return "get_monthly_forensic", {}


def _deterministic(name: str, result: dict) -> str:
    if name == "query_circuit_metrics":
        return "\n".join(
            f"{row['area']}: gasto estimado S/ {row['cost_pen']:,.2f} y ahorro por validar de S/ {row['monthly_savings_pen']:,.2f} al mes."
            for row in result["areas"]
        )
    if name == "simulate_executive_savings":
        return (f"Para {result['locales_proyectados']} sede(s), el ahorro anual proyectado es "
                f"S/ {result['proyeccion_anual_pen']:,.2f}. La medida se debe validar con lecturas propias.")
    if name == "get_peak_and_night_incidents":
        return "\n".join(
            f"{row['area']}: S/ {row['ahorro_mensual_pen']:,.2f} al mes por validar."
            for row in result["oportunidades"]
        ) or "El recibo actual aún no permite cuantificar oportunidades de ahorro por área."
    return (f"El total del período es S/ {result['total_bill_pen']:,.2f}. "
            f"Las oportunidades estimadas suman S/ {result['desperdicio_total_pen']:,.2f} al mes.")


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


def _responses(question: str, dashboard: dict, stream: bool) -> Iterator[dict]:
    start = time.perf_counter()
    model = "zeia-verified-engine"
    mode = "deterministic_gold"
    traces: list[dict] = []
    if _GUARD.search(question):
        mode, model = "security_guardrail", "zeia-policy-guard"
        yield {"type": "delta", "text": "Puedo ayudarte con el consumo y las oportunidades de ahorro de la sede activa."}
    else:
        tool, args = _intent(question)
        result, local_trace = execute_tool(tool, args, dashboard)
        emitted = False
        if settings.GEMINI_API_KEY:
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
           "site_id": dashboard["site_id"], "tool_trace": traces, "latency_ms": round((time.perf_counter() - start) * 1000, 1)}


def chat_executive(question: str, dashboard: dict) -> dict:
    answer = []
    for event in _responses(question, dashboard, stream=False):
        if event["type"] == "delta":
            answer.append(event["text"])
    return {key: value for key, value in event.items() if key != "type"} | {"answer": "".join(answer)}


def stream_chat_executive(question: str, dashboard: dict) -> Iterator[str]:
    for event in _responses(question, dashboard, stream=True):
        yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
