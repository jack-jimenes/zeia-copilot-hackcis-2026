"""Memoria conversacional multi-turno y resolución de seguimiento para Zeia Copilot.

Conserva sede, períodos comparados/activos, equipos/tableros, área operativa, dominio
conversacional (datos vs. estructura/plano/Excel), último tópico y aclaraciones pendientes
entre turnos, con respaldo opcional en SQLite y compatibilidad total con clientes que solo
envían `previous_topic`, `previous_month` y `previous_targets`.
"""

from __future__ import annotations

import logging
import re
import sqlite3
import time
import unicodedata
from contextlib import closing
from pathlib import Path
from threading import Lock
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.core.config import settings

logger = logging.getLogger(__name__)

ClarificationSlot = Literal["periods", "metric", "equipment", "site"]
ConversationDomain = Literal["data", "network", "general"]

# Alineado con la separación de dominios introducida en network_answers.py (main)
_DATA_DOMAIN_RE = re.compile(
    r"consum|kwh|gast|soles|costo|factur|recibo|evento|anomal|alarma|pico|demanda|proyec|"
    r"ahorr|apag|noche|reactiv|tarifa|subio|bajo|aumento|disminu|compar|esperamos"
)
_PLAN_DOCUMENTS_RE = re.compile(
    r"memoria de calculo|cuadros? de cargas|excel|objetos? pegad|imagen(?:es)? (?:del|en el) plano|"
    r"secciones del plano|que (?:contiene|trae|hay en) el plano|leyenda del plano|tablas? (?:del|pegadas)"
)
_ALWAYS_NETWORK_RE = re.compile(
    r"unifilar|diagrama|topolog|balance de energia|doble conteo|puntos? (?:principal(?:es)? )?de medicion|"
    + _PLAN_DOCUMENTS_RE.pattern
)
_NETWORK_ASKS_RE = re.compile(
    r"medidor|medicion(?:es)? principal|submedid|analizador|que se mide|que no se mide|sin medicion|"
    r"de donde (?:se )?(?:alimenta|viene)|(?:se )?alimenta(?:do)?|aguas arriba|cuelga|conectad|"
    r"transformador|grupo electrogeno|transferencia|balance|cuadra|cobertura de medicion|"
    r"tablero general|tableros generales|acometida"
)
_PLAN_DOC_FOLLOWUP_RE = re.compile(
    r"advertencia[s]?|difiere|diferencia[s]? con el dibujo|hojas? (?:trae|tiene)|objetos? pegad|"
    r"que mas (?:trae|hay en) el plano|secciones?\s+(?:de\s+)?relevancia|memoria\s+(?:de\s+calculo|excel)"
)

_FOLLOWUP_CAUSE_RE = re.compile(
    r"por\s*que\s*(?:cambio|subio|bajo|aumento|disminuyo|vario|paso|fue|ocurrio)|"
    r"a\s*que\s*se\s*debe|cual\s*fue\s*la\s*causa|que\s*lo\s*explica|explica\s*(?:el\s*cambio|la\s*variacion|eso)|"
    r"que\s*movio\s*(?:el\s*recibo|la\s*factura|el\s*gasto)|razon\s*del\s*cambio"
)
_FOLLOWUP_EQUIPMENT_RE = re.compile(
    r"en\s*que\s*equipo|que\s*equipo[s]?\s*(?:se\s*ve|lo\s*explica|causo|genera|subio|cambio|explica)|"
    r"donde\s*se\s*ve|en\s*que\s*tablero|que\s*circuito[s]?|que\s*carga[s]?|"
    r"quien\s*(?:lo\s*)?(?:causo|genero|explica)|desagrega(?:lo)?\s*por\s*equipo"
)
_FOLLOWUP_GENERIC_RE = re.compile(
    r"^\s*(?:y\b|entonces\b|pero\b|eso\b|ese\b|esa\b|ahi\b|lo\s*mismo\b|cuanto\s*cambi|pagamos\s*mas\s*o\s*menos|"
    r"detalla(?:lo)?\b|profundiza\b|comparalo\b|muestrame\b|acompana(?:me)?\b|guiame\b)"
)
_DEICTIC_REF_RE = re.compile(
    r"\b(?:cambio|vario|subio|bajo|eso|esto|ahi|ese\s+mes|esos\s+meses|ese\s+periodo|esa\s+variacion|"
    r"ese\s+equipo|ese\s+tablero|ese\s+circuito|el\s+mismo)\b"
)


