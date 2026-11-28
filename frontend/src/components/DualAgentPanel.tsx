"use client";

import { useEffect, useRef, useState } from "react";
import {
  Bot,
  Check,
  CheckCheck,
  ChevronDown,
  ChevronUp,
  Copy,
  Database,
  ExternalLink,
  MessageSquare,
  Send,
  Wrench,
} from "lucide-react";
import { formatPEN, streamAgentChat } from "@/lib/api";
import type { ToolTraceStep, WorkOrderResponse } from "@/lib/types";

interface DualAgentPanelProps {
  activeTab: "executive" | "field";
  onTabChange: (tab: "executive" | "field") => void;
  tc: number;
  selectedMonth: string;
  workOrder: WorkOrderResponse | null;
  onSelectWorkOrder: (targetId: string) => void;
}

const SUGGESTED_QUESTIONS = [
  "¿Por qué subió la factura vs abril?",
  "¿Qué consume en puertas cerradas (TD-A2)?",
  "¿Qué pasó con Chiller 1 y 2 en julio?",
  "¿Qué circuito genera la multa reactiva?",
];

interface ChatMsg {
  role: "user" | "assistant";
  text: string;
  mode?: string;
  latencyMs?: number;
  suggestedId?: string;
  toolTrace?: ToolTraceStep[];
}

function renderInlineFormatting(text: string) {
  const parts = text.split(/(\*\*[^*]+\*\*|`[^`]+`|\*[^*\n]+\*|_[^_\n]+_)/g);
  return parts.map((part, idx) => {
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) {
      return (
        <strong key={idx} className="font-semibold text-slate-950">
          {part.slice(2, -2)}
        </strong>
      );
    }
    if (part.startsWith("*") && part.endsWith("*") && part.length > 2) {
      return (
        <strong key={idx} className="font-semibold text-slate-950">
          {part.slice(1, -1)}
        </strong>
      );
    }
    if (part.startsWith("_") && part.endsWith("_") && part.length > 2) {
      return (
        <em key={idx} className="italic text-slate-600">
          {part.slice(1, -1)}
        </em>
      );
    }
    if (part.startsWith("`") && part.endsWith("`") && part.length > 2) {
      return (
        <code
          key={idx}
          className="rounded bg-slate-200/80 px-1 py-0.5 font-mono text-[11px] font-medium text-blue-900"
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
    <div className="space-y-1.5">
      {blocks.map((block, bIdx) => {
        const lines = block.split("\n").filter((l) => l.trim().length > 0);
        const isList = lines.every((l) => /^\s*[•\-*]\s+/.test(l));
        if (isList) {
          return (
            <ul key={bIdx} className="list-disc space-y-1 pl-4">
              {lines.map((line, lIdx) => (
                <li key={lIdx}>{renderInlineFormatting(line.replace(/^\s*[•\-*]\s+/, ""))}</li>
              ))}
            </ul>
          );
        }
        return (
          <div key={bIdx} className="space-y-1">
            {lines.map((line, lIdx) => {
              if (/^#{1,4}\s+/.test(line)) {
                return (
                  <h4 key={lIdx} className="pt-0.5 text-xs font-bold text-slate-900">
                    {renderInlineFormatting(line.replace(/^#{1,4}\s+/, ""))}
                  </h4>
                );
              }
              const cleaned = line.replace(/^\s*[•\-*]\s+/, "");
              if (/^\s*[•\-*]\s+/.test(line)) {
                return (
                  <div key={lIdx} className="flex gap-1.5 pl-1">
                    <span className="text-emerald-600">•</span>
                    <span>{renderInlineFormatting(cleaned)}</span>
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

function ToolTraceBadge({ trace, latencyMs }: { trace: ToolTraceStep[]; latencyMs?: number }) {
  const [expanded, setExpanded] = useState(false);
  if (!trace.length) return null;
  return (
    <div className="mt-2 rounded-lg border border-blue-200/80 bg-blue-50/70 px-2.5 py-1.5 text-[10px] text-blue-950">
      <button
        type="button"
        onClick={() => setExpanded((v) => !v)}
        className="flex w-full items-center justify-between gap-2 font-semibold"
      >
        <span className="flex items-center gap-1.5">
          <Database className="h-3 w-3 text-blue-700" />
          <span>
            Trazabilidad DuckDB ({trace.length} {trace.length === 1 ? "tool" : "tools"}
            {latencyMs ? ` · ${(latencyMs / 1000).toFixed(1)}s` : ""})
          </span>
        </span>
        {expanded ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
      </button>
      {expanded && (
        <ul className="mt-1.5 space-y-1 border-t border-blue-200/70 pt-1.5">
          {trace.map((t, i) => (
            <li key={i} className="flex flex-wrap items-center justify-between gap-1 text-[10px]">
              <span>
                <strong>{t.agent}</strong> → <code>{t.tool}()</code>
              </span>
              <span className="text-blue-700 tabular-nums">
                {t.duration_ms} ms · {t.source}
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function DualAgentPanel({
  activeTab,
  onTabChange,
  tc,
  selectedMonth,
  workOrder,
  onSelectWorkOrder,
}: DualAgentPanelProps) {
  const [question, setQuestion] = useState("");
  const [loading, setLoading] = useState(false);
  const [copied, setCopied] = useState(false);
  const chatScrollRef = useRef<HTMLDivElement>(null);
  const [messages, setMessages] = useState<ChatMsg[]>([
    {
      role: "assistant",
      text: "Soy **Zeia Copilot** con acceso directo a **DuckDB Gold**. Pregúntame en Soles qué subió en la factura, qué equipo consume de madrugada o dispara una orden WhatsApp.",
      mode: "gemini",
    },
  ]);

  useEffect(() => {
    const el = chatScrollRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [messages, loading]);

  async function handleAsk(q: string) {
    const clean = q.trim();
    if (!clean || loading) return;
    setQuestion("");
    setMessages((prev) => [
      ...prev,
      { role: "user", text: clean },
      { role: "assistant", text: "Consultando herramientas DuckDB...", toolTrace: [] },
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
            setMessages((prev) => {
              const copy = [...prev];
              copy[copy.length - 1] = {
                ...copy[copy.length - 1],
                toolTrace: [...collectedTrace],
              };
              return copy;
            });
          },
          onDelta: (delta) => {
            streamedText += delta;
            setMessages((prev) => {
              const copy = [...prev];
              copy[copy.length - 1] = {
                ...copy[copy.length - 1],
                text: streamedText,
              };
              return copy;
            });
          },
          onDone: (meta) => {
            setMessages((prev) => {
              const copy = [...prev];
              copy[copy.length - 1] = {
                ...copy[copy.length - 1],
                text: streamedText || copy[copy.length - 1].text,
                mode: meta.mode,
                latencyMs: meta.latency_ms,
                suggestedId: meta.suggested_work_order_id,
                toolTrace: meta.tool_trace?.length ? meta.tool_trace : collectedTrace,
              };
              return copy;
            });
          },
        }
      );
    } catch (err) {
      setMessages((prev) => {
        const copy = [...prev];
        copy[copy.length - 1] = {
          role: "assistant",
          text: `No se pudo consultar al agente: ${err instanceof Error ? err.message : "error de red"}`,
        };
        return copy;
      });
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

  return (
    <section className="flex h-full flex-col justify-between rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
      <div>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Bot className="h-4 w-4 text-emerald-600" />
            <h2 className="text-sm font-semibold text-slate-900">
              Copiloto Agéntico (Gerente ↔ Campo)
            </h2>
          </div>

          <div className="flex rounded-xl border border-slate-200 bg-slate-100 p-0.5 text-[11px]">
            <button
              type="button"
              onClick={() => onTabChange("executive")}
              className={`inline-flex items-center gap-1 rounded-lg px-2.5 py-1 font-medium transition ${
                activeTab === "executive"
                  ? "bg-[#0B1F3A] text-white shadow-xs"
                  : "text-slate-600 hover:text-slate-900"
              }`}
            >
              <MessageSquare className="h-3 w-3" />
              <span>Ejecutivo</span>
            </button>
            <button
              type="button"
              onClick={() => onTabChange("field")}
              className={`inline-flex items-center gap-1 rounded-lg px-2.5 py-1 font-medium transition ${
                activeTab === "field"
                  ? "bg-[#0B1F3A] text-white shadow-xs"
                  : "text-slate-600 hover:text-slate-900"
              }`}
            >
              <Wrench className="h-3 w-3" />
              <span>WhatsApp</span>
            </button>
          </div>
        </div>

        {activeTab === "executive" ? (
          <div className="mt-3 space-y-2.5">
            <div className="flex flex-wrap gap-1.5">
              {SUGGESTED_QUESTIONS.map((q) => (
                <button
                  key={q}
                  type="button"
                  onClick={() => handleAsk(q)}
                  className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-[10px] font-medium text-slate-700 transition hover:border-emerald-500 hover:bg-emerald-50 hover:text-emerald-800"
                >
                  {q}
                </button>
              ))}
            </div>

            <div
              ref={chatScrollRef}
              className="h-[245px] space-y-2.5 overflow-y-auto rounded-xl border border-slate-200 bg-slate-50 p-3"
            >
              {messages.map((m, idx) => (
                <div
                  key={idx}
                  className={`rounded-xl p-2.5 text-xs leading-relaxed ${
                    m.role === "user"
                      ? "ml-auto max-w-[85%] bg-[#0B1F3A] text-white"
                      : "mr-auto max-w-[96%] border border-slate-200 bg-white text-slate-800 shadow-2xs"
                  }`}
                >
                  {m.role === "user" ? <p>{m.text}</p> : <FormattedMessage text={m.text} />}
                  {m.role === "assistant" && m.toolTrace && m.toolTrace.length > 0 && (
                    <ToolTraceBadge trace={m.toolTrace} latencyMs={m.latencyMs} />
                  )}
                  {m.role === "assistant" && m.suggestedId && (
                    <div className="mt-2 flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-1.5">
                      <span className="text-[10px] font-medium text-slate-500">
                        {m.mode === "gemini"
                          ? "Motor: Gemini + Tool Calling"
                          : m.mode === "security_guardrail"
                            ? "Guardrail Seguridad"
                            : "Motor Determinístico Gold"}
                      </span>
                      <button
                        type="button"
                        onClick={() => onSelectWorkOrder(m.suggestedId!)}
                        className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-2 py-1 text-[10px] font-semibold text-white hover:bg-emerald-700"
                      >
                        <Wrench className="h-3 w-3" />
                        <span>Orden WhatsApp →</span>
                      </button>
                    </div>
                  )}
                </div>
              ))}
            </div>
          </div>
        ) : (
          <div className="mt-3">
            {workOrder ? (
              <div className="space-y-2.5 rounded-xl border border-slate-200 bg-slate-50 p-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-semibold text-emerald-800">
                      ORDEN TÉCNICA · {workOrder.dwg_code}
                    </span>
                    <h3 className="mt-1 text-xs font-semibold text-slate-900">
                      {workOrder.friendly_name}
                    </h3>
                    <p className="text-[11px] text-slate-600">
                      Impacto:{" "}
                      <strong className="text-emerald-700 tabular-nums">
                        {formatPEN(workOrder.est_impact_pen)}
                      </strong>
                    </p>
                  </div>
                  <div className="flex items-center gap-1.5">
                    <button
                      type="button"
                      onClick={handleCopy}
                      className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-[11px] font-medium text-slate-800 hover:border-emerald-600"
                    >
                      {copied ? (
                        <>
                          <Check className="h-3 w-3 text-emerald-600" />
                          <span>Copiado</span>
                        </>
                      ) : (
                        <>
                          <Copy className="h-3 w-3" />
                          <span>Copiar</span>
                        </>
                      )}
                    </button>
                    <a
                      href={workOrder.whatsapp_url}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-1 rounded-lg bg-[#25D366] px-2.5 py-1 text-[11px] font-semibold text-slate-950 hover:bg-[#20bd5a]"
                    >
                      <span>WhatsApp</span>
                      <ExternalLink className="h-3 w-3" />
                    </a>
                  </div>
                </div>

                <div className="max-h-[225px] overflow-y-auto rounded-xl border border-[#d6cfc4] bg-[#EFEAE2] p-3">
                  <div className="ml-auto rounded-xl rounded-tr-none bg-[#D9FDD3] px-3 py-2 text-[11px] leading-relaxed text-slate-900 shadow-xs">
                    <FormattedMessage text={workOrder.whatsapp_text} />
                    <div className="mt-1 flex items-center justify-end gap-1 text-[10px] text-slate-500">
                      <span>Ahora</span>
                      <CheckCheck className="h-3.5 w-3.5 text-sky-600" />
                    </div>
                  </div>
                </div>
              </div>
            ) : (
              <div className="flex h-[280px] items-center justify-center rounded-xl border border-dashed border-slate-300 bg-slate-50 p-5 text-center text-xs text-slate-500">
                Haz clic en <strong className="mx-1 text-slate-700">Orden WhatsApp →</strong> en
                cualquier alerta o respuesta para despachar al electricista.
              </div>
            )}
          </div>
        )}
      </div>

      {activeTab === "executive" && (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            handleAsk(question);
          }}
          className="mt-3 flex gap-2"
        >
          <input
            type="text"
            maxLength={500}
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder="Consulta cualquier tablero, fecha o escenario..."
            className="flex-1 rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs text-slate-900 placeholder:text-slate-400 focus:border-emerald-600 focus:outline-none"
          />
          <button
            type="submit"
            disabled={loading}
            className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-600 px-3.5 py-2 text-xs font-semibold text-white transition hover:bg-emerald-700 disabled:opacity-50"
          >
            <Send className="h-3.5 w-3.5" />
            <span>{loading ? "..." : "Enviar"}</span>
          </button>
        </form>
      )}
    </section>
  );
}
