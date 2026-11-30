"""API Principal FastAPI — FisiOps · Zeia Copilot (HACK[CIS] UNI 2026)."""

from __future__ import annotations

import logging
import secrets
from collections import deque
from time import monotonic

from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from app.agents.orchestrator import chat_executive, stream_chat_executive
from app.core.config import settings
from app.services.analytics import (
    get_dashboard_payload,
    get_peak_guard_replay,
    get_portfolio_summary,
)
from app.services.custom_sites import (
    get_custom_plan_path,
    onboard_new_site,
    toggle_approved_action,
)
from app.services.pdf_ingest import (
    ingest_invoice_pdf,
    load_september_sample,
    reset_demo_invoices,
)
from app.services.simulator import run_simulation
from app.services.voice import generate_executive_briefing, stream_briefing_audio

MAX_UPLOAD_BYTES = 4 * 1024 * 1024
logger = logging.getLogger(__name__)
production = settings.APP_ENV == "production"
if production and len(settings.BACKEND_API_TOKEN) < 32:
    raise RuntimeError("BACKEND_API_TOKEN debe tener al menos 32 caracteres en producción.")
metered_requests: deque[float] = deque()

app = FastAPI(
    title="FisiOps · Zeia Copilot API",
    version="2.0.0",
    description="Centro de Mando Ejecutivo de Energía",
    docs_url=None if production else "/docs",
    redoc_url=None if production else "/redoc",
    openapi_url=None if production else "/openapi.json",
)

origins = [o.strip() for o in settings.CORS_ORIGINS.split(",") if o.strip() and o.strip() != "*"]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins or ["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization"],
)


@app.middleware("http")
async def protect_api(request: Request, call_next):
    if request.url.path.startswith("/api/") and request.method != "OPTIONS":
        token = settings.BACKEND_API_TOKEN
        received = request.headers.get("authorization", "").encode()
        if token and not secrets.compare_digest(received, f"Bearer {token}".encode()):
            return JSONResponse({"detail": "Acceso no autorizado."}, status_code=401)
        if production and request.url.path.startswith(("/api/agent/", "/api/voice/", "/api/sites/onboard")):
            now = monotonic()
            while metered_requests and metered_requests[0] <= now - 60:
                metered_requests.popleft()
            if len(metered_requests) >= 20:
                return JSONResponse({"detail": "Límite temporal del servicio."}, 429, headers={"Retry-After": "60"})
            metered_requests.append(now)
    response = await call_next(request)
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
    return response


def require_demo_tools() -> None:
    if not settings.demo_tools_enabled:
        raise HTTPException(404, "Herramienta de demo deshabilitada.")


def internal_error(exc: Exception) -> HTTPException:
    logger.error("Error interno de API", exc_info=exc)
    return HTTPException(500, "No se pudo procesar la solicitud.")


class SimulateRequest(BaseModel):
    tc: float | None = Field(default=3.75, gt=0, le=15.0)
    month: str | None = None
    peak_shaving_kw: float = Field(default=45.0, ge=0, le=200)
    night_reduction_pct: float = Field(default=75.0, ge=0, le=100)
    reactive_fix_pct: float = Field(default=100.0, ge=0, le=100)
    num_sites: int = Field(default=1, ge=1, le=500)
    site_id: str = Field(default="salaverry")


class ChatRequest(BaseModel):
    question: str = Field(min_length=2, max_length=500)
    tc: float | None = Field(default=3.75, gt=0, le=15.0)
    month: str | None = None
    site_id: str = Field(default="salaverry")


class VoiceRequest(BaseModel):
    tc: float | None = Field(default=3.75, gt=0, le=15.0)
    month: str | None = None
    site_id: str = Field(default="salaverry")


class ActionToggleRequest(BaseModel):
    site_id: str = Field(default="salaverry")
    action_id: str = Field(min_length=2, max_length=80)
    approved: bool = True


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "zeia-copilot-backend"}


@app.get("/api/dashboard")
def api_dashboard(
    tc: float = Query(default=3.75, gt=0, le=15.0),
    month: str | None = Query(default=None),
    site_id: str = Query(default="salaverry"),
) -> dict:
    try:
        return get_dashboard_payload(tc=tc, month=month, site_id=site_id)
    except Exception as exc:
        raise internal_error(exc) from exc


@app.get("/api/portfolio")
def api_portfolio(
    tc: float = Query(default=3.75, gt=0, le=15.0),
    month: str | None = Query(default=None),
) -> dict:
    try:
        return get_portfolio_summary(tc=tc, month=month)
    except Exception as exc:
        raise internal_error(exc) from exc


@app.get("/api/peak-guard/replay")
def api_peak_guard_replay(
    episode: str = Query(default="2026-07-25"),
    tc: float = Query(default=3.75, gt=0, le=15.0),
    site_id: str = Query(default="salaverry"),
) -> dict:
    try:
        return get_peak_guard_replay(episode=episode, tc=tc, site_id=site_id)
    except Exception as exc:
        raise internal_error(exc) from exc


@app.post("/api/simulate")
def api_simulate(req: SimulateRequest) -> dict:
    try:
        return run_simulation(
            tc=req.tc,
            month=req.month,
            peak_shaving_kw=req.peak_shaving_kw,
            night_reduction_pct=req.night_reduction_pct,
            reactive_fix_pct=req.reactive_fix_pct,
            num_sites=req.num_sites,
            site_id=req.site_id,
        )
    except Exception as exc:
        raise internal_error(exc) from exc


@app.post("/api/agent/chat")
def api_agent_chat(req: ChatRequest) -> dict:
    return chat_executive(question=req.question, tc=req.tc, month=req.month, site_id=req.site_id)


@app.post("/api/agent/chat/stream")
def api_agent_chat_stream(req: ChatRequest) -> StreamingResponse:
    return StreamingResponse(
        stream_chat_executive(question=req.question, tc=req.tc, month=req.month, site_id=req.site_id),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/api/voice/briefing")
async def api_voice_briefing(req: VoiceRequest) -> dict:
    return await generate_executive_briefing(tc=req.tc, month=req.month, site_id=req.site_id)


@app.get("/api/voice/briefing/stream")
async def api_voice_briefing_stream(
    tc: float = Query(default=3.75, gt=0, le=15.0),
    month: str | None = Query(default=None),
    site_id: str = Query(default="salaverry"),
) -> StreamingResponse:
    return StreamingResponse(
        stream_briefing_audio(tc=tc, month=month, site_id=site_id),
        media_type="audio/mpeg",
    )


@app.post("/api/invoices/upload")
async def api_upload_invoice(
    file: UploadFile = File(...),
    tc: float = Form(default=3.75, gt=0, le=15),
) -> dict:
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Solo se aceptan recibos en formato PDF.")
    content = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="El PDF supera el límite de 4 MiB.")
    if not content.startswith(b"%PDF-"):
        raise HTTPException(status_code=400, detail="El archivo no tiene firma válida de documento PDF (%PDF-).")
    try:
        return await run_in_threadpool(ingest_invoice_pdf, file_bytes=content, filename=file.filename, tc=tc)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/invoices/load-september")
def api_load_september(tc: float = Query(default=3.75, gt=0, le=15.0)) -> dict:
    require_demo_tools()
    try:
        return load_september_sample(tc=tc)
    except Exception as exc:
        raise internal_error(exc) from exc


@app.post("/api/invoices/reset-demo")
def api_reset_demo(tc: float = Query(default=3.75, gt=0, le=15.0)) -> dict:
    require_demo_tools()
    return reset_demo_invoices(tc=tc)


@app.post("/api/sites/onboard")
async def api_onboard_site(
    site_name: str = Form(..., min_length=2, max_length=80),
    archetype: str = Form(default="mediano"),
    bill_file: UploadFile = File(...),
    plan_file: UploadFile | None = File(default=None),
    tc: float = Form(default=3.75, gt=0, le=15),
) -> dict:
    bill_bytes = await bill_file.read(MAX_UPLOAD_BYTES + 1)
    if len(bill_bytes) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="El recibo supera el límite de 4 MiB.")
    plan_bytes: bytes | None = None
    plan_filename: str | None = None
    if plan_file and plan_file.filename:
        plan_bytes = await plan_file.read(MAX_UPLOAD_BYTES + 1)
        if len(bill_bytes) + len(plan_bytes) > MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=413, detail="El recibo y el plano superan el límite total de 4 MiB.")
        plan_filename = plan_file.filename
    try:
        return await run_in_threadpool(
            onboard_new_site,
            site_name=site_name,
            archetype=archetype,
            bill_bytes=bill_bytes,
            bill_filename=bill_file.filename or "recibo.pdf",
            bill_content_type=bill_file.content_type or "",
            plan_bytes=plan_bytes,
            plan_filename=plan_filename,
            tc=tc,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/api/sites/{site_id}/plan")
def api_get_site_plan(site_id: str) -> FileResponse:
    path = settings.salaverry_plan if site_id == "salaverry" else get_custom_plan_path(site_id)
    if not path or not path.is_file():
        raise HTTPException(status_code=404, detail="Esta sede no cuenta con plano cargado.")
    if path.suffix.lower() == ".pdf":
        return FileResponse(path, filename="plano.pdf")
    return FileResponse(path)


@app.post("/api/actions/toggle")
def api_toggle_action(req: ActionToggleRequest) -> dict:
    return toggle_approved_action(site_id=req.site_id, action_id=req.action_id, approved=req.approved)