def _norm(text: str) -> str:
    cleaned = "".join(
        ch for ch in unicodedata.normalize("NFD", text.lower()) if not unicodedata.combining(ch)
    )
    cleaned = cleaned.replace("setiembre", "septiembre")
    return re.sub(r"\s+", " ", cleaned).strip()


def infer_question_domain(
    question: str,
    *,
    previous_domain: ConversationDomain | None = None,
) -> ConversationDomain:
    """Clasifica si la pregunta pertenece a datos analíticos o a estructura/plano/Excel."""
    words = _norm(question)
    if _ALWAYS_NETWORK_RE.search(words):
        return "network"
    if _DATA_DOMAIN_RE.search(words):
        return "data"
    if _NETWORK_ASKS_RE.search(words):
        return "network"
    if previous_domain == "network" and _PLAN_DOC_FOLLOWUP_RE.search(words):
        return "network"
    if previous_domain and (_FOLLOWUP_GENERIC_RE.search(words) or _DEICTIC_REF_RE.search(words)):
        return previous_domain
    return "general"


def infer_domain_from_topic(topic: str | None) -> ConversationDomain:
    if topic == "network":
        return "network"
    if topic in {None, "", "help", "general", "clarify"}:
        return "general"
    return "data"


class PendingClarification(BaseModel):
    missing_slot: ClarificationSlot
    original_question: str
    intended_topic: str
    partial_periods: list[str] = Field(default_factory=list)
    partial_equipment: list[str] = Field(default_factory=list)
    partial_area: str | None = None
    prompt: str
    options: list[dict[str, str]] = Field(default_factory=list)


class TurnRecord(BaseModel):
    question: str
    topic: str | None = None
    domain: ConversationDomain | None = None
    periods: list[str] = Field(default_factory=list)
    equipment: list[str] = Field(default_factory=list)
    area: str | None = None
    summary: str = ""
    timestamp: float = Field(default_factory=time.time)


class ConversationState(BaseModel):
    session_id: str
    site_id: str
    site_name: str = ""
    active_periods: list[str] = Field(default_factory=list)
    active_month: str | None = None
    active_equipment: list[str] = Field(default_factory=list)
    active_boards: list[str] = Field(default_factory=list)
    active_area: str | None = None
    last_topic: str | None = None
    last_domain: ConversationDomain | None = None
    last_metric: str | None = None
    last_targets: list[str] = Field(default_factory=list)
    pending_clarification: PendingClarification | None = None
    turns: list[TurnRecord] = Field(default_factory=list)
    updated_at: float = Field(default_factory=time.time)

    def reset_for_site(self, site_id: str, site_name: str = "") -> None:
        """Limpia entidades dependientes de la sede al cambiar de local sin perder la sesión."""
        self.site_id = site_id
        self.site_name = site_name or site_id
        self.active_periods = []
        self.active_month = None
        self.active_equipment = []
        self.active_boards = []
        self.active_area = None
        self.last_topic = None
        self.last_domain = None
        self.last_metric = None
        self.last_targets = []
        self.pending_clarification = None
        self.turns = []
        self.updated_at = time.time()

    def to_prompt_context(self) -> dict[str, Any]:
        """Resumen compacto listo para inyectar al planificador LLM o devolver al cliente."""
        return {
            "session_id": self.session_id,
            "site_id": self.site_id,
            "site_name": self.site_name,
            "active_periods": list(self.active_periods),
            "active_month": self.active_month,
            "active_equipment": list(self.active_equipment),
            "active_boards": list(self.active_boards),
            "active_area": self.active_area,
            "last_topic": self.last_topic,
            "last_domain": self.last_domain,
            "last_metric": self.last_metric,
            "last_targets": list(self.last_targets),
            "pending_clarification": (
                {
                    "missing_slot": self.pending_clarification.missing_slot,
                    "intended_topic": self.pending_clarification.intended_topic,
                    "original_question": self.pending_clarification.original_question,
                }
                if self.pending_clarification
                else None
            ),
            "recent_turns": [
                {
                    "question": t.question[:120],
                    "topic": t.topic,
                    "domain": t.domain,
                    "periods": t.periods,
                    "equipment": t.equipment[:3],
                }
                for t in self.turns[-4:]
            ],
        }


