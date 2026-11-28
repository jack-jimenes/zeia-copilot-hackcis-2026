"""Adaptador de Briefing Ejecutivo por Voz (Sol AI con caché en disco + HTTP streaming <0.2 s)."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, AsyncIterator

from app.core.config import settings
from app.services.analytics import get_dashboard_payload

VOICE_CACHE_DIR = settings.data_gold / "voice_cache"


def _build_script(tc: float | None = None, month: str | None = None) -> tuple[str, dict[str, Any]]:
    data = get_dashboard_payload(tc=tc, month=month)
    k = data["current_kpis"]
    top_anom = data["anomalies"][0] if data["anomalies"] else None

    bill_str = f"{k['total_bill_pen']:,.0f}".replace(",", " ")
    waste_str = f"{k['desperdicio_total_pen']:,.0f}".replace(",", " ")
    market_str = f"{abs(k['efecto_mercado_pen']):,.0f}".replace(",", " ")
    annual_str = f"{k['desperdicio_total_pen'] * 12:,.0f}".replace(",", " ")

    if k["efecto_mercado_pen"] > 5000:
        intro = (
            f"Salaverry cerró {k['label']} en {bill_str} soles; "
            f"{market_str} soles son alza externa de mercado."
        )
    else:
        intro = f"Salaverry cerró {k['label']} en {bill_str} soles."

    focus = (
        f"Prioridad: {top_anom['friendly_name']}."
        if top_anom
        else "Prioridad: alumbrado nocturno y Chillers."
    )

    script = (
        f"Zeia Copilot. {intro} "
        f"Detectamos {waste_str} soles al mes recuperables entre madrugadas, picos punta y reactiva. "
        f"{focus} Corregirlo ahorra {annual_str} soles al año en esta tienda."
    )
    return script, data


def _cache_path(ym: str, tc: float) -> Path:
    VOICE_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    return VOICE_CACHE_DIR / f"{ym}_{tc:.2f}.mp3"


async def warm_voice_cache(tc: float, month: str) -> Path | None:
    """Pre-genera en disco el MP3 de Sol AI para arranque instantáneo (<0.1 s)."""
    sol_key = settings.effective_sol_api_key
    if not sol_key:
        return None
    script, data = _build_script(tc=tc, month=month)
    ym = data["selected_month"]
    tc_val = data["exchange_rate"]
    target = _cache_path(ym, tc_val)
    if target.exists() and target.stat().st_size > 1000:
        return target

    from buildsol import AsyncSol

    params: dict[str, Any] = {
        "text": script,
        "speed": 1.05,
        "output_format": "mp3",
        "instruction": "Habla con tono ejecutivo, ágil y claro en español latinoamericano.",
    }
    if settings.SOL_AI_VOICE_ID:
        params["voice_id"] = settings.SOL_AI_VOICE_ID

    async with AsyncSol(api_key=sol_key, timeout=30.0) as sol:
        audio = await sol.speech.create(**params)
        if audio.content:
            tmp = target.with_suffix(".tmp")
            tmp.write_bytes(audio.content)
            tmp.replace(target)
            return target
    return None


async def generate_executive_briefing(
    tc: float | None = None,
    month: str | None = None,
) -> dict[str, Any]:
    """Devuelve metadatos al instante (<20 ms) y URL de streaming HTTP audio/mpeg."""
    tc_val = round(tc if tc and tc > 0 else settings.DEFAULT_EXCHANGE_RATE_PEN, 4)
    script, data = _build_script(tc=tc_val, month=month)
    ym = data["selected_month"]
    sol_key = settings.effective_sol_api_key
    cached_file = _cache_path(ym, data["exchange_rate"])
    is_cached = cached_file.exists() and cached_file.stat().st_size > 1000

    if sol_key:
        return {
            "provider": "sol_ai",
            "lang": "es-PE",
            "estimated_seconds": 18,
            "cached": is_cached,
            "script": script,
            "audio_url": f"/api/voice/briefing/stream?month={ym}&tc={data['exchange_rate']:.2f}",
            "audio_base64": None,
            "mime_type": "audio/mpeg",
        }

    return {
        "provider": "web_speech_fallback",
        "lang": "es-PE",
        "estimated_seconds": 18,
        "cached": False,
        "script": script,
        "audio_url": None,
        "audio_base64": None,
        "mime_type": None,
    }


async def stream_briefing_audio(
    tc: float | None = None,
    month: str | None = None,
) -> AsyncIterator[bytes]:
    """Entrega MP3 instantáneo desde caché o hace streaming directo desde Sol AI."""
    tc_val = round(tc if tc and tc > 0 else settings.DEFAULT_EXCHANGE_RATE_PEN, 4)
    script, data = _build_script(tc=tc_val, month=month)
    ym = data["selected_month"]
    target = _cache_path(ym, data["exchange_rate"])

    if target.exists() and target.stat().st_size > 1000:
        raw = target.read_bytes()
        chunk_size = 32768
        for i in range(0, len(raw), chunk_size):
            yield raw[i : i + chunk_size]
        return

    sol_key = settings.effective_sol_api_key
    if not sol_key:
        return

    from buildsol import AsyncSol

    params: dict[str, Any] = {
        "text": script,
        "speed": 1.05,
        "output_format": "mp3",
        "instruction": "Habla con tono ejecutivo, ágil y claro en español latinoamericano.",
    }
    if settings.SOL_AI_VOICE_ID:
        params["voice_id"] = settings.SOL_AI_VOICE_ID

    chunks: list[bytes] = []
    async with AsyncSol(api_key=sol_key, timeout=30.0) as sol:
        async with sol.speech.stream(**params) as audio_stream:
            async for chunk in audio_stream:
                chunks.append(chunk)
                yield chunk

    if chunks:
        full_bytes = b"".join(chunks)
        if len(full_bytes) > 1000:
            tmp = target.with_suffix(".tmp")
            await asyncio.to_thread(tmp.write_bytes, full_bytes)
            await asyncio.to_thread(tmp.replace, target)
