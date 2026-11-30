"""Resumen ejecutivo y audio privado por propietario y sede."""

from __future__ import annotations

import hashlib
import logging
from typing import AsyncIterator

from starlette.concurrency import run_in_threadpool

from app.core.config import settings
from app.services.storage import SiteNotFound, storage

logger = logging.getLogger(__name__)


def _script(dashboard: dict) -> str:
    data = dashboard["current_kpis"]
    bill = f"{data['total_bill_pen']:,.0f}".replace(",", " ")
    waste = f"{data['desperdicio_total_pen']:,.0f}".replace(",", " ")
    top = dashboard.get("proactive_decision")
    focus = f" Revisa primero {top['area_name'].lower()}." if top else ""
    return (
        f"Zeia Copilot. La factura de la sede activa en {data['label']} fue de {bill} soles. "
        f"Las oportunidades de ahorro se estiman en {waste} soles al mes y requieren validación.{focus}"
    )


def _key(owner: str, site_id: str, script: str) -> str:
    digest = hashlib.sha256(f"{settings.SOL_AI_VOICE_ID}\0{script}".encode()).hexdigest()
    return f"{owner}/{site_id}/voice-{digest}.mp3"


def generate_executive_briefing(owner: str, dashboard: dict) -> dict:
    script = _script(dashboard)
    site_id = dashboard["site_id"]
    cached = bool(storage.get_asset(_key(owner, site_id, script)))
    audio_url = None
    if cached or settings.effective_sol_api_key:
        audio_url = (f"/api/voice/briefing/stream?site_id={site_id}&month={dashboard['selected_month']}"
                     f"&tc={dashboard['exchange_rate']}")
    return {
        "provider": "sol_ai" if audio_url else "web_speech_fallback",
        "lang": "es-PE", "estimated_seconds": 18, "cached": cached, "script": script,
        "audio_url": audio_url, "audio_base64": None, "mime_type": "audio/mpeg" if audio_url else None,
    }


async def stream_briefing_audio(owner: str, dashboard: dict) -> AsyncIterator[bytes]:
    script = _script(dashboard)
    site_id = dashboard["site_id"]
    key = _key(owner, site_id, script)
    cached = await run_in_threadpool(storage.get_asset, key)
    if cached:
        for offset in range(0, len(cached), 32768):
            yield cached[offset:offset + 32768]
        return

    if not settings.effective_sol_api_key:
        return

    from buildsol import AsyncSol

    options = {
        "text": script, "speed": 1.05, "output_format": "mp3",
        "instruction": "Habla con tono ejecutivo, claro y en español latinoamericano.",
    }
    if settings.SOL_AI_VOICE_ID:
        options["voice_id"] = settings.SOL_AI_VOICE_ID
    chunks = bytearray()
    async with AsyncSol(api_key=settings.effective_sol_api_key, timeout=30.0) as sol:
        async with sol.speech.stream(**options) as audio:
            async for chunk in audio:
                chunks.extend(chunk)
                yield chunk
    if chunks:
        try:
            await run_in_threadpool(storage.get_site, owner, site_id)
            await run_in_threadpool(storage.put_asset, key, bytes(chunks), "audio/mpeg")
            try:
                await run_in_threadpool(storage.get_site, owner, site_id)
            except SiteNotFound:
                await run_in_threadpool(storage.discard_replaced_asset, key)
        except SiteNotFound:
            return
        except Exception:
            logger.warning("No se pudo guardar el resumen de voz en caché.")
