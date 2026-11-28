"""Agente de Campo: traduce alertas ejecutivas en Órdenes Técnicas listas para WhatsApp."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

from app.services.analytics import get_dashboard_payload


def generate_work_order(
    target_id: str | None = None,
    tc: float | None = None,
    month: str | None = None,
) -> dict[str, Any]:
    """Genera una Orden Técnica accionable desde una anomalía o circuito de Gold."""
    data = get_dashboard_payload(tc=tc, month=month)
    anomalies = data["anomalies"]
    circuits = data["pareto_circuits"]

    selected_anom = None
    if target_id:
        selected_anom = next((a for a in anomalies if a["anomaly_id"] == target_id), None)
        if not selected_anom:
            selected_anom = next((a for a in anomalies if a["circuit_id"] == target_id), None)

    if selected_anom:
        code = selected_anom["dwg_code"]
        tablero = selected_anom["tablero"]
        area = selected_anom["friendly_name"]
        window = selected_anom["time_window"]
        impact = selected_anom["est_impact_pen"]
        diagnosis = selected_anom["business_summary"]
        steps = selected_anom["action_steps"]
        category = selected_anom["category"]
        source_id = selected_anom["anomaly_id"]
    else:
        circ = next((c for c in circuits if c["circuit_id"] == target_id), circuits[0])
        code = circ["dwg_code"]
        tablero = circ["area_negocio"]
        area = circ["friendly_name"]
        window = "00:00 - 06:59 / 18:00 - 22:59"
        impact = circ["est_night_pen"] if circ["est_night_pen"] > 0 else round(circ["est_cost_pen"] * 0.15, 2)
        diagnosis = (
            f"Consumo promedio nocturno de {circ['night_avg_kw']} kW y pico en Hora Punta de {circ['peak_hp_kw']} kW "
            f"(Factor de potencia {circ['avg_pf']})."
        )
        steps = circ["electrician_check"]
        category = "CIRCUITO"
        source_id = circ["circuit_id"]

    whatsapp_text = (
        f"*ORDEN TÉCNICA ZEIA — Cliente de prueba S.A. SALAVERRY*\n"
        f"• *Prioridad:* {category}\n"
        f"• *Circuito / Plano Unifilar:* `{code}`\n"
        f"• *Tablero / Área:* {area} ({tablero})\n"
        f"• *Ventana Detectada:* {window}\n"
        f"• *Impacto Económico Estimado:* S/ {impact:,.2f}/mes\n"
        f"• *Diagnóstico:* {diagnosis}\n"
        f"• *Acción en Campo:* {steps}\n"
        f"_Generado por FisiOps · Zeia Copilot_"
    )

    return {
        "source_id": source_id,
        "dwg_code": code,
        "friendly_name": area,
        "tablero": tablero,
        "time_window": window,
        "category": category,
        "est_impact_pen": impact,
        "diagnosis": diagnosis,
        "action_steps": steps,
        "whatsapp_text": whatsapp_text,
        "whatsapp_url": f"https://wa.me/?text={quote(whatsapp_text)}",
    }