class ResolvedTurnContext(BaseModel):
    """Contexto ya resuelto para el turno actual fusionando pregunta + memoria previa."""

    session_id: str
    site_id: str
    site_name: str
    domain: ConversationDomain = "general"
    previous_domain: ConversationDomain | None = None
    switched_domain: bool = False
    periods: list[str] = Field(default_factory=list)
    primary_month: str | None = None
    equipment: list[str] = Field(default_factory=list)
    area: str | None = None
    inherited_topic: str | None = None
    is_followup: bool = False
    is_cause_followup: bool = False
    is_equipment_followup: bool = False
    is_plan_document_followup: bool = False
    resumed_from_clarification: bool = False
    resumed_question: str | None = None
    resumed_topic: str | None = None


class ConversationMemoryStore:
    """Almacén thread-safe con TTL en memoria y persistencia ligera opcional en SQLite."""

    def __init__(
        self,
        *,
        db_path: Path | None = None,
        ttl_seconds: int = 3600,
        max_turns: int = 12,
    ) -> None:
        self._db_path = db_path
        self._ttl = ttl_seconds
        self._max_turns = max_turns
        self._lock = Lock()
        self._cache: dict[str, ConversationState] = {}

    def _connect(self) -> sqlite3.Connection | None:
        if self._db_path is None:
            return None
        try:
            self._db_path.parent.mkdir(parents=True, exist_ok=True)
            con = sqlite3.connect(self._db_path, timeout=5)
            con.execute(
                "CREATE TABLE IF NOT EXISTS sessions ("
                "session_id TEXT PRIMARY KEY, payload TEXT NOT NULL, updated_at REAL NOT NULL)"
            )
            return con
        except (OSError, sqlite3.Error) as exc:
            logger.warning("Memoria SQLite no disponible; operando solo en RAM: %s", exc)
            return None

    def _prune_locked(self, now: float) -> None:
        expired = [sid for sid, st in self._cache.items() if now - st.updated_at > self._ttl]
        for sid in expired:
            self._cache.pop(sid, None)

    def _load_locked(self, session_id: str) -> ConversationState | None:
        now = time.time()
        self._prune_locked(now)
        cached = self._cache.get(session_id)
        if cached is not None:
            return cached
        con = self._connect()
        if con is None:
            return None
        try:
            with closing(con):
                row = con.execute(
                    "SELECT payload, updated_at FROM sessions WHERE session_id = ?",
                    [session_id],
                ).fetchone()
            if not row:
                return None
            if now - float(row[1]) > self._ttl:
                return None
            state = ConversationState.model_validate_json(row[0])
            self._cache[session_id] = state
            return state
        except Exception as exc:
            logger.warning("No se pudo deserializar sesión %s: %s", session_id, exc)
            return None

    def _save_locked(self, state: ConversationState) -> None:
        state.updated_at = time.time()
        if len(state.turns) > self._max_turns:
            state.turns = state.turns[-self._max_turns :]
        self._cache[state.session_id] = state
        con = self._connect()
        if con is None:
            return
        try:
            with closing(con), con:
                con.execute(
                    "INSERT OR REPLACE INTO sessions (session_id, payload, updated_at) VALUES (?, ?, ?)",
                    (state.session_id, state.model_dump_json(), state.updated_at),
                )
        except (OSError, sqlite3.Error) as exc:
            logger.warning("No se pudo persistir sesión %s: %s", state.session_id, exc)

    def get_or_create(
        self,
        session_id: str | None,
        *,
        site_id: str,
        site_name: str = "",
        selected_month: str | None = None,
        previous_topic: str | None = None,
        previous_month: str | None = None,
        previous_targets: list[str] | None = None,
        owner_id: str | None = None,
    ) -> ConversationState:
        """Recupera o crea el estado de la conversación, sincronizando cambios de sede y hints legacy."""
        resolved_sid = resolve_session_id(session_id, site_id=site_id, owner_id=owner_id)
        with self._lock:
            state = self._load_locked(resolved_sid)
            if state is None:
                state = ConversationState(
                    session_id=resolved_sid,
                    site_id=site_id,
                    site_name=site_name or site_id,
                    active_month=previous_month or selected_month,
                    active_periods=[previous_month] if previous_month else [],
                    last_topic=previous_topic,
                    last_domain=infer_domain_from_topic(previous_topic) if previous_topic else None,
                    last_targets=list(previous_targets or []),
                )
            else:
                if state.site_id != site_id:
                    state.reset_for_site(site_id, site_name)
                elif site_name and not state.site_name:
                    state.site_name = site_name
                if previous_topic and not state.last_topic:
                    state.last_topic = previous_topic
                    state.last_domain = infer_domain_from_topic(previous_topic)
                if previous_month and not state.active_periods:
                    state.active_periods = [previous_month]
                    state.active_month = previous_month
                if previous_targets and not state.last_targets:
                    state.last_targets = list(previous_targets)
                if not state.active_month and selected_month:
                    state.active_month = selected_month
            self._save_locked(state)
            return state.model_copy(deep=True)

    def record_turn(
        self,
        session_id: str,
        *,
        site_id: str,
        site_name: str = "",
        question: str,
        topic: str | None = None,
        domain: ConversationDomain | None = None,
        metric: str | None = None,
        periods: list[str] | None = None,
        equipment: list[str] | None = None,
        boards: list[str] | None = None,
        area: str | None = None,
        targets: list[str] | None = None,
        summary: str = "",
        pending_clarification: PendingClarification | None = None,
        clear_clarification: bool = True,
    ) -> ConversationState:
        """Actualiza la memoria al finalizar un turno y devuelve el estado persistido."""
        with self._lock:
            state = self._load_locked(session_id)
            if state is None:
                state = ConversationState(session_id=session_id, site_id=site_id, site_name=site_name or site_id)
            elif state.site_id != site_id:
                state.reset_for_site(site_id, site_name)

            if site_name:
                state.site_name = site_name

            clean_periods = list(dict.fromkeys(p for p in (periods or []) if p))
            if clean_periods:
                state.active_periods = clean_periods
                state.active_month = clean_periods[-1]

            clean_equipment = list(dict.fromkeys(e for e in (equipment or []) if e))
            if clean_equipment:
                state.active_equipment = clean_equipment[:6]

            clean_boards = list(dict.fromkeys(b for b in (boards or []) if b))
            if clean_boards:
                state.active_boards = clean_boards[:6]

            if area is not None:
                state.active_area = area

            resolved_domain = domain or infer_domain_from_topic(topic)
            if topic and topic not in {"clarify", "help"}:
                state.last_topic = topic
                state.last_domain = resolved_domain
            elif domain is not None:
                state.last_domain = domain

            if metric:
                state.last_metric = metric
            if targets is not None:
                state.last_targets = list(dict.fromkeys(targets))

            if pending_clarification is not None:
                state.pending_clarification = pending_clarification
            elif clear_clarification:
                state.pending_clarification = None

            state.turns.append(
                TurnRecord(
                    question=question.strip(),
                    topic=topic,
                    domain=resolved_domain,
                    periods=clean_periods or list(state.active_periods),
                    equipment=clean_equipment or list(state.active_equipment),
                    area=state.active_area,
                    summary=summary[:280],
                )
            )
            self._save_locked(state)
            return state.model_copy(deep=True)

    def clear(self, session_id: str) -> None:
        with self._lock:
            self._cache.pop(session_id, None)
            con = self._connect()
            if con is not None:
                try:
                    with closing(con), con:
                        con.execute("DELETE FROM sessions WHERE session_id = ?", [session_id])
                except (OSError, sqlite3.Error):
                    pass


