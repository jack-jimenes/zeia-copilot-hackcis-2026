"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowUpRight,
  Check,
  Headphones,
  Mic,
  RotateCcw,
  Send,
  Settings,
  Square,
  X,
} from "lucide-react";
import { fetchAgentSuggestions, streamAgentChat } from "@/lib/api";
import type { AgentGuide, AgentTurn, ToolTraceStep } from "@/lib/types";
import { useAgentVoice } from "@/lib/useAgentVoice";
import { ZeiaAvatar } from "./ZeiaLoading";

interface Props {
  onClose: () => void;
  onGuide: (guide: AgentGuide) => void;
  tc: number;
  siteId: string;
  siteName: string;
  selectedMonth: string;
  monthLabel: string;
  guiding: boolean;
}

interface PendingClarificationSummary {
  missing_slot: string;
  intended_topic: string;
  original_question: string;
}

interface AgentMemoryContext {
  session_id?: string;
  site_id?: string;
  site_name?: string;
  active_periods?: string[];
  active_month?: string | null;
  active_equipment?: string[];
  active_boards?: string[];
  active_area?: string | null;
  last_topic?: string | null;
  last_domain?: string | null;
  last_metric?: string | null;
  last_targets?: string[];
  pending_clarification?: PendingClarificationSummary | null;
}

type ExtendedAgentTurn = AgentTurn & {
  session_id?: string;
  memory?: AgentMemoryContext;
  mode?: string;
};

type Message = ExtendedAgentTurn & {
  id: number;
  role: "user" | "assistant";
  text: string;
  sources?: string[];
};

const PHASES = {
  off: "",
  listening: "Escuchando…",
  thinking: "Consultando las cifras…",
  speaking: "Zeia está respondiendo…",
};

const GEMINI_KEY_STORAGE = "zeia_gemini_api_key";
const SESSION_STORAGE_PREFIX = "zeia_agent_session_";

const SHORT_MONTHS = [
  "Ene", "Feb", "Mar", "Abr", "May", "Jun",
  "Jul", "Ago", "Sep", "Oct", "Nov", "Dic",
];

const EQUIPMENT_LABELS: Record<string, string> = {
  tg_tr2_hvac: "TG-TR2 (HVAC)",
  chiller_1: "Chiller 1",
  chiller_2: "Chiller 2",
  tf_umas_1: "UMAS 1",
  tf_umas_2: "UMAS 2",
  tf_bahs: "TF-BAHS",
  tf_bahp: "TF-BAHP",
  subtd_tf_aa1: "SUBTD HVAC",
  tf_vm: "TF-VM (Extractores)",
  tg_tr1_alum: "TG-TR1 (Alumbrado)",
  td_a1: "TD-A1 (Piso 1)",
  td_a2: "TD-A2 (Piso 2)",
  td_a3: "TD-A3 (Piso 3)",
  td_a4: "TD-A4 (Piso 4)",
  tge_tr1: "TGE-TR1 (Servicios)",
  td_fe: "TD-FE (Fuerza)",
  tta_red_normal: "TTA Red Normal",
  tta_red_emergencia: "Generador",
};

const QUICK_CHAIN_PROMPTS = [
  { label: "Compara mayo y junio", question: "Compara mayo y junio" },
  { label: "¿Por qué cambió?", question: "¿Por qué cambió?" },
  { label: "¿En qué equipo se ve?", question: "¿En qué equipo se ve?" },
  { label: "¿Qué esperamos para septiembre?", question: "¿Qué esperamos para septiembre?" },
];

function createSessionId(siteId: string): string {
  const randomPart =
    typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
      ? crypto.randomUUID().slice(0, 12)
      : Math.random().toString(36).slice(2, 14);
  return `web:${siteId || "salaverry"}:${randomPart}`;
}

function loadOrCreateSessionId(siteId: string): string {
  const key = `${SESSION_STORAGE_PREFIX}${siteId || "salaverry"}`;
  try {
    const stored = window.localStorage.getItem(key);
    if (stored && stored.trim()) return stored.trim();
    const created = createSessionId(siteId);
    window.localStorage.setItem(key, created);
    return created;
  } catch {
    return createSessionId(siteId);
  }
}

function formatPeriodChip(ym: string): string {
  const match = /^(\d{4})-(\d{2})$/.exec(ym);
  if (!match) return ym;
  const idx = Number(match[2]) - 1;
  if (idx < 0 || idx > 11) return ym;
  return `${SHORT_MONTHS[idx]} ${match[1]}`;
}

