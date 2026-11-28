"use client";

import { useEffect, useRef, useState } from "react";
import {
  Check,
  CheckCheck,
  CheckCircle2,
  ChevronRight,
  Copy,
  Database,
  ExternalLink,
  MessageSquare,
  Send,
  SlidersHorizontal,
  Sparkles,
  Wrench,
  X,
} from "lucide-react";
import { formatPEN, streamAgentChat } from "@/lib/api";
import type { ToolTraceStep, WorkOrderResponse } from "@/lib/types";

interface LinearAgentDrawerProps {
  open: boolean;
  onClose: () => void;
  activeTab: "executive" | "field";
  onTabChange: (tab: "executive" | "field") => void;
  tc: number;
  selectedMonth: string;
  monthLabel: string;
  workOrder: WorkOrderResponse | null;
  onSelectWorkOrder: (targetId: string) => void;
  onNavigateSimulator: () => void;
}

const SUGGESTED_QUESTIONS = [
  "¿Por qué subió la factura vs abril?",
  "¿Qué consume en puertas cerradas (TD-A2)?",
  "¿Qué pasó con Chiller 1 y 2 en julio?",
  "¿Qué circuito genera la multa reactiva?",
];

interface ChatMsg {
  id: string;
  role: "user" | "assistant";
  text: string;
  mode?: string;
  model?: string;
  latencyMs?: number;
  suggestedId?: string;
  toolTrace?: ToolTraceStep[];
}

function renderInlineFormatting(text: string) {
  const parts = text.split(/(\*\*[^*]+\*\*|`[^`]+`|\*[^*\n]+\*|_[^_\n]+_)/g);
  return parts.map((part, idx) => {
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) {
      return (
        <strong key={idx} className="font-semibold text-zinc-950">
          {part.slice(2, -2)}
        </strong>
      );
    }
    if (part.startsWith("*") && part.endsWith("*") && part.length > 2) {
      return (
        <strong key={idx} className="font-semibold text-zinc-950">
          {part.slice(1, -1)}
        </strong>
      );
    }
    if (part.startsWith("_") && part.endsWith("_") && part.length > 2) {
      return (
        <em key={idx} className="italic text-zinc-600">
          {part.slice(1, -1)}
        </em>
      );
    }
    if (part.startsWith("`") && part.endsWith("`") && part.length > 2) {
      return (
        <code
          key={idx}
          className="rounded bg-zinc-100 px-1.5 py-0.5 font-mono text-[11px] font-medium text-[#0052CC]"
        >
          {part.slice(1, -1)}
        </code>
      );
    }
    return <span key={idx}>{part}</span>;
  });
}

function FormattedMessage({ text }: { text: string }) {
  const blocks = text.split(/\n{2,}/);
  return (
    <div className="space-y-2 text-[13px] leading-relaxed text-zinc-800">
      {blocks.map((block, bIdx) => {
        const lines = block.split("\n").filter((l) => l.trim().length > 0);
        const isList = lines.length > 0 && lines.every((l) => /^\s*[•\-*]\s+/.test(l));
        if (isList) {
          return (
            <ul key={bIdx} className="space-y-1.5 pl-1">
              {lines.map((line, lIdx) => (
                <li key={lIdx} className="flex items-start gap-2">
                  <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-[#0052CC]" />
                  <span>{renderInlineFormatting(line.replace(/^\s*[•\-*]\s+/, ""))}</span>
                </li>
              ))}
            </ul>
          );
        }
        return (
          <div key={bIdx} className="space-y-1.5">
            {lines.map((line, lIdx) => {
              if (/^#{1,4}\s+/.test(line)) {
                return (
                  <h4 key={lIdx} className="pt-0.5 text-xs font-semibold text-zinc-950">
                    {renderInlineFormatting(line.replace(/^#{1,4}\s+/, ""))}
                  </h4>
                );
              }
              if (/^\s*[•\-*]\s+/.test(line)) {
                return (
                  <div key={lIdx} className="flex items-start gap-2 pl-1">
                    <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-[#0052CC]" />
                    <span>{renderInlineFormatting(line.replace(/^\s*[•\-*]\s+/, ""))}</span>
                  </div>
                );
              }
              return <p key={lIdx}>{renderInlineFormatting(line)}</p>;
            })}
          </div>
        );
      })}
    </div>
  );
}

function LinearTraceDetails({
  trace,
  latencyMs,
}: {
  trace: ToolTraceStep[];
  latencyMs?: number;
}) {
  if (!trace.length) return null;
  return (
    <details className="group mt-2.5 rounded-lg border border-zinc-200 bg-zinc-50/80 text-[11px] text-zinc-700">
      <summary className="flex cursor-pointer list-none items-center justify-between gap-2 px-3 py-2 font-medium text-zinc-800 select-none">
        <span className="flex items-center gap-2">
          <Database className="h-3.5 w-3.5 text-[#0052CC]" />
          <span>
            Ejecución DuckDB · {trace.length} {trace.length === 1 ? "tool" : "tools"}
            {latencyMs ? ` · ${(latencyMs / 1000).toFixed(1)}s` : ""}
          </span>
        </span>
        <ChevronRight className="h-3.5 w-3.5 text-zinc-400 transition-transform group-open:rotate-90" />
      </summary>
      <ul className="space-y-1.5 border-t border-zinc-200 px-3 py-2">
        {trace.map((t, i) => (
          <li key={i} className="flex items-center justify-between gap-2 text-[11px]">
            <span className="flex min-w-0 items-center gap-1.5 truncate">
              <CheckCircle2 className="h-3 w-3 shrink-0 text-emerald-600" />
              <span className="truncate font-medium text-zinc-900">{t.agent}</span>
              <span className="text-zinc-400">→</span>
              <code className="truncate font-mono text-[10px] text-[#0052CC]">{t.tool}()</code>
            </span>
            <span className="shrink-0 font-mono text-[10px] text-zinc-500 tabular-nums">
              {t.duration_ms} ms
            </span>
          </li>
        ))}
      </ul>
    </details>
  );
}

export function LinearAgentDrawer({
  open,
  onClose,
  activeTab,
  onTabChange,
  tc,
  selectedMonth,
  monthLabel,
  workOrder,
  onSelectWorkOrder,
  onNavigateSimulator,
}: LinearAgentDrawerProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const latestMsgRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const [question, setQuestion] = useState("");
  const [loading, setLoading] = useState(false);
  const [copied, setCopied] = useState(false);
  const [messages, setMessages] = useState<ChatMsg[]>([
    {
      id: "welcome",
      role: "assistant",
      text: "Soy **Zeia Copilot** conectado en vivo a **DuckDB Gold** (`Gemini 3.5 Flash Lite`). Pregúntame en Soles qué disparó la factura, qué circuito desperdicia en madrugada o genera una orden para mantenimiento.",
      mode: "gemini",
      model: "gemini-3.5-flash-lite",
    },
  ]);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (open && !dialog.open) {
      dialog.showModal();
      setTimeout(() => {
        if (activeTab === "executive") inputRef.current?.focus();
      }, 40);
    } else if (!open && dialog.open) {
      dialog.close();
    }
  }, [open, activeTab]);

  useEffect(() => {
    latestMsgRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }, [messages.length]);

  async function handleAsk(q: string) {
    const clean = q.trim();
    if (!clean || loading) return;
    setQuestion("");
    const userMsgId = `u-${Date.now()}`;
    const botMsgId = `a-${Date.now()}`;
    setMessages((prev) => [
      ...prev,
      { id: userMsgId, role: "user", text: clean },
      {
        id: botMsgId,
        role: "assistant",
        text: "Consultando tablas DuckDB y validando cifras auditadas...",
        toolTrace: [],
      },
    ]);
    setLoading(true);

    let streamedText = "";
    const collectedTrace: ToolTraceStep[] = [];

    try {
      await streamAgentChat(
        { question: clean, tc, month: selectedMonth },
        {
          onTrace: (step) => {
            collectedTrace.push(step);
            setMessages((prev) =>
              prev.map((m) =>
                m.id === botMsgId ? { ...m, toolTrace: [...collectedTrace] } : m
              )
            );
          },
          onDelta: (delta) => {
            streamedText += delta;
            setMessages((prev) =>
              prev.map((m) => (m.id === botMsgId ? { ...m, text: streamedText } : m))
            );
          },
          onDone: (meta) => {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === botMsgId
                  ? {
                      ...m,
                      text: streamedText || m.text,
                      mode: meta.mode,
                      model: meta.model,
                      latencyMs: meta.latency_ms,
                      suggestedId: meta.suggested_work_order_id,
                      toolTrace: meta.tool_trace?.length ? meta.tool_trace : collectedTrace,
                    }
                  : m
              )
            );
          },
        }
      );
    } catch (err) {
      setMessages((prev) =>
        prev.map((m) =>
          m.id === botMsgId
            ? {
                ...m,
                text: `No se pudo consultar al agente: ${
                  err instanceof Error ? err.message : "error de red"
                }`,
              }
            : m
        )
      );
    } finally {
      setLoading(false);
    }
  }

  async function handleCopy() {
    if (!workOrder) return;
    await navigator.clipboard.writeText(workOrder.whatsapp_text);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  }

  const lastAssistant = [...messages].reverse().find((m) => m.role === "assistant");
  const liveGemini = lastAssistant?.mode === "gemini";

  return (
    <dialog
      ref={dialogRef}
      aria-label="Copiloto Agéntico Zeia"
      closedby="any"
      onClose={() => onClose()}
      className="linear-drawer bg-white p-0 text-zinc-950 shadow-2xl"
    >
      <div className="flex h-[100svh] flex-col bg-white">
        {/* Header estilo Linear */}
        <div className="shrink-0 border-b border-zinc-200 px-5 py-3.5">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <div className="flex h-6 w-6 items-center justify-center rounded-md bg-zinc-950 text-white">
                <Sparkles className="h-3.5 w-3.5 text-blue-400" />
              </div>
              <span className="text-sm font-semibold tracking-tight text-zinc-950">
                Zeia Copiloto
              </span>
              <span
                className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-medium ${
                  liveGemini
                    ? "border-emerald-200 bg-emerald-50 text-emerald-700"
                    : "border-zinc-200 bg-zinc-50 text-zinc-600"
                }`}
              >
                <span
                  className={`h-1.5 w-1.5 rounded-full ${
                    liveGemini ? "bg-emerald-600" : "bg-zinc-400"
                  }`}
                />
                {liveGemini ? "Gemini 3.5 Flash Lite · Live" : "Motor Gold"}
              </span>
            </div>

            <button
              type="button"
              onClick={onClose}
              aria-label="Cerrar copiloto"
              className="inline-flex h-7 items-center gap-1 rounded-md border border-zinc-200 px-2 text-[11px] font-medium text-zinc-500 transition hover:bg-zinc-50 hover:text-zinc-950"
            >
              <span>Esc</span>
              <X className="h-3.5 w-3.5" />
            </button>
          </div>

          <div className="mt-3 flex items-center justify-between gap-2">
            <div className="flex rounded-md border border-zinc-200 bg-zinc-50 p-0.5 text-xs">
              <button
                type="button"
                onClick={() => onTabChange("executive")}
                className={`inline-flex items-center gap-1.5 rounded px-2.5 py-1 text-xs font-medium transition ${
                  activeTab === "executive"
                    ? "bg-white text-zinc-950 shadow-2xs"
                    : "text-zinc-500 hover:text-zinc-950"
                }`}
              >
                <MessageSquare className="h-3 w-3" />
                <span>Agente IA</span>
              </button>
              <button
                type="button"
                onClick={() => onTabChange("field")}
                className={`inline-flex items-center gap-1.5 rounded px-2.5 py-1 text-xs font-medium transition ${
                  activeTab === "field"
                    ? "bg-white text-zinc-950 shadow-2xs"
                    : "text-zinc-500 hover:text-zinc-950"
                }`}
              >
                <Wrench className="h-3 w-3" />
                <span>Orden WhatsApp</span>
              </button>
            </div>

            <span className="font-mono text-[11px] text-zinc-500">
              {monthLabel} · TC {tc.toFixed(2)}
            </span>
          </div>
        </div>

        {activeTab === "executive" ? (
          <>
            {/* Hilo completo de altura flexible */}
            <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-5 py-4">
              {messages.map((m, idx) => {
                const isLast = idx === messages.length - 1;
                return (
                  <div
                    key={m.id}
                    ref={isLast ? latestMsgRef : undefined}
                    className={
                      m.role === "user"
                        ? "rounded-lg border border-zinc-200 bg-zinc-50 px-3.5 py-2.5 text-xs font-medium text-zinc-950"
                        : "border-b border-zinc-100 pb-4 last:border-b-0"
                    }
                  >
                    {m.role === "user" ? (
                      <div className="flex items-start gap-2">
                        <span className="mt-0.5 font-mono text-[10px] uppercase text-zinc-400">
                          Tú
                        </span>
                        <p className="text-xs leading-relaxed text-zinc-950">{m.text}</p>
                      </div>
                    ) : (
                      <div>
                        <FormattedMessage text={m.text} />

                        {m.toolTrace && m.toolTrace.length > 0 && (
                          <LinearTraceDetails trace={m.toolTrace} latencyMs={m.latencyMs} />
                        )}

                        {m.suggestedId && (
                          <div className="mt-3 flex flex-wrap items-center justify-between gap-2 pt-1">
                            <span className="font-mono text-[10px] text-zinc-400">
                              {m.mode === "gemini"
                                ? "Gemini 3.5 Flash Lite · Tool Calling"
                                : m.mode === "security_guardrail"
                                  ? "Guardrail Seguridad"
                                  : "Motor Determinístico Gold"}
                            </span>
                            <div className="flex items-center gap-1.5">
                              <button
                                type="button"
                                onClick={() => onNavigateSimulator()}
                                className="inline-flex items-center gap-1 rounded-md border border-zinc-200 bg-white px-2 py-1 text-[11px] font-medium text-zinc-700 hover:bg-zinc-50 hover:text-zinc-950"
                              >
                                <SlidersHorizontal className="h-3 w-3" />
                                <span>Simular</span>
                              </button>
                              <button
                                type="button"
                                onClick={() => onSelectWorkOrder(m.suggestedId!)}
                                className="inline-flex items-center gap-1 rounded-md bg-zinc-950 px-2.5 py-1 text-[11px] font-medium text-white hover:bg-zinc-800"
                              >
                                <Wrench className="h-3 w-3" />
                                <span>Orden WhatsApp →</span>
                              </button>
                            </div>
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>

            {/* Composer inferior estilo Linear */}
            <div className="shrink-0 border-t border-zinc-200 bg-zinc-50/70 px-5 py-3.5">
              <div className="mb-2.5 flex flex-wrap gap-1.5">
                {SUGGESTED_QUESTIONS.map((q) => (
                  <button
                    key={q}
                    type="button"
                    disabled={loading}
                    onClick={() => handleAsk(q)}
                    className="rounded-md border border-zinc-200 bg-white px-2 py-1 text-[10px] font-medium text-zinc-600 transition hover:border-zinc-400 hover:text-zinc-950 disabled:opacity-50"
                  >
                    {q}
                  </button>
                ))}
              </div>

              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  handleAsk(question);
                }}
                className="flex gap-2"
              >
                <input
                  ref={inputRef}
                  type="text"
                  value={question}
                  onChange={(e) => setQuestion(e.target.value)}
                  placeholder="Consulta cualquier circuito, fecha o recibo Kallpa..."
                  className="flex-1 rounded-md border border-zinc-200 bg-white px-3 py-2 text-xs text-zinc-950 placeholder:text-zinc-400 focus:border-[#0052CC] focus:outline-none"
                />
                <button
                  type="submit"
                  disabled={loading || !question.trim()}
                  className="inline-flex items-center gap-1.5 rounded-md bg-zinc-950 px-3.5 py-2 text-xs font-medium text-white transition hover:bg-zinc-800 disabled:opacity-50"
                >
                  <Send className="h-3.5 w-3.5" />
                  <span>{loading ? "..." : "Enviar"}</span>
                </button>
              </form>
            </div>
          </>
        ) : (
          <div className="flex min-h-0 flex-1 flex-col justify-between overflow-y-auto px-5 py-4">
            {workOrder ? (
              <div className="space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-zinc-200 bg-zinc-50 px-3.5 py-2.5 text-xs">
                  <div>
                    <p className="font-semibold text-zinc-950">{workOrder.friendly_name}</p>
                    <p className="text-[11px] text-zinc-500">
                      Tablero: <code className="font-mono text-[#0052CC]">{workOrder.dwg_code}</code>
                    </p>
                  </div>
                  <span className="rounded-md border border-emerald-200 bg-emerald-50 px-2 py-1 font-mono text-[11px] font-semibold text-emerald-800 tabular-nums">
                    +{formatPEN(workOrder.est_impact_pen)}/mes
                  </span>
                </div>

                <div className="rounded-lg border border-[#E2D9CE] bg-[#EFEAE2] p-3">
                  <div className="mb-2 flex items-center justify-between border-b border-black/10 pb-1.5 text-[11px] text-zinc-600">
                    <span className="font-semibold text-zinc-800">
                      Mantenimiento Salaverry · Despacho Técnico
                    </span>
                    <span className="font-mono text-[10px]">DWG</span>
                  </div>
                  <div className="max-w-[96%] rounded-lg rounded-tl-none bg-[#D9FDD3] px-3.5 py-2.5 text-xs leading-relaxed text-zinc-900 shadow-xs">
                    <pre className="whitespace-pre-wrap font-sans">{workOrder.whatsapp_text}</pre>
                    <div className="mt-1 flex items-center justify-end gap-1 text-[10px] text-zinc-500">
                      <span>Ahora</span>
                      <CheckCheck className="h-3.5 w-3.5 text-sky-600" />
                    </div>
                  </div>
                </div>
              </div>
            ) : (
              <div className="rounded-lg border border-dashed border-zinc-300 bg-zinc-50 p-6 text-center text-xs text-zinc-500">
                Selecciona cualquier alerta o tablero para redactar su orden técnica lista para WhatsApp.
              </div>
            )}

            {workOrder && (
              <div className="mt-4 grid grid-cols-2 gap-2 border-t border-zinc-200 pt-3">
                <button
                  type="button"
                  onClick={handleCopy}
                  className="inline-flex items-center justify-center gap-1.5 rounded-md border border-zinc-200 bg-white px-3 py-2 text-xs font-medium text-zinc-800 hover:bg-zinc-50"
                >
                  {copied ? (
                    <Check className="h-3.5 w-3.5 text-emerald-600" />
                  ) : (
                    <Copy className="h-3.5 w-3.5" />
                  )}
                  <span>{copied ? "Copiado" : "Copiar texto"}</span>
                </button>
                <a
                  href={`https://wa.me/?text=${encodeURIComponent(workOrder.whatsapp_text)}`}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center justify-center gap-1.5 rounded-md bg-[#16A34A] px-3 py-2 text-xs font-medium text-white hover:bg-[#15803D]"
                >
                  <ExternalLink className="h-3.5 w-3.5" />
                  <span>Abrir WhatsApp</span>
                </a>
              </div>
            )}
          </div>
        )}
      </div>
    </dialog>
  );
}