def resolve_session_id(
    session_id: str | None,
    *,
    site_id: str,
    owner_id: str | None = None,
) -> str:
    """Garantiza un identificador estable de sesión incluso para clientes legacy sin session_id."""
    if session_id and session_id.strip():
        return session_id.strip()[:96]
    owner_tag = (owner_id or "default").strip()[:32]
    site_tag = (site_id or "salaverry").strip()[:40]
    return f"auto:{owner_tag}:{site_tag}"


def resolve_followup_context(
    state: ConversationState,
    question: str,
    *,
    explicit_months: list[str],
    explicit_equipment: list[str],
    explicit_area: str | None,
    selected_month: str | None,
) -> ResolvedTurnContext:
    """Combina la pregunta actual con la memoria manteniendo separadas consultas de datos y de plano."""
    words = _norm(question)
    prev_domain = state.last_domain or (infer_domain_from_topic(state.last_topic) if state.last_topic else None)
    current_domain = infer_question_domain(question, previous_domain=prev_domain)
    switched_domain = bool(prev_domain and current_domain != "general" and current_domain != prev_domain)

    is_plan_doc_followup = bool(
        prev_domain == "network" and _PLAN_DOC_FOLLOWUP_RE.search(words)
    )
    is_cause = current_domain != "network" and bool(_FOLLOWUP_CAUSE_RE.search(words))
    is_equip = current_domain != "network" and bool(_FOLLOWUP_EQUIPMENT_RE.search(words))
    is_generic = bool(_FOLLOWUP_GENERIC_RE.search(words)) or bool(_DEICTIC_REF_RE.search(words))
    is_followup = is_cause or is_equip or is_plan_doc_followup or is_generic

    resumed_from_clarification = False
    resumed_question: str | None = None
    resumed_topic: str | None = None
    periods = list(dict.fromkeys(explicit_months))
    equipment = list(dict.fromkeys(explicit_equipment))
    area = explicit_area

    pending = state.pending_clarification
    if pending is not None:
        supplied_periods = pending.missing_slot == "periods" and bool(periods)
        supplied_equipment = pending.missing_slot == "equipment" and (bool(equipment) or bool(area))
        supplied_metric = pending.missing_slot == "metric" and bool(
            re.search(r"soles|costo|factura|recibo|kwh|consumo|energia|pico|demanda|kw|reactiv", words)
        )
        if supplied_periods or supplied_equipment or supplied_metric:
            resumed_from_clarification = True
            resumed_question = pending.original_question
            resumed_topic = pending.intended_topic
            if not periods and pending.partial_periods:
                periods = list(pending.partial_periods)
            if not equipment and pending.partial_equipment:
                equipment = list(pending.partial_equipment)
            if not area and pending.partial_area:
                area = pending.partial_area

    # Heredar períodos previos en seguimientos (clave para: Compara mayo y junio -> ¿Por qué cambió? -> ¿En qué equipo se ve?)
    if not periods:
        if (is_followup or resumed_from_clarification) and state.active_periods:
            periods = list(state.active_periods)
        elif is_followup and state.active_month:
            periods = [state.active_month]
    elif len(periods) == 1 and is_followup and state.active_month and periods[0] != state.active_month:
        if re.search(r"compar|frente\s*a|contra|respecto|cambi|diferencia|mas\s*o\s*menos", words):
            periods = list(dict.fromkeys([state.active_month, periods[0]]))

    # Heredar equipos cuando hay referencia deíctica o cambio de dominio sobre el mismo equipo
    # Ej.: Turno 1 (network): "¿De dónde se alimenta TD-A2?" -> Turno 2 (data): "¿Y cuánto consumió?"
    if not equipment and state.active_equipment and not is_equip:
        if (
            re.search(r"\b(?:ese\s*equipo|ese\s*tablero|ese\s*circuito|el\s*mismo|ahi|ese)\b", words)
            or (switched_domain and is_followup)
        ):
            equipment = list(state.active_equipment)

    if area is None and is_followup and not explicit_equipment and state.active_area:
        if re.search(r"\b(?:esa\s*area|ahi|lo\s*mismo)\b", words):
            area = state.active_area

    # Evitar que un tópico `network` contamine una pregunta de datos (y viceversa)
    if resumed_topic:
        inherited_topic: str | None = resumed_topic
    elif switched_domain:
        inherited_topic = "network" if current_domain == "network" else None
    elif is_plan_doc_followup:
        inherited_topic = "network"
    else:
        inherited_topic = state.last_topic

    primary_month = periods[-1] if periods else (state.active_month or selected_month)
    return ResolvedTurnContext(
        session_id=state.session_id,
        site_id=state.site_id,
        site_name=state.site_name or state.site_id,
        domain=current_domain,
        previous_domain=prev_domain,
        switched_domain=switched_domain,
        periods=periods,
        primary_month=primary_month,
        equipment=equipment,
        area=area,
        inherited_topic=inherited_topic,
        is_followup=is_followup or resumed_from_clarification,
        is_cause_followup=is_cause,
        is_equipment_followup=is_equip,
        is_plan_document_followup=is_plan_doc_followup,
        resumed_from_clarification=resumed_from_clarification,
        resumed_question=resumed_question,
        resumed_topic=resumed_topic,
    )


def build_clarification(
    missing_slot: ClarificationSlot,
    *,
    original_question: str,
    intended_topic: str,
    available_months: list[str] | None = None,
    partial_periods: list[str] | None = None,
    partial_equipment: list[str] | None = None,
    partial_area: str | None = None,
) -> PendingClarification:
    """Construye una solicitud de aclaración concreta y accionable cuando falta información."""
    months = sorted(dict.fromkeys(available_months or []))
    if missing_slot == "periods":
        if len(months) >= 2:
            m1, m2 = months[-2], months[-1]
            options = [
                {"label": f"Comparar {m1} y {m2}", "question": f"Compara {m1} y {m2}"},
                {"label": "Comparar mayo y junio", "question": "Compara mayo y junio"},
            ]
        else:
            options = [{"label": "Comparar mayo y junio", "question": "Compara mayo y junio"}]
        prompt = "¿Qué dos meses quieres comparar? Por ejemplo, puedes indicar «mayo y junio» o «julio y agosto»."
    elif missing_slot == "equipment":
        prompt = (
            "¿Sobre qué equipo, tablero o área quieres revisar el detalle? "
            "Por ejemplo: Chiller 1, Chiller 2, Iluminación Piso 2 (TD-A2) o Extractores (TF-VM)."
        )
        options = [
            {"label": "Chiller 2 (TG-TR2)", "question": "Muéstrame el detalle de Chiller 2"},
            {"label": "Iluminación Piso 2 (TD-A2)", "question": "Muéstrame el detalle de TD-A2"},
            {"label": "Extractores (TF-VM)", "question": "Muéstrame el detalle de TF-VM"},
        ]
    elif missing_slot == "site":
        prompt = "¿Para qué sede deseas hacer el análisis? Actualmente está activa la sede del panel."
        options = [{"label": "Usar sede activa", "question": original_question}]
    else:
        prompt = "¿Quieres comparar el costo facturado en soles, el consumo en kWh o el pico de demanda en kW?"
        options = [
            {"label": "Costo en soles", "question": "¿Qué mes tuvo el mayor costo facturado?"},
            {"label": "Consumo en kWh", "question": "¿Qué equipo medido consumió más energía?"},
            {"label": "Pico en kW", "question": "¿Qué equipo medido tuvo el mayor pico de demanda?"},
        ]
    return PendingClarification(
        missing_slot=missing_slot,
        original_question=original_question,
        intended_topic=intended_topic,
        partial_periods=list(partial_periods or []),
        partial_equipment=list(partial_equipment or []),
        partial_area=partial_area,
        prompt=prompt,
        options=options,
    )


def _default_store() -> ConversationMemoryStore:
    db_path = settings.STORAGE_DIR / "agent-memory.sqlite3"
    return ConversationMemoryStore(db_path=db_path, ttl_seconds=3600, max_turns=12)


memory_store = _default_store()