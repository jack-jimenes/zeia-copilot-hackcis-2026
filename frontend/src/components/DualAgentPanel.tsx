"use client";

import { useEffect, useRef, useState } from "react";
import {
  Bot,
  Check,
  CheckCheck,
  Copy,
  ExternalLink,
  MessageSquare,
  Send,
  Wrench,
} from "lucide-react";
import { formatPEN } from "@/lib/api";
import type { ChatResponse, WorkOrderResponse } from "@/lib/types";

interface DualAgentPanelProps {
  activeTab: "executive" | "field";
  onTabChange: (tab: "executive" | "field") => void;
  onAskAgent: (question: string) => Promise<ChatResponse>;
  workOrder: WorkOrderResponse | null;
  onSelectWorkOrder: (targetId: string) => void;
}

const SUGGESTED_QUESTIONS = [
  "¿Por qué subió la factura vs abril y qué es recuperable?",
  "¿Qué luces o equipos consumen de madrugada a puertas cerradas?",
  "¿Qué causó los picos de Hora Punta en julio?",
  "¿Qué circuito genera la multa por energía reactiva?",
];

/** Renderizador seguro de negritas (**texto**), cursivas (_texto_) y código (`code`). */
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
    <div className="space-y-2">
      {blocks.map((block, bIdx) => {
        const lines = block.split("\n").filter((l) => l.trim().length > 0);
        const isList = lines.every((l) => /^\s*[•\-]\s+/.test(l));
        if (isList) {
          return (
            <ul key={bIdx} className="list-disc space-y-1 pl-4">
              {lines.map((line, lIdx) => (
                <li key={lIdx}>{renderInlineFormatting(line.replace(/^\s*[•\-]\s+/, ""))}</li>
              ))}
            </ul>
          );
        }
        return (
          <div key={bIdx} className="space-y-1">
            {lines.map((line, lIdx) => {
              if (/^#{1,4}\s+/.test(line)) {
                return (
                  <h4 key={lIdx} className="pt-1 text-xs font-bold text-slate-900">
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

export function DualAgentPanel({
  activeTab,
  onTabChange,
  onAskAgent,
  workOrder,
  onSelectWorkOrder,
}: DualAgentPanelProps) {
  const [question, setQuestion] = useState("");
  const [loading, setLoading] = useState(false);
  const [copied, setCopied] = useState(false);
  const chatScrollRef = useRef<HTMLDivElement>(null);
  const [messages, setMessages] = useState<
    Array<{ role: "user" | "assistant"; text: string; mode?: string; suggestedId?: string }>
  >([
    {
      role: "assistant",
      text: "Hola, soy **Zeia Copilot**. Pregúntame en lenguaje de negocio qué subió en tu recibo, qué circuitos desperdician energía de madrugada o dónde recortar picos en Hora Punta.",
      mode: "deterministic_gold",
    },
  ]);

  useEffect(() => {
    const el = chatScrollRef.current;
    if (el) {
      el.scrollTop = el.scrollHeight;
    }
  }, [messages, loading]);

  async function handleAsk(q: string) {
    const clean = q.trim();
    if (!clean || loading) return;
    setQuestion("");
    setMessages((prev) => [...prev, { role: "user", text: clean }]);
    setLoading(true);
    try {
      const res = await onAskAgent(clean);
      setMessages((prev) => [
        ...prev,
        {
          role: "assistant",
          text: res.answer,
          mode: res.mode,
          suggestedId: res.suggested_work_order_id,
        },
      ]);
    } catch (err) {
      setMessages((prev) => [
        ...prev,
        {
          role: "assistant",
          text: `No se pudo consultar al agente: ${err instanceof Error ? err.message : "error de red"}`,
        },
      ]);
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
    <section className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <Bot className="h-4 w-4 text-emerald-600" />
          <h2 className="text-sm font-semibold text-slate-900">
            Multi-Agente: Traductor Gerente ↔ Electricista
          </h2>
        </div>

        <div className="flex rounded-xl border border-slate-200 bg-slate-100 p-1 text-xs">
          <button
            type="button"
            onClick={() => onTabChange("executive")}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 font-medium transition ${
              activeTab === "executive"
                ? "bg-[#0B1F3A] text-white shadow-xs"
                : "text-slate-600 hover:text-slate-900"
            }`}
          >
            <MessageSquare className="h-3.5 w-3.5" />
            <span>Agente Ejecutivo (Gerente)</span>
          </button>
          <button
            type="button"
            onClick={() => onTabChange("field")}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 font-medium transition ${
              activeTab === "field"
                ? "bg-[#0B1F3A] text-white shadow-xs"
                : "text-slate-600 hover:text-slate-900"
            }`}
          >
            <Wrench className="h-3.5 w-3.5" />
            <span>Agente de Campo (WhatsApp)</span>
          </button>
        </div>
      </div>

      {activeTab === "executive" ? (
        <div className="mt-4 space-y-3">
          <div className="flex flex-wrap gap-2">
            {SUGGESTED_QUESTIONS.map((q) => (
              <button
                key={q}
                type="button"
                onClick={() => handleAsk(q)}
                className="rounded-full border border-slate-200 bg-slate-50 px-3 py-1 text-[11px] font-medium text-slate-700 transition hover:border-emerald-500 hover:bg-emerald-50 hover:text-emerald-800"
              >
                {q}
              </button>
            ))}
          </div>

          <div
            ref={chatScrollRef}
            className="max-h-80 space-y-2.5 overflow-y-auto rounded-xl border border-slate-200 bg-slate-50 p-3.5"
          >
            {messages.map((m, idx) => (
              <div
                key={idx}
                className={`rounded-xl p-3 text-xs leading-relaxed ${
                  m.role === "user"
                    ? "ml-auto max-w-[85%] bg-[#0B1F3A] text-white"
                    : "mr-auto max-w-[95%] border border-slate-200 bg-white text-slate-800 shadow-2xs"
                }`}
              >
                {m.role === "user" ? (
                  <p>{m.text}</p>
                ) : (
                  <FormattedMessage text={m.text} />
                )}
                {m.role === "assistant" && m.suggestedId && (
                  <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-2">
                    <span className="text-[10px] font-medium text-slate-500">
                      Motor: {m.mode === "gemini" ? "Gemini API" : "Motor Determinístico Gold"}
                    </span>
                    <button
                      type="button"
                      onClick={() => onSelectWorkOrder(m.suggestedId!)}
                      className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-emerald-700"
                    >
                      <Wrench className="h-3 w-3" />
                      <span>Traducir a Orden WhatsApp →</span>
                    </button>
                  </div>
                )}
              </div>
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
              type="text"
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              placeholder="Ej: ¿Cuánto ahorraría si evito que los dos chillers arranquen juntos?"
              className="flex-1 rounded-xl border border-slate-300 bg-white px-3.5 py-2 text-xs text-slate-900 placeholder:text-slate-400 focus:border-emerald-600 focus:outline-none"
            />
            <button
              type="submit"
              disabled={loading}
              className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-600 px-4 py-2 text-xs font-semibold text-white transition hover:bg-emerald-700 disabled:opacity-50"
            >
              <Send className="h-3.5 w-3.5" />
              <span>{loading ? "Analizando..." : "Consultar"}</span>
            </button>
          </form>
        </div>
      ) : (
        <div className="mt-4">
          {workOrder ? (
            <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <span className="rounded-full bg-emerald-100 px-2.5 py-0.5 text-[10px] font-semibold text-emerald-800">
                    ORDEN TÉCNICA LISTA PARA CAMPO · {workOrder.category}
                  </span>
                  <h3 className="mt-1 text-sm font-semibold text-slate-900">
                    {workOrder.friendly_name} ({workOrder.dwg_code})
                  </h3>
                  <p className="text-xs text-slate-600">
                    {workOrder.tablero} · Ventana: {workOrder.time_window} · Impacto:{" "}
                    <strong className="text-emerald-700 tabular-nums">
                      {formatPEN(workOrder.est_impact_pen)}/mes
                    </strong>
                  </p>
                </div>

                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={handleCopy}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-800 hover:border-emerald-600"
                  >
                    {copied ? (
                      <>
                        <Check className="h-3.5 w-3.5 text-emerald-600" />
                        <span>Copiado</span>
                      </>
                    ) : (
                      <>
                        <Copy className="h-3.5 w-3.5" />
                        <span>Copiar Mensaje</span>
                      </>
                    )}
                  </button>
                  <a
                    href={workOrder.whatsapp_url}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1.5 rounded-lg bg-[#25D366] px-3 py-1.5 text-xs font-semibold text-slate-950 hover:bg-[#20bd5a]"
                  >
                    <span>Enviar por WhatsApp</span>
                    <ExternalLink className="h-3.5 w-3.5" />
                  </a>
                </div>
              </div>

              {/* Burbuja visual estilo WhatsApp real */}
              <div className="mt-3 rounded-xl border border-[#d6cfc4] bg-[#EFEAE2] p-4">
                <div className="ml-auto max-w-2xl rounded-xl rounded-tr-none bg-[#D9FDD3] px-3.5 py-2.5 text-xs leading-relaxed text-slate-900 shadow-xs">
                  <FormattedMessage text={workOrder.whatsapp_text} />
                  <div className="mt-1 flex items-center justify-end gap-1 text-[10px] text-slate-500">
                    <span>Ahora</span>
                    <CheckCheck className="h-3.5 w-3.5 text-sky-600" />
                  </div>
                </div>
              </div>
            </div>
          ) : (
            <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50 p-6 text-center text-xs text-slate-500">
              Haz clic en <strong className="text-slate-700">Orden WhatsApp →</strong> en cualquier
              alerta o circuito para generar la orden técnica lista para tu electricista.
            </div>
          )}
        </div>
      )}
    </section>
  );
}
