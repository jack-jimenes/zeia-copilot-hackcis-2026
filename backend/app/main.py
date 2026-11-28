"""API Principal FastAPI — FisiOps · Zeia Copilot (HACK[CIS] UNI 2026)."""

from __future__ import annotations

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from app.agents.orchestrator import chat_executive
from app.agents.work_order import generate_work_order
from app.core.config import settings
from app.services.analytics import get_dashboard_payload
from app.services.pdf_ingest import (
    ingest_invoice_pdf,
    load_september_sample,
    reset_demo_invoices,
)
from app.services.simulator import run_simulation
from app.services.voice import generate_executive_briefing

app = FastAPI(
    title="FisiOps · Zeia Copilot API",
    version="1.0.0",
    description="Centro de Mando Ejecutivo IA & Energía para Cliente de prueba S.A. (Salaverry)",
)

origins = [o.strip() for o in settings.CORS_ORIGINS.split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins or ["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class SimulateRequest(BaseModel):
    tc: float | None = Field(default=3.75, gt=0)
    month: str | None = None
    peak_shaving_kw: float = Field(default=45.0, ge=0, le=200)
    night_reduction_pct: float = Field(default=75.0, ge=0, le=100)
    reactive_fix_pct: float = Field(default=100.0, ge=0, le=100)
    num_sites: int = Field(default=1, ge=1, le=500)


class ChatRequest(BaseModel):
    question: str = Field(min_length=2)
    tc: float | None = Field(default=3.75, gt=0)
    month: str | None = None


class WorkOrderRequest(BaseModel):
    target_id: str | None = None
    tc: float | None = Field(default=3.75, gt=0)
    month: str | None = None


class VoiceRequest(BaseModel):
    tc: float | None = Field(default=3.75, gt=0)
    month: str | None = None


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "zeia-copilot-backend"}


@app.get("/api/dashboard")
def api_dashboard(
    tc: float = Query(default=3.75, gt=0),
    month: str | None = Query(default=None),
) -> dict:
    try:
        return get_dashboard_payload(tc=tc, month=month)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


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
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/agent/chat")
def api_agent_chat(req: ChatRequest) -> dict:
    return chat_executive(question=req.question, tc=req.tc, month=req.month)


@app.post("/api/agent/work-order")
def api_work_order(req: WorkOrderRequest) -> dict:
    return generate_work_order(target_id=req.target_id, tc=req.tc, month=req.month)


@app.post("/api/voice/briefing")
async def api_voice_briefing(req: VoiceRequest) -> dict:
    return await generate_executive_briefing(tc=req.tc, month=req.month)


@app.post("/api/invoices/upload")
async def api_upload_invoice(
    file: UploadFile = File(...),
    tc: float = Form(default=3.75),
) -> dict:
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Solo se aceptan recibos en formato PDF.")
    content = await file.read()
    try:
        return ingest_invoice_pdf(file_bytes=content, filename=file.filename, tc=tc)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/invoices/load-september")
def api_load_september(tc: float = Query(default=3.75, gt=0)) -> dict:
    try:
        return load_september_sample(tc=tc)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/invoices/reset-demo")
def api_reset_demo(tc: float = Query(default=3.75, gt=0)) -> dict:
    return reset_demo_invoices(tc=tc)