function formatEquipmentChip(code: string): string {
  return EQUIPMENT_LABELS[code] || code.toUpperCase();
}

function FormattedAnswer({ text }: { text: string }) {
  return text
    .split("\n")
    .filter(Boolean)
    .map((row, line) => (
      <p key={line}>
        {row.split(/(\*\*[^*]+\*\*)/g).map((part, index) =>
          part.startsWith("**") ? (
            <strong key={index}>{part.slice(2, -2)}</strong>
          ) : (
            part
          )
        )}
      </p>
    ));
}

export function LinearAgentDrawer({
  onClose,
  onGuide,
  tc,
  siteId,
  siteName,
  selectedMonth,
  monthLabel,
  guiding,
}: Props) {
  const [suggestions, setSuggestions] = useState<string[]>([]);
  const [suggestionAttempt, setSuggestionAttempt] = useState(0);
  const [suggestionStatus, setSuggestionStatus] = useState<
    "loading" | "ready" | "budget" | "unavailable"
  >("loading");
  const [question, setQuestion] = useState("");
  const [messages, setMessages] = useState<Message[]>([]);
  const [loading, setLoading] = useState(false);

  // Estado de configuración de GEMINI_API_KEY (botón de engranaje en encabezado)
  const [showSettings, setShowSettings] = useState(false);
  const [apiKeyInput, setApiKeyInput] = useState("");
  const [savedApiKey, setSavedApiKey] = useState("");
  const [apiKeySavedToast, setApiKeySavedToast] = useState(false);

  // Memoria conversacional y sesión estable por sede
  const [sessionId, setSessionId] = useState<string>(() =>
    createSessionId(siteId)
  );
  const [memoryContext, setMemoryContext] = useState<AgentMemoryContext | null>(
    null
  );

  const request = useRef<AbortController | null>(null);
  const context = useRef<ExtendedAgentTurn>({});
  const sequence = useRef(0);
  const input = useRef<HTMLInputElement>(null);
  const end = useRef<HTMLDivElement>(null);

  useEffect(() => {
    input.current?.focus();
    try {
      const storedKey = window.localStorage.getItem(GEMINI_KEY_STORAGE) ?? "";
      setSavedApiKey(storedKey);
      setApiKeyInput(storedKey);
    } catch {
      // localStorage no disponible
    }
    return () => request.current?.abort();
  }, []);

  // Sincronizar sesión y limpiar estado visual al cambiar de sede
  useEffect(() => {
    const nextSession = loadOrCreateSessionId(siteId);
    setSessionId(nextSession);
    setMemoryContext(null);
    context.current = {};
    setMessages([]);
  }, [siteId]);

  useEffect(() => {
    end.current?.scrollIntoView({ block: "nearest" });
  }, [messages, loading]);

  useEffect(() => {
    if (messages.length) return;
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      const suggestionParams = {
        tc,
        month: selectedMonth,
        site_id: siteId,
        ...(savedApiKey ? { gemini_api_key: savedApiKey } : {}),
      } as Parameters<typeof fetchAgentSuggestions>[0];

      fetchAgentSuggestions(suggestionParams, controller.signal)
        .then((result) => {
          if (controller.signal.aborted) return;
          setSuggestions(result.questions);
          setSuggestionStatus(
            result.questions.length
              ? "ready"
              : result.status === "budget"
                ? "budget"
                : "unavailable"
          );
        })
        .catch(() => {
          if (!controller.signal.aborted) setSuggestionStatus("unavailable");
        });
    }, 180);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [siteId, selectedMonth, tc, messages.length, suggestionAttempt, savedApiKey]);

  function saveApiKey() {
    const trimmed = apiKeyInput.trim();
    try {
      if (trimmed) {
        window.localStorage.setItem(GEMINI_KEY_STORAGE, trimmed);
      } else {
        window.localStorage.removeItem(GEMINI_KEY_STORAGE);
      }
    } catch {
      // Ignorar errores de cuota de almacenamiento
    }
    setSavedApiKey(trimmed);
    setApiKeySavedToast(true);
    window.setTimeout(() => setApiKeySavedToast(false), 1800);
  }

  function clearApiKey() {
    try {
      window.localStorage.removeItem(GEMINI_KEY_STORAGE);
    } catch {
      // Ignorar errores de cuota de almacenamiento
    }
    setApiKeyInput("");
    setSavedApiKey("");
    setApiKeySavedToast(false);
  }

  function resetConversation() {
    if (request.current) {
      request.current.abort();
      request.current = null;
    }
    const freshSession = createSessionId(siteId);
    try {
      window.localStorage.setItem(
        `${SESSION_STORAGE_PREFIX}${siteId || "salaverry"}`,
        freshSession
      );
    } catch {
      // Ignorar si no hay almacenamiento disponible
    }
    setSessionId(freshSession);
    setMemoryContext(null);
    context.current = {};
    setMessages([]);
    setLoading(false);
    input.current?.focus();
  }

  async function ask(value: string): Promise<string> {
    const clean = value.trim();
    if (clean.length < 2 || request.current) return "";
    const controller = new AbortController();
    request.current = controller;
    const id = ++sequence.current;
    setQuestion("");
    setLoading(true);
    setMessages((rows) => [...rows, { id, role: "user", text: clean }]);
    const traces: ToolTraceStep[] = [];
    let text = "";
    let turn: ExtendedAgentTurn = {};

    try {
      const chatPayload = {
        question: clean,
        tc,
        site_id: siteId,
        month: selectedMonth,
        session_id: sessionId,
        previous_topic: context.current.topic ?? undefined,
        previous_month: context.current.period ?? undefined,
        previous_targets:
          context.current.guide?.targets ??
          (context.current.guide ? [context.current.guide.kind] : undefined),
        ...(savedApiKey ? { gemini_api_key: savedApiKey } : {}),
      } as Parameters<typeof streamAgentChat>[0];

      await streamAgentChat(
        chatPayload,
        {
          onTrace(step) {
            traces.push(step);
          },
          onDelta(delta) {
            text += delta;
          },
          onDone(meta) {
            turn = meta as ExtendedAgentTurn;
          },
        },
        controller.signal
      );

      if (!text.trim()) throw new Error("La respuesta se interrumpió.");
      if (turn.topic) context.current = turn;
      if (turn.session_id && turn.session_id !== sessionId) {
        setSessionId(turn.session_id);
      }
      if (turn.memory) {
        setMemoryContext(turn.memory);
      }

      setMessages((rows) => [
        ...rows,
        {
          ...turn,
          id,
          role: "assistant",
          text,
          sources: [...new Set(traces.map((trace) => trace.source))],
        },
      ]);
      if (turn.guide?.navigate) onGuide(turn.guide);
      return [
        text,
        ...(turn.options ?? []).map((option) => option.question),
      ].join(" ");
    } catch (error) {
      if (!controller.signal.aborted) {
        setMessages((rows) => [
          ...rows,
          {
            id,
            role: "assistant",
            text:
              error instanceof Error
                ? error.message
                : "No pudimos completar la consulta.",
          },
        ]);
      }
      return "";
    } finally {
      request.current = null;
      if (!controller.signal.aborted) setLoading(false);
    }
  }

  const voice = useAgentVoice(ask);
  const inVoice = voice.phase !== "off";

  const activePeriods = useMemo(() => {
    const periods = memoryContext?.active_periods ?? [];
    if (periods.length) return periods.map(formatPeriodChip);
    if (memoryContext?.active_month) {
      return [formatPeriodChip(memoryContext.active_month)];
    }
    return monthLabel ? [monthLabel] : [];
  }, [memoryContext, monthLabel]);

  const activeEquipment = useMemo(() => {
    const eq = memoryContext?.active_equipment ?? [];
    return eq.slice(0, 3).map(formatEquipmentChip);
  }, [memoryContext]);

  const activeFollowups = useMemo(() => {
    const lastAssistant = [...messages]
      .reverse()
      .find((m) => m.role === "assistant");
    if (lastAssistant?.options?.length) return [];
    const topic = memoryContext?.last_topic;
    if (topic === "comparison") {
      return [QUICK_CHAIN_PROMPTS[1], QUICK_CHAIN_PROMPTS[2]];
    }
    if (topic === "cause_analysis") {
      return [QUICK_CHAIN_PROMPTS[2], QUICK_CHAIN_PROMPTS[3]];
    }
    if (topic === "equipment_attribution") {
      return [QUICK_CHAIN_PROMPTS[3]];
    }
    return [];
  }, [messages, memoryContext]);

  return (
    <aside
      className={"zeia-agent-panel" + (guiding ? " zeia-agent-guiding" : "")}
      aria-label="Preguntar a Zeia"
      onKeyDown={(event) => {
        if (event.key === "Escape" && !guiding) onClose();
      }}
    >
      <header className="zeia-agent-header">
        <div className="flex items-center gap-3">
          <span className="grid size-9 shrink-0 place-items-center overflow-hidden rounded-full bg-[#e5efde]">
            <ZeiaAvatar decorative />
          </span>
          <div>
            <small>{siteName}</small>
            <h2>Preguntar a Zeia</h2>
          </div>
        </div>
        <div className="flex items-center gap-1.5">
          {messages.length > 0 && (
            <button
              type="button"
              onClick={resetConversation}
              aria-label="Reiniciar conversación y memoria"
              title="Reiniciar contexto de conversación"
            >
              <RotateCcw size={17} />
            </button>
          )}
          <button
            type="button"
            onClick={() => setShowSettings((open) => !open)}
            aria-label="Configurar API Key de Gemini"
            aria-expanded={showSettings}
            title={
              savedApiKey
                ? "Gemini API Key guardada en este navegador"
                : "Configurar Gemini API Key"
            }
          >
            <Settings size={18} />
          </button>
          <button type="button" onClick={onClose} aria-label="Cerrar copiloto">
            <X size={20} />
          </button>
        </div>
      </header>

      {showSettings && (
        <section
          aria-label="Configuración de clave Gemini"
          className="border-b border-[#dde5df] bg-[#f6faf7] px-4 py-3 text-xs"
        >
          <div className="mb-1.5 flex items-center justify-between gap-2">
            <strong className="text-[#1f3b2e]">Clave Gemini (opcional)</strong>
            <span className="text-[#53675d]">
              {savedApiKey ? "Guardada en navegador" : "Modo motor local"}
            </span>
          </div>
          <div className="flex items-center gap-2">
            <input
              type="password"
              aria-label="GEMINI_API_KEY"
              value={apiKeyInput}
              onChange={(event) => setApiKeyInput(event.target.value)}
              placeholder="AIza… (se guarda solo en localStorage)"
              className="min-w-0 flex-1 rounded border border-[#cdd8d0] bg-white px-2.5 py-1.5 text-xs text-[#1a281f]"
            />
            <button
              type="button"
              className="approval-button"
              onClick={saveApiKey}
            >
              {apiKeySavedToast ? <Check size={14} /> : null}
              {apiKeySavedToast ? "Guardada" : "Guardar"}
            </button>
            {savedApiKey && (
              <button
                type="button"
                className="simple-link"
                onClick={clearApiKey}
              >
                Borrar
              </button>
            )}
          </div>
        </section>
      )}

      <div className="zeia-agent-controls">
        <small>{monthLabel || "Mes seleccionado"}</small>
        <button
          type="button"
          className="approval-button"
          onClick={() =>
            inVoice ? voice.stop() : voice.start(messages.length ? [] : suggestions)
          }
          disabled={loading && !inVoice}
        >
          {inVoice ? <Square size={16} /> : <Mic size={16} />}
          {inVoice ? "Terminar voz" : "Conversar con Zeia"}
        </button>
      </div>

      {/* Barra visible de contexto recordado (sede, períodos, equipos y aclaración pendiente) */}
      <div
        role="status"
        aria-label="Contexto recordado en la conversación"
        className="flex flex-wrap items-center gap-1.5 border-b border-[#e4ebe6] bg-[#fafcfa] px-4 py-2 text-[11.5px] text-[#3c5347]"
      >
        <span className="rounded-full border border-[#d6e3da] bg-white px-2 py-0.5 font-medium">
          Sede: {memoryContext?.site_name || siteName}
        </span>
        {activePeriods.length > 0 && (
          <span className="rounded-full border border-[#d6e3da] bg-white px-2 py-0.5">
            Período: {activePeriods.join(" vs ")}
          </span>
        )}
        {activeEquipment.length > 0 && (
          <span className="rounded-full border border-[#cfe0d5] bg-[#edf6f0] px-2 py-0.5 font-medium text-[#1d4d38]">
            Equipos: {activeEquipment.join(", ")}
          </span>
        )}
        {memoryContext?.pending_clarification && (
          <span className="rounded-full border border-[#ead9a6] bg-[#fdf7e3] px-2 py-0.5 font-medium text-[#755314]">
            Aclaración pendiente
          </span>
        )}
      </div>

      {inVoice && (
        <div className="zeia-agent-voice" role="status">
          <Headphones size={18} />
          <span>{PHASES[voice.phase]}</span>
          {voice.phase === "speaking" && (
            <button
              type="button"
              className="approval-button"
              onClick={voice.interrupt}
            >
              Interrumpir
            </button>
          )}
        </div>
      )}
      {voice.error && (
        <p className="zeia-agent-error" role="status">
          {voice.error}
        </p>
      )}

      <div
        className="zeia-agent-messages"
        role="log"
        aria-label="Conversación"
        aria-live="polite"
      >
        {!messages.length && (
          <p>
            Consulta qué cargos mueven el gasto de la sede, compara meses,
            pregunta por qué cambió o qué equipo conviene revisar.
          </p>
        )}
        {messages.map((message) => (
          <article
            className={"zeia-agent-message " + message.role}
            key={message.role + "-" + message.id}
          >
            {message.role === "user" ? (
              <p>{message.text}</p>
            ) : (
              <FormattedAnswer text={message.text} />
            )}
            {Boolean(message.sources?.length) && (
              <details>
                <summary>Ver respaldo</summary>
                {message.sources?.map((source) => (
                  <p key={source}>{source}</p>
                ))}
              </details>
            )}
            {message.guide && (
              <button
                type="button"
                className="approval-button"
                onClick={() => onGuide(message.guide!)}
              >
                {message.topic === "help"
                  ? "Iniciar recorrido"
                  : "Ver en el panel"}{" "}
                <ArrowUpRight size={15} />
              </button>
            )}
            {message.topic === "help" && !message.guide && (
              <button
                type="button"
                className="approval-button"
                disabled={loading}
                onClick={() =>
                  void ask(
                    "Guíame por el panel según las necesidades de esta sede."
                  )
                }
              >
                Iniciar recorrido <ArrowUpRight size={15} />
              </button>
            )}
            {message.options?.map((option) => (
              <button
                type="button"
                className="approval-button"
                disabled={loading}
                key={option.label}
                onClick={() => void ask(option.question)}
              >
                {option.label}
              </button>
            ))}
          </article>
        ))}

        {!loading && activeFollowups.length > 0 && (
          <div className="flex flex-wrap gap-1.5 pt-1">
            {activeFollowups.map((item) => (
              <button
                type="button"
                key={item.label}
                className="approval-button"
                disabled={loading}
                onClick={() => void ask(item.question)}
              >
                {item.label}
              </button>
            ))}
          </div>
        )}

        {loading && <p role="status">Consultando las cifras de la sede…</p>}
        <div ref={end} />
      </div>

      <footer className="zeia-agent-footer">
        {!inVoice && !messages.length && suggestions.length > 0 && (
          <div className="zeia-agent-suggestions">
            {suggestions.map((item) => (
              <button
                type="button"
                key={item}
                disabled={loading}
                onClick={() => void ask(item)}
              >
                {item}
              </button>
            ))}
          </div>
        )}
        {!inVoice && !messages.length && suggestionStatus === "loading" && (
          <p className="mb-2 text-sm" role="status">
            Preparando preguntas para este periodo…
          </p>
        )}
        {!inVoice && !messages.length && suggestionStatus === "budget" && (
          <div className="mb-2">
            <p className="mb-1.5 text-sm" role="status">
              Se alcanzó el límite diario de IA. Puedes usar el motor analítico
              local:
            </p>
            <div className="zeia-agent-suggestions">
              {QUICK_CHAIN_PROMPTS.slice(0, 2).map((item) => (
                <button
                  type="button"
                  key={item.label}
                  disabled={loading}
                  onClick={() => void ask(item.question)}
                >
                  {item.label}
                </button>
              ))}
            </div>
          </div>
        )}
        {!inVoice && !messages.length && suggestionStatus === "unavailable" && (
          <div className="mb-2 text-sm">
            <div className="zeia-agent-suggestions mb-1.5">
              {QUICK_CHAIN_PROMPTS.slice(0, 2).map((item) => (
                <button
                  type="button"
                  key={item.label}
                  disabled={loading}
                  onClick={() => void ask(item.question)}
                >
                  {item.label}
                </button>
              ))}
            </div>
            <button
              type="button"
              className="simple-link"
              onClick={() => {
                setSuggestionStatus("loading");
                setSuggestionAttempt((attempt) => attempt + 1);
              }}
            >
              Volver a generar preguntas
            </button>
          </div>
        )}
        <form
          onSubmit={(event) => {
            event.preventDefault();
            void ask(question);
          }}
        >
          <input
            ref={input}
            aria-label="Pregunta para Zeia"
            value={question}
            maxLength={500}
            onChange={(event) => setQuestion(event.target.value)}
            placeholder="Pregunta sobre el gasto de tu sede…"
          />
          <button
            type="submit"
            className="primary-action"
            disabled={question.trim().length < 2 || loading}
          >
            <Send size={16} /> Enviar
          </button>
        </form>
      </footer>
    </aside>
  );
}