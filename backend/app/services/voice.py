"""Adaptador de Briefing Ejecutivo por Voz (Sol AI + fallback Web Speech API)."""

from __future__ import annotations

from typing import Any

import httpx

from app.core.config import settings
from app.services.analytics import get_dashboard_payload


async def generate_executive_briefing(
    tc: float | None = None,
    month: str | None = None,
) -> dict[str, Any]:
    data = get_dashboard_payload(tc=tc, month=month)
    k = data["current_kpis"]
    top_anom = data["anomalies"][0] if data["anomalies"] else None

    bill_str = f"{k['total_bill_pen']:,.0f}".replace(",", " ")
    waste_str = f"{k['desperdicio_total_pen']:,.0f}".replace(",", " ")
    market_str = f"{abs(k['efecto_mercado_pen']):,.0f}".replace(",", " ")
    annual_str = f"{k['desperdicio_total_pen'] * 12:,.0f}".replace(",", " ")

    if k["efecto_mercado_pen"] > 5000:
        market_phrase = (
            f"La factura de {k['label']} cerró en {bill_str} soles. "
            f"De este incremento frente a abril, {market_str} soles provienen de la subida externa de tarifa en el mercado, "
            f"fuera de nuestro control."
        )
    else:
        market_phrase = (
            f"En {k['label']}, la factura total de Cliente de prueba S.A. Salaverry fue de {bill_str} soles."
        )

    anom_phrase = (
        f"El foco principal es {top_anom['friendly_name']} en el circuito {top_anom['dwg_code']}."
        if top_anom
        else "El foco principal está en alumbrado nocturno y picos de aire acondicionado."
    )

    script = (
        f"Resumen ejecutivo Zeia Copilot para Sede Salaverry. "
        f"{market_phrase} "
        f"Sin embargo, detectamos {waste_str} soles al mes en desperdicio cien por ciento recuperable: "
        f"luces encendidas a puertas cerradas, picos simultáneos de chillers en hora punta y multa por reactiva. "
        f"{anom_phrase} "
        f"Corregirlo ahorra {annual_str} soles al año en esta sola tienda."
    )

    # Si el usuario configura SOL_AI_API_URL y SOL_AI_API_KEY, llamamos al proveedor externo
    if settings.SOL_AI_API_URL and settings.SOL_AI_API_KEY:
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(
                    settings.SOL_AI_API_URL,
                    headers={
                        "Authorization": f"Bearer {settings.SOL_AI_API_KEY}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "text": script,
                        "voice_id": settings.SOL_AI_VOICE_ID or "default",
                        "language": "es-PE",
                    },
                )
                if resp.status_code == 200:
                    payload = resp.json()
                    return {
                        "provider": "sol_ai",
                        "lang": "es-PE",
                        "estimated_seconds": 30,
                        "script": script,
                        "audio_url": payload.get("audio_url"),
                        "audio_base64": payload.get("audio_base64"),
                        "mime_type": payload.get("mime_type", "audio/mpeg"),
                    }
        except Exception:
            pass

    return {
        "provider": "web_speech_fallback",
        "lang": "es-PE",
        "estimated_seconds": 28,
        "script": script,
        "audio_url": None,
        "audio_base64": None,
        "mime_type": None,
    }
