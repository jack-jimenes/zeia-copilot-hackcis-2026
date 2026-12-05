"""API del panel gerencial Zeia."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager, suppress
import json
import logging
from pathlib import Path
from threading import Lock
from typing import Annotated, BinaryIO, Literal
from datetime import datetime, timezone
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, Field, StringConstraints
from postgrest.exceptions import APIError
from starlette.concurrency import run_in_threadpool
from storage3.exceptions import StorageApiError

from app.agents import model_agent, network_answers
from app.agents.orchestrator import chat_executive, stream_chat_executive
from app.core.config import settings
from app.services import auth, gateways, historical_replay, telemetry_publisher
from app.services.analytics import get_dashboard_payload, get_portfolio_summary, public_floor
from app.services.cad_executive import UNKNOWN_FLOOR, apply_assignments
from app.services.cad_extraction import stable_id
from app.services.electrical_network import NETWORK_VERSION
from app.services.custom_sites import onboard_new_site, onboard_site_events
from app.services.history_ingest import ingest_history_csv
from app.services.iot_stream import IotBlock, ingest_iot_block, iot_status
from app.services.pdf_ingest import InvalidDocument, import_kallpa, ingest_invoice_pdf
from app.services.simulator import run_simulation
from app.services.unifilar import CAD_ANALYSIS_VERSION, CAD_TYPES, asset_key, evidence_key, import_unifilar
from app.services.storage import EmailTaken, OlderIotBlock, SiteBusy, SiteNotFound, storage
from app.services.voice import generate_executive_briefing, stream_briefing_audio

MAX_UPLOAD_BYTES = 5 * 1024 * 1024
MAX_HISTORY_BYTES = 1024 * 1024 * 1024
MAX_CAD_BYTES = 25 * 1024 * 1024
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    sites = telemetry_publisher.configured_sites()
    task = asyncio.create_task(telemetry_publisher.run(sites))
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


app = FastAPI(title="FisiOps · Zeia Copilot API", version="2.0.0", lifespan=lifespan)

origins = [o.strip() for o in settings.CORS_ORIGINS.split(",") if o.strip() and o.strip() != "*"]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins or ["http://localhost:3000", "http://127.0.0.1:3000",
                              "http://localhost:3001", "http://127.0.0.1:3001"],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization", "X-Gemini-Api-Key"],
)

CurrentUser = Annotated[dict, Depends(auth.require_manager)]
Admin = Annotated[dict, Depends(auth.require_admin)]
Email = Annotated[str, StringConstraints(strip_whitespace=True, to_lower=True, max_length=254, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")]
Period = Annotated[str, StringConstraints(pattern=r"^20\d{2}-(0[1-9]|1[0-2])$")]
ActionId = Annotated[str, StringConstraints(pattern=r"^ACT_(PEAK_CHILLERS|REACTIVA_VENT|NOCTURNO_PISOS|SERVICIOS_BASE)$")]
SessionId = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=96)]
ChatTopic = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64, pattern=r"^[a-z0-9_]+$")]


class LoginRequest(BaseModel):
    email: Email
    password: str = Field(min_length=1, max_length=256)


class RegisterRequest(LoginRequest):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=100)]
    company: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]
    password: str = Field(min_length=6, max_length=256)


class ManagerAccess(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=100)]
    company: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]
    email: Email
    access_enabled: bool


class SiteRequest(BaseModel):
    tc: float = Field(default=3.75, gt=0, le=15.0)
    month: Period | None = None
    site_id: UUID | None = None


class SimulateRequest(SiteRequest):
    peak_shaving_kw: float = Field(default=45.0, ge=0, le=200)
    night_reduction_pct: float = Field(default=75.0, ge=0, le=100)
    reactive_fix_pct: float = Field(default=100.0, ge=0, le=100)
    num_sites: int = Field(default=1, ge=1, le=500)


class AgentSuggestionsRequest(SiteRequest):
    gemini_api_key: str | None = Field(default=None, max_length=256)


class ChatRequest(SiteRequest):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=500)]
    scope: Literal["month", "all_invoices"] = "month"
    session_id: SessionId | None = None
    gemini_api_key: str | None = Field(default=None, max_length=256)
    previous_topic: ChatTopic | None = None
    previous_month: Period | None = None
    previous_targets: list[model_agent.Target] = Field(default_factory=list, max_length=4)


class AgentModelRequest(BaseModel):
    model: model_agent.Model


class CadAssignment(BaseModel):
    piso_id: str | None = Field(default=None, max_length=80)
    tablero_id: str | None = Field(default=None, max_length=80)
    piso_nombre: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=65)] | None = None


class CuratedCadExecutivePayload(BaseModel):
    resumen_gerencial: dict
    pisos: list[dict]
    tableros: list[dict]
    conexiones_identificadas: list[dict]
    por_revisar: list[dict]
    metricas_auditoria: dict
    red_electrica: dict | None = None
    boards: list[dict] | None = None
    outlets: list[dict] | None = None


class ActionToggleRequest(BaseModel):
    site_id: UUID
    action_id: ActionId
    approved: bool = True


@app.exception_handler(SiteNotFound)
async def site_not_found(_: Request, __: SiteNotFound) -> Response:
    return JSONResponse({"detail": "No se encontró la sede."}, status_code=404)


@app.exception_handler(SiteBusy)
async def site_busy(_: Request, __: SiteBusy) -> Response:
    return JSONResponse({"detail": "La sede está procesando otro cambio. Intenta nuevamente."}, status_code=409)


@app.exception_handler(RequestValidationError)
async def invalid_request(_: Request, exc: RequestValidationError) -> Response:
    safe_errors = [{key: value for key, value in error.items() if key in {"loc", "msg", "type"}} for error in exc.errors()]
    return JSONResponse({"detail": jsonable_encoder(safe_errors)}, status_code=422)


@app.middleware("http")
async def private_responses(request: Request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "private, no-store"
    return response


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "service": "zeia-copilot-backend"}


@app.post("/api/auth/register")
def api_register(req: RegisterRequest) -> dict:
    _require_self_service()
    return auth.register(req.name, req.company, req.email, req.password)


def _require_self_service() -> None:
    if settings.ADMIN_USER_IDS.strip():
        raise HTTPException(403, detail="El administrador de ZEIA gestiona las cuentas y los locales.")


@app.post("/api/auth/login")
def api_login(req: LoginRequest) -> dict:
    return auth.login(req.email, req.password)


@app.post("/api/admin/login")
def api_admin_login(req: LoginRequest) -> dict:
    return auth.login(req.email, req.password, admin=True)


@app.get("/api/auth/demo-status")
def api_demo_status() -> dict:
    return {"enabled": auth.demo_available(), **({"managed_onboarding": True} if settings.ADMIN_USER_IDS.strip() else {})}


@app.post("/api/auth/demo")
def api_demo_login() -> dict:
    return auth.login_demo()


@app.get("/api/auth/me")
def api_me(user: CurrentUser) -> dict:
    return {"user": user}


def _dashboard(user: dict, tc: float, month: str | None, site_id: UUID | None, require_site: bool = True) -> dict:
    data = get_dashboard_payload(tc=tc, month=month, site_id=str(site_id) if site_id else None, owner_id=user["id"])
    if require_site and data["empty_state"]:
        raise SiteNotFound
    return data


@app.get("/api/dashboard")
def api_dashboard(user: CurrentUser, tc: float = Query(default=3.75, gt=0, le=15),
                  month: Period | None = None, site_id: UUID | None = None) -> dict:
    return _dashboard(user, tc, month, site_id, require_site=False)


@app.get("/api/portfolio")
def api_portfolio(user: CurrentUser, tc: float = Query(default=3.75, gt=0, le=15),
                  month: Period | None = None) -> dict:
    return get_portfolio_summary(tc=tc, month=month, owner_id=user["id"])


@app.post("/api/iot/ingest")
def api_iot_ingest(block: IotBlock, user: CurrentUser) -> dict:
    try:
        return ingest_iot_block(user["id"], block)
    except OlderIotBlock as exc:
        raise HTTPException(409, detail="Ese corte es anterior al último recibido. Reinicia el envío para repetir el histórico.") from exc
    except ValueError as exc:
        raise HTTPException(400, detail=str(exc)) from exc


@app.get("/api/iot/status")
def api_iot_status(site_id: UUID, user: CurrentUser) -> dict:
    site = storage.get_site(user["id"], str(site_id))
    live = telemetry_publisher.uses_dataset(site) or str(site_id) in telemetry_publisher.configured_sites()
    replay = historical_replay.view(user["id"], str(site_id)) if not live else None
    return replay["status"] if replay else iot_status(user["id"], str(site_id), verify_owner=False)


class GatewayBinding(BaseModel):
    device: str = Field(min_length=1, max_length=160)
    circuit: str = Field(min_length=1, max_length=160)


class ReplayControl(BaseModel):
    action: Literal["pause", "resume", "step", "reset", "speed"]
    speed: Literal[1, 300, 3600] | None = None


SiteTime = Annotated[str, StringConstraints(pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$")]


class OperatingHours(BaseModel):
    opens_at: SiteTime
    closes_at: SiteTime


@app.get("/api/admin/managers")
def admin_managers(admin: Admin) -> dict:
    assignments = {}
    for site in storage.list_site_assignments():
        assignments.setdefault(site["owner_id"], []).append({key: site[key] for key in ("site_id", "name")})
    managers = [{**auth.public_user(user), "access_enabled": user.get("access_enabled", True),
                 "sites": sorted(assignments.get(user["id"], []), key=lambda site: site["name"].casefold())}
                for user in storage.list_managers() if not auth.is_admin(user["id"])]
    return {"managers": sorted(managers, key=lambda user: (user["company"].casefold(), user["name"].casefold()))}


@app.post("/api/admin/managers")
def admin_create_manager(req: RegisterRequest, admin: Admin) -> dict:
    return auth.public_user(auth.create_manager(req.name, req.company, req.email, req.password))


@app.put("/api/admin/managers/{owner}")
def admin_update_manager(owner: UUID, req: ManagerAccess, admin: Admin) -> dict:
    if auth.is_admin(str(owner)):
        raise HTTPException(404, detail="No encontramos ese gerente.")
    try:
        user = storage.update_manager(str(owner), req.model_dump())
    except EmailTaken as exc:
        raise HTTPException(409, detail="Ya existe una cuenta con ese correo.") from exc
    if user is None:
        raise HTTPException(404, detail="No encontramos ese gerente.")
    return {**auth.public_user(user), "access_enabled": user["access_enabled"]}


@app.get("/api/admin/managers/{owner}/sites")
def admin_sites(owner: UUID, admin: Admin) -> dict:
    return {"sites": [{"site_id": row["site_id"], "name": row["name"], "has_history": bool(row.get("silver_parquet_path"))}
                      for row in storage.list_sites(str(owner))]}


@app.get("/api/admin/managers/{owner}/sites/{site}/gateway")
def admin_gateway(owner: UUID, site: UUID, admin: Admin) -> dict:
    owner_id, site_id = str(owner), str(site)
    record = storage.get_site(owner_id, site_id)
    config = gateways.get_gateway(owner_id, site_id)
    plan = record.get("plan_key")
    return {**gateways.public_gateway(config), "status": iot_status(owner_id, site_id, verify_owner=False),
            "replay": historical_replay.state(owner_id, site_id),
            "replay_available": not record.get("telemetry_linked") and site_id not in telemetry_publisher.configured_sites(),
            "interval_minutes": telemetry_publisher.SECONDS_PER_BLOCK // 60,
            "operating_hours": storage.operating_hours(owner_id, site_id),
            "documents": {
                "plan_extension": Path(plan).suffix.lower() if plan else None,
                "history_months": sorted((record.get("history_summary") or {}).get("months", {})),
                "invoice_months": sorted(row["ym"] for row in storage.invoices(owner_id, site_id)),
            },
            "circuits": [{key: row[key] for key in ("normalized_code", "friendly_name")}
                         for row in storage.circuits(owner_id, site_id)]}


@app.get("/api/admin/managers/{owner}/sites/{site}/telemetry")
def admin_telemetry(owner: UUID, site: UUID, admin: Admin) -> dict:
    return iot_status(str(owner), str(site))


@app.put("/api/admin/managers/{owner}/sites/{site}/telemetry")
def admin_link_telemetry(owner: UUID, site: UUID, admin: Admin) -> dict:
    owner_id, site_id = str(owner), str(site)
    storage.get_site(owner_id, site_id)
    if historical_replay.configured(owner_id, site_id):
        raise HTTPException(409, detail="La sede ya tiene una reproducción de septiembre configurada.")
    storage.link_dataset(owner_id, site_id)
    try:
        telemetry_publisher.publish_datasets(datetime.now(timezone.utc), selected=storage.get_site(owner_id, site_id))
    except Exception:
        logger.exception("No se pudo publicar de inmediato el primer corte del flujo vinculado.")
    return iot_status(owner_id, site_id)


@app.put("/api/admin/managers/{owner}/sites/{site}/operating-hours")
def admin_operating_hours(owner: UUID, site: UUID, req: OperatingHours, admin: Admin) -> dict:
    if req.opens_at == req.closes_at:
        raise HTTPException(422, detail="La hora de apertura y la de cierre deben ser distintas.")
    hours = {**req.model_dump(), "timezone": "America/Lima"}
    storage.set_operating_hours(str(owner), str(site), hours)
    return {"operating_hours": hours}


@app.put("/api/admin/managers/{owner}/sites/{site}/gateway/bindings")
def admin_bind_gateway(owner: UUID, site: UUID, req: GatewayBinding, admin: Admin) -> dict:
    try:
        return gateways.bind(str(owner), str(site), req.device, req.circuit)
    except ValueError as exc:
        raise HTTPException(422, detail=str(exc)) from exc


@app.post("/api/admin/managers/{owner}/sites/{site}/replay")
def admin_start_replay(owner: UUID, site: UUID, admin: Admin) -> dict:
    record = storage.get_site(str(owner), str(site))
    if record.get("telemetry_linked") or str(site) in telemetry_publisher.configured_sites():
        raise HTTPException(409, detail="La sede publica cortes históricos por el gateway automático.")
    try:
        return historical_replay.start(str(owner), str(site))
    except ValueError as exc:
        raise HTTPException(422, detail=str(exc)) from exc


@app.get("/api/admin/managers/{owner}/sites/{site}/replay")
def admin_replay_status(owner: UUID, site: UUID, admin: Admin) -> dict:
    owner_id, site_id = str(owner), str(site)
    storage.get_site(owner_id, site_id)
    return historical_replay.state(owner_id, site_id) or iot_status(owner_id, site_id, verify_owner=False)


@app.put("/api/admin/managers/{owner}/sites/{site}/replay")
def admin_control_replay(owner: UUID, site: UUID, req: ReplayControl, admin: Admin) -> dict:
    try:
        historical_replay.control(str(owner), str(site), req.action, req.speed)
        return admin_replay_status(owner, site, admin)
    except ValueError as exc:
        raise HTTPException(422, detail=str(exc)) from exc


@app.post("/api/gateways/ingest")
def gateway_ingest(block: IotBlock, request: Request) -> dict:
    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise HTTPException(401, detail="Ingresa la credencial del gateway.")
    try:
        return gateways.receive(token, block)
    except OlderIotBlock as exc:
        raise HTTPException(409, detail="El local ya recibió un corte posterior.") from exc
    except ValueError as exc:
        raise HTTPException(422, detail=str(exc)) from exc


@app.post("/api/iot/reset")
def api_iot_reset(site_id: UUID, user: CurrentUser) -> dict:
    owner, site = user["id"], str(site_id)
    storage.reset_iot(owner, site)
    return {"ok": True, **iot_status(owner, site, verify_owner=False)}


@app.post("/api/simulate")
def api_simulate(req: SimulateRequest, user: CurrentUser) -> dict:
    dashboard = _dashboard(user, req.tc, req.month, req.site_id)
    return run_simulation(dashboard=dashboard, peak_shaving_kw=req.peak_shaving_kw,
                          night_reduction_pct=req.night_reduction_pct, reactive_fix_pct=req.reactive_fix_pct,
                          num_sites=req.num_sites)


def _extract_gemini_key(request: Request, body_key: str | None) -> str | None:
    raw = (request.headers.get("X-Gemini-Api-Key") or body_key or "").strip()
    return raw or None


def _agent_user_id(user: dict | None) -> str:
    return str((user or {}).get("id") or "").strip() or "anonymous"


@app.post("/api/agent/chat")
def api_agent_chat(req: ChatRequest, request: Request, user: CurrentUser) -> dict:
    dashboard = _chat_dashboard(req, user)
    api_key = _extract_gemini_key(request, req.gemini_api_key)
    user_id = _agent_user_id(user)
    return chat_executive(
        req.question,
        dashboard,
        req.scope,
        req.previous_topic,
        req.previous_month,
        req.previous_targets,
        lambda month: _chat_dashboard(req, user, month),
        session_id=req.session_id,
        owner_id=user["id"],
        user_id=user_id,
        api_key=api_key,
    )


def _chat_dashboard(req: SiteRequest, user: dict, month: str | None = None) -> dict:
    dashboard = get_dashboard_payload(tc=req.tc, month=month or req.month,
                                      site_id=str(req.site_id) if req.site_id else None,
                                      owner_id=user["id"], include_agent_data=True)
    if dashboard["empty_state"]:
        raise HTTPException(404, detail="Selecciona una sede para consultar sus datos.")
    agent_data = dashboard["agent_data"]
    agent_data["red_electrica"] = _site_network(user["id"], dashboard.get("site_id"))
    # Contrato de medición para el agente: alias, estado de cada punto y energía sin medir, armado desde el plano.
    agent_data["contrato_medicion"] = network_answers.measurement_contract(agent_data, [], dashboard.get("selected_month"))
    return dashboard


def _site_network(owner: str, site: str | None) -> dict | None:
    """Grafo eléctrico del unifilar de la sede, si ya fue procesado."""
    if not site:
        return None
    try:
        record = storage.get_site(owner, site)
        if storage.get_asset(asset_key(owner, site, record.get("plan_key"))) is None:
            return None
        topology = _cad_topology(owner, site, record)
        network = topology.get("red_electrica") or (topology.get("executive") or {}).get("red_electrica")
        if network and network.get("version", 0) >= NETWORK_VERSION:
            return network
        return _build_missing_network(owner, site, record) or network
    except (SiteNotFound, HTTPException, OSError, StorageApiError, ValueError):
        return None


def _build_missing_network(owner: str, site: str, record: dict) -> dict | None:
    """Un mapa curado no se relee; si le falta la red eléctrica o es de una versión anterior, se arma desde el plano guardado."""
    if record.get("plan_type") not in CAD_TYPES.values() or not record.get("plan_key"):
        return None
    key = asset_key(owner, site, record.get("plan_key"))
    with _cad_refresh_locks[hash((owner, site)) % len(_cad_refresh_locks)]:
        topology = _load_cad_topology(key, fresh=True)
        network = topology.get("red_electrica")
        if network and network.get("version", 0) >= NETWORK_VERSION:
            return network
        plan = storage.get_asset(record["plan_key"])
        if not plan:
            return None
        try:
            network = import_unifilar(plan, Path(record["plan_key"]).suffix)[0].get("red_electrica")
        except (ValueError, OSError):
            logger.warning("No se pudo armar la red eléctrica desde el plano guardado.")
            return None
        if network:
            topology["red_electrica"] = network
            storage.put_asset(key, json.dumps(topology, ensure_ascii=False).encode("utf-8"),
                              "application/json", overwrite=True)
        return network


@app.post("/api/agent/chat/stream")
def api_agent_chat_stream(req: ChatRequest, request: Request, user: CurrentUser) -> StreamingResponse:
    dashboard = _chat_dashboard(req, user)
    api_key = _extract_gemini_key(request, req.gemini_api_key)
    user_id = _agent_user_id(user)

    def _stream():
        yield from stream_chat_executive(
            req.question,
            dashboard,
            req.scope,
            req.previous_topic,
            req.previous_month,
            req.previous_targets,
            lambda month: _chat_dashboard(req, user, month),
            session_id=req.session_id,
            owner_id=user["id"],
            user_id=user_id,
            api_key=api_key,
        )

    return StreamingResponse(
        _stream(),
        media_type="text/event-stream",
        headers={"X-Accel-Buffering": "no"},
    )


@app.post("/api/agent/suggestions")
def api_agent_suggestions(req: AgentSuggestionsRequest, request: Request, user: CurrentUser) -> dict:
    dashboard = _chat_dashboard(req, user)
    api_key = _extract_gemini_key(request, req.gemini_api_key)
    return model_agent.suggest(dashboard, api_key=api_key)


@app.get("/api/admin/ai")
def admin_ai(admin: Admin) -> dict:
    return model_agent.usage_status()


@app.put("/api/admin/ai")
def admin_ai_model(req: AgentModelRequest, admin: Admin) -> dict:
    model_agent.set_model(req.model)
    return model_agent.usage_status()


@app.post("/api/admin/ai/check")
def admin_ai_check(admin: Admin) -> dict:
    return model_agent.check_connection()


@app.get("/api/admin/ai/sol")
def admin_ai_sol(admin: Admin) -> dict:
    return model_agent.sol_status()


@app.post("/api/voice/briefing")
def api_voice_briefing(req: SiteRequest, user: CurrentUser) -> dict:
    return generate_executive_briefing(user["id"], _dashboard(user, req.tc, req.month, req.site_id))


@app.get("/api/voice/briefing/stream")
def api_voice_briefing_stream(user: CurrentUser, tc: float = Query(default=3.75, gt=0, le=15),
                             month: Period | None = None, site_id: UUID | None = None) -> StreamingResponse:
    return StreamingResponse(
        stream_briefing_audio(user["id"], _dashboard(user, tc, month, site_id)),
        media_type="audio/mpeg", headers={"X-Accel-Buffering": "no"},
    )


async def _read_upload(file: UploadFile, kind: str, limit: int = MAX_UPLOAD_BYTES) -> bytes:
    content = await file.read(limit + 1)
    if len(content) > limit:
        raise HTTPException(413, detail=f"{kind} supera el límite permitido de {limit // (1024 * 1024)} MB.")
    return content


@app.post("/api/invoices/upload")
async def api_upload_invoice(user: CurrentUser, site_id: Annotated[UUID, Form()],
                             file: UploadFile = File(...), tc: float = Form(default=3.75, gt=0, le=15)) -> dict:
    _require_self_service()
    return await _upload_invoice(user["id"], str(site_id), file, tc)


async def _upload_invoice(owner: str, site_id: str, file: UploadFile, tc: float) -> dict:
    content = await _read_upload(file, "El recibo")
    try:
        return await run_in_threadpool(ingest_invoice_pdf, owner, site_id, content, file.filename or "", tc)
    except InvalidDocument as exc:
        raise HTTPException(400, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, detail=str(exc)) from exc


async def _onboard_args(user: CurrentUser, site_name: str = Form(..., min_length=2, max_length=80),
                        archetype: str = Form(default="mediano"), bill_file: UploadFile = File(...),
                        plan_file: UploadFile | None = File(default=None), tc: float = Form(default=3.75, gt=0, le=15)) -> tuple:
    plan_name = (plan_file.filename or "") if plan_file else None
    bill = await _read_upload(bill_file, "El recibo")
    limit = MAX_CAD_BYTES if Path(plan_name or "").suffix.lower() in CAD_TYPES else MAX_UPLOAD_BYTES
    plan = await _read_upload(plan_file, "El plano", limit) if plan_file else None
    return user["id"], site_name, archetype, bill, bill_file.filename or "", plan, plan_name, tc


@app.post("/api/sites/onboard")
async def api_onboard_site(args: Annotated[tuple, Depends(_onboard_args)]) -> dict:
    _require_self_service()
    try:
        return await run_in_threadpool(onboard_new_site, *args)
    except ValueError as exc:
        raise HTTPException(422, detail=str(exc)) from exc


@app.post("/api/admin/managers/{owner}/sites")
async def admin_onboard_site(owner: UUID, admin: Admin, site_name: str = Form(..., min_length=2, max_length=80),
                             bill_file: UploadFile = File(...), plan_file: UploadFile | None = File(default=None),
                             archetype: Literal["compacto", "mediano", "grande"] = Form(default="mediano")) -> dict:
    owner_id = str(owner)
    if not await run_in_threadpool(storage.find_user, id=owner_id) or auth.is_admin(owner_id):
        raise HTTPException(404, detail="Selecciona una cuenta de gerente.")
    args = await _onboard_args({"id": owner_id}, site_name, archetype, bill_file, plan_file, 3.75)
    if not site_name.strip() or len(site_name.strip()) < 2:
        raise HTTPException(422, detail="Ingresa un nombre válido para el local.")
    return _onboard_stream(args)


@app.post("/api/admin/managers/{owner}/sites/{site}/invoices")
async def admin_upload_invoice(owner: UUID, site: UUID, admin: Admin, file: UploadFile = File(...)) -> dict:
    return await _upload_invoice(str(owner), str(site), file, 3.75)


@app.post("/api/admin/managers/{owner}/invoices")
async def admin_import_invoices(owner: UUID, admin: Admin, files: list[UploadFile] = File(...),
                                selected_site: UUID | None = Form(default=None)) -> dict:
    if not 1 <= len(files) <= 20:
        raise HTTPException(422, detail="Envía entre uno y veinte PDF por lote.")
    owner_id = str(owner)
    sites = {site["site_id"]: site["name"] for site in await run_in_threadpool(storage.list_sites, owner_id)}
    selected = str(selected_site) if selected_site else None
    if selected and selected not in sites:
        raise SiteNotFound
    supplies = await run_in_threadpool(storage.invoice_supplies, owner_id)
    results = []
    for file in files:
        filename = Path(file.filename or "recibo.pdf").name
        try:
            content = await _read_upload(file, "El recibo")
            row = await run_in_threadpool(import_kallpa, owner_id, filename, content, sites, supplies, selected)
        except HTTPException as exc:
            row = {"filename": filename, "status": "invalid", "message": str(exc.detail)}
        results.append(row)
    return {"results": results}


@app.post("/api/sites/onboard/stream")
async def api_onboard_site_stream(args: Annotated[tuple, Depends(_onboard_args)]) -> StreamingResponse:
    _require_self_service()
    return _onboard_stream(args)


def _onboard_stream(args: tuple) -> StreamingResponse:
    def events():
        try:
            yield from (f"data: {json.dumps(event, ensure_ascii=False)}\n\n" for event in onboard_site_events(*args))
        except ValueError as exc:
            yield f"data: {json.dumps({'type': 'error', 'message': str(exc)}, ensure_ascii=False)}\n\n"
        except Exception:
            logger.exception("Falló el alta de una sede.")
            yield 'data: {"type":"error","message":"No pudimos guardar la sede. Intenta de nuevo."}\n\n'

    return StreamingResponse(events(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"})


_cad_refresh_locks = tuple(Lock() for _ in range(64))


def _load_cad_topology(key: str, *, fresh: bool = False) -> dict:
    asset = storage.get_asset(key, fresh=fresh)
    if asset is None:
        raise HTTPException(404, detail="El mapa del unifilar no está disponible.")
    return json.loads(asset)


def _cad_needs_refresh(topology: dict, record: dict) -> bool:
    if record.get("plan_type") not in CAD_TYPES.values() or not record.get("plan_key"):
        return False
    if topology.get("curated"):
        # Un mapa curado es una foto del lector en su versión: cuando el lector mejora, se vuelve a leer del plano.
        return (topology.get("analysis_version") or 0) < CAD_ANALYSIS_VERSION
    return (topology.get("analysis_version") != CAD_ANALYSIS_VERSION or "inventory" not in topology
            or "executive" not in topology)


def _cad_topology(owner: str, site: str, record: dict) -> dict:
    key = asset_key(owner, site, record.get("plan_key"))
    evidence = evidence_key(owner, site, record.get("plan_key"))
    topology = _load_cad_topology(key)
    if not _cad_needs_refresh(topology, record):
        return topology

    # Las pestañas que abren la misma sede comparten una sola relectura del DWG.
    with _cad_refresh_locks[hash((owner, site)) % len(_cad_refresh_locks)]:
        topology = _load_cad_topology(key, fresh=True)
        if not _cad_needs_refresh(topology, record):
            return topology
        try:
            plan = storage.get_asset(record["plan_key"])
            if plan:
                archives = []
                refreshed, _ = import_unifilar(plan, Path(record["plan_key"]).suffix, save_evidence=archives.append)
                storage.put_asset(evidence, archives[0], "application/gzip", overwrite=True)
                storage.put_asset(key, json.dumps(refreshed, ensure_ascii=False).encode("utf-8"),
                                  "application/json", overwrite=True)
                topology = refreshed
                try:
                    storage.get_site(owner, site)
                except SiteNotFound:
                    storage.discard_replaced_asset(key)
                    storage.discard_replaced_asset(evidence)
                    raise
        except (ValueError, OSError, StorageApiError):
            logger.warning("No se pudo actualizar el análisis de un plano existente.")
        return topology


@app.get("/api/sites/{site_id}/circuits")
def api_site_circuits(site_id: UUID, user: CurrentUser) -> dict:
    owner, site = user["id"], str(site_id)
    record = storage.get_site(owner, site)
    fields = ("raw_code", "normalized_code", "friendly_name", "floor_number", "area_id", "equipment_type")
    result = {"site_id": site, "floors": [public_floor(row, site) for row in storage.floors(owner, site) if row.get("floor_number")],
              "circuits": [{key: row[key] for key in fields} for row in storage.circuits(owner, site)]}
    if record.get("plan_type") in CAD_TYPES.values() or storage.get_asset(asset_key(owner, site)) is not None:
        topology = _cad_topology(owner, site, record)
        if "executive" in topology:
            topology["executive"] = apply_assignments(topology["executive"], record.get("cad_review_assignments", {}))
        result["unifilar"] = topology
    return result


@app.put("/api/sites/{site_id}/cad/executive")
def api_put_cad_executive(site_id: UUID, req: CuratedCadExecutivePayload, user: CurrentUser) -> dict:
    owner, site = user["id"], str(site_id)
    record = storage.get_site(owner, site)
    key = asset_key(owner, site, record.get("plan_key"))
    existing = storage.get_asset(key)
    topology = json.loads(existing) if existing else {"format": "dxf", "boards": [], "outlets": []}
    topology["analysis_version"] = CAD_ANALYSIS_VERSION
    topology["curated"] = True
    topology["executive"] = req.model_dump(exclude={"boards", "outlets"})
    if req.boards is not None:
        topology["boards"] = req.boards
    if req.outlets is not None:
        topology["outlets"] = req.outlets
    storage.put_asset(key, json.dumps(topology, ensure_ascii=False).encode("utf-8"), "application/json", overwrite=True)
    return {
        "ok": True,
        "site_id": site,
        "executive": apply_assignments(topology["executive"], record.get("cad_review_assignments", {})),
    }


@app.post("/api/sites/{site_id}/cad/review/{element_id}")
def api_assign_cad_review(site_id: UUID, element_id: str, request: CadAssignment, user: CurrentUser) -> dict:
    owner, site = user["id"], str(site_id)
    record = storage.get_site(owner, site)
    base = _cad_topology(owner, site, record).get("executive")
    if not base or not any(item["id"] == element_id for item in base["por_revisar"]):
        raise HTTPException(404, detail="No encontramos el elemento por revisar.")
    document = apply_assignments(base, record.get("cad_review_assignments", {}))
    floors = {floor["id"]: floor for floor in document["pisos"]}
    floor, board, floor_name = request.piso_id, request.tablero_id, request.piso_nombre
    if floor and (floor_name or floor == UNKNOWN_FLOOR or floor not in floors):
        raise HTTPException(422, detail="Selecciona un piso válido o escribe un nombre nuevo.")
    if board and not any(item["id"] == board for item in document["tableros"]):
        raise HTTPException(422, detail="Selecciona un tablero de esta sede.")
    if floor_name:
        floor = next((id for id, item in floors.items() if item["nombre"].casefold() == floor_name.casefold()), None)
        floor = floor or f"manual:{stable_id(floor_name.casefold())}"
    if not floor and not board:
        raise HTTPException(422, detail="Indica un piso o un tablero.")
    if floor and floor.startswith("manual:") and not floor_name:
        floor_name = floors[floor]["nombre"]
    try:
        storage.assign_cad_element(owner, site, element_id, {"piso_id": floor, "piso_nombre": floor_name, "tablero_id": board})
    except APIError as exc:
        if exc.code not in {"PGRST202", "42883"}:
            raise
        raise HTTPException(503, detail="Aplica el esquema de Supabase actualizado para habilitar la revisión manual.") from exc
    saved = storage.get_site(owner, site)
    return apply_assignments(base, saved["cad_review_assignments"])


@app.get("/api/sites/{site_id}/cad/evidence")
def api_cad_evidence(site_id: UUID, user: CurrentUser) -> Response:
    owner, site = user["id"], str(site_id)
    record = storage.get_site(owner, site)
    _cad_topology(owner, site, record)
    evidence = storage.get_asset(evidence_key(owner, site, record.get("plan_key")))
    if evidence is None:
        raise HTTPException(404, detail="El archivo de auditoría CAD no está disponible.")
    return Response(evidence, media_type="application/gzip",
                    headers={"Content-Disposition": 'attachment; filename="evidencia-cad.json.gz"',
                             "X-Content-Type-Options": "nosniff"})


@app.get("/api/sites/{site_id}/floors/{floor_number}/image")
def api_floor_image(site_id: UUID, floor_number: int, user: CurrentUser) -> Response:
    owner, site = user["id"], str(site_id)
    storage.get_site(owner, site)
    floor = next((row for row in storage.floors(owner, site) if row.get("floor_number") == floor_number), {})
    key = floor.get("image_storage_path")
    asset = storage.get_asset(key, fresh=True) if key else None
    if asset is None:
        raise HTTPException(404, detail="Este piso no tiene un plano disponible.")
    return Response(asset, media_type="image/svg+xml" if key.endswith(".svg") else "image/png",
                    headers={"X-Content-Type-Options": "nosniff", "Content-Security-Policy": "default-src 'none'; sandbox",
                             "Cache-Control": "private, no-store"})


def _ingest_history(owner: str, site: str, content: BinaryIO, tc: float) -> dict:
    summary = ingest_history_csv(owner, site, content)
    dashboard = get_dashboard_payload(tc=tc, site_id=site, month=max(summary["months"]), owner_id=owner)
    return {"ok": True, "message": "Diagnóstico actualizado. Ya puedes revisar los consumos del histórico.",
            "dashboard": dashboard}


@app.post("/api/sites/{site_id}/ingest-history")
async def api_ingest_history(site_id: UUID, user: CurrentUser, file: UploadFile = File(...),
                             tc: float = Form(default=3.75, gt=0, le=15)) -> dict:
    _require_self_service()
    owner, site = user["id"], str(site_id)
    await run_in_threadpool(storage.get_site, owner, site)
    if await run_in_threadpool(historical_replay.configured, owner, site):
        raise HTTPException(409, detail="El histórico está reservado para la reproducción programada de este local.")
    return await _upload_history(owner, site, file, tc)


async def _upload_history(owner: str, site: str, file: UploadFile, tc: float) -> dict:
    if Path(file.filename or "").suffix.lower() != ".csv":
        raise HTTPException(400, detail="Selecciona un archivo CSV con las lecturas de la sede.")
    if file.size is not None and file.size > MAX_HISTORY_BYTES:
        raise HTTPException(413, detail="El histórico supera el límite permitido de 1024 MB.")
    try:
        return await run_in_threadpool(_ingest_history, owner, site, file.file, tc)
    except ValueError as exc:
        raise HTTPException(400, detail=str(exc)) from exc


def _replace_cad(owner: str, site: str, content: bytes, extension: str) -> None:
    record = storage.get_site(owner, site)
    archives = []
    topology, _ = import_unifilar(content, extension, save_evidence=archives.append)
    key = f"{owner}/{site}/plan-{uuid4().hex}{extension}"
    assets = [(key, content, CAD_TYPES[extension]),
              (asset_key(owner, site, key), json.dumps(topology, ensure_ascii=False).encode(), "application/json")]
    if archives:
        assets.append((evidence_key(owner, site, key), archives[0], "application/gzip"))
    written = []
    try:
        for path, data, mime_type in assets:
            storage.put_asset(path, data, mime_type)
            written.append(path)
        storage.set_cad_plan(owner, site, record.get("plan_key"), key, CAD_TYPES[extension])
    except (SiteNotFound, SiteBusy, OSError, StorageApiError, APIError):
        for path in written:
            storage.discard_replaced_asset(path)
        raise


@app.post("/api/admin/managers/{owner}/sites/{site}/plan")
async def admin_upload_plan(owner: UUID, site: UUID, admin: Admin, file: UploadFile = File(...)) -> dict:
    extension = Path(file.filename or "").suffix.lower()
    if extension not in CAD_TYPES:
        raise HTTPException(422, detail="Selecciona un plano DWG o DXF.")
    await run_in_threadpool(storage.get_site, str(owner), str(site))
    content = await _read_upload(file, "El plano CAD", MAX_CAD_BYTES)
    try:
        await run_in_threadpool(_replace_cad, str(owner), str(site), content, extension)
    except ValueError as exc:
        raise HTTPException(422, detail=str(exc)) from exc
    return {"ok": True, "message": "Plano CAD actualizado."}


@app.get("/api/sites/{site_id}/plan")
def api_get_site_plan(site_id: UUID, user: CurrentUser) -> Response:
    site = storage.get_site(user["id"], str(site_id))
    if not site["plan_key"]:
        raise HTTPException(404, detail="Esta sede aún no tiene un plano cargado.")
    asset = storage.get_asset(site["plan_key"])
    if asset is None:
        raise HTTPException(404, detail="El plano no está disponible.")
    headers = {"X-Content-Type-Options": "nosniff"}
    if site["plan_type"] in CAD_TYPES.values():
        extension = Path(site["plan_key"]).suffix
        headers["Content-Disposition"] = f'attachment; filename="unifilar{extension}"'
    return Response(asset, media_type=site["plan_type"], headers=headers)


@app.delete("/api/sites/{site_id}")
def api_delete_site(site_id: UUID, user: CurrentUser) -> dict:
    if auth.is_demo_user(user["id"]):
        raise HTTPException(403, detail="La sede de demostración está protegida contra eliminación.")
    _require_self_service()
    storage.delete_site(user["id"], str(site_id))
    return {"ok": True, "deleted_site_id": str(site_id)}


@app.post("/api/actions/toggle")
def api_toggle_action(req: ActionToggleRequest, user: CurrentUser) -> dict:
    owner, site_id = user["id"], str(req.site_id)
    storage.get_site(owner, site_id)
    storage.set_approval(owner, site_id, req.action_id, req.approved)
    return {"ok": True, "site_id": site_id, "action_id": req.action_id, "approved": req.approved,
            "site_actions": storage.approvals(owner, site_id)}