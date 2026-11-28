"use client";

import { useState } from "react";
import { Bot, Check, Copy, ExternalLink, MessageSquare, Send, Wrench } from "lucide-react";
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
  const [messages, setMessages] = useState<
    Array<{ role: "user" | "assistant"; text: string; mode?: string; suggestedId?: string }>
  >([
    {
      role: "assistant",
      text: "Hola, soy Zeia Copilot. Pregúntame en lenguaje de negocio qué subió en tu recibo, qué circuitos desperdician energía de madrugada o dónde recortar picos en Hora Punta.",
      mode: "deterministic_gold",
    },
  ]);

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
    <section className="rounded-2xl border border-slate-800 bg-slate-900/75 p-4 sm:p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <Bot className="h-4 w-4 text-emerald-400" />
          <h2 className="text-sm font-semibold text-white">
            Multi-Agente: Traductor Gerente ↔ Electricista
          </h2>
        </div>

        <div className="flex rounded-xl border border-slate-800 bg-slate-950 p-1 text-xs">
          <button
            type="button"
            onClick={() => onTabChange("executive")}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 font-medium transition ${
              activeTab === "executive"
                ? "bg-emerald-500 text-slate-950"
                : "text-slate-300 hover:text-white"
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
                ? "bg-emerald-500 text-slate-950"
                : "text-slate-300 hover:text-white"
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
                className="rounded-full border border-slate-700 bg-slate-950 px-3 py-1 text-[11px] text-slate-300 transition hover:border-emerald-500/60 hover:text-emerald-300"
              >
                {q}
              </button>
            ))}
          </div>

          <div className="max-h-64 space-y-2.5 overflow-y-auto rounded-xl border border-slate-800 bg-slate-950/70 p-3">
            {messages.map((m, idx) => (
              <div
                key={idx}
                className={`rounded-xl p-3 text-xs leading-relaxed ${
                  m.role === "user"
                    ? "ml-auto max-w-[85%] bg-emerald-500/15 text-emerald-100 ring-1 ring-emerald-500/30"
                    : "mr-auto max-w-[95%] bg-slate-900 text-slate-200 ring-1 ring-slate-800"
                }`}
              >
                <div className="whitespace-pre-line">{m.text}</div>
                {m.role === "assistant" && m.suggestedId && (
                  <div className="mt-2 flex flex-wrap items-center justify-between gap-2 border-t border-slate-800 pt-2">
                    <span className="text-[10px] text-slate-400">
                      Motor: {m.mode === "gemini" ? "Gemini API" : "Motor Determinístico Gold"}
                    </span>
                    <button
                      type="button"
                      onClick={() => onSelectWorkOrder(m.suggestedId!)}
                      className="inline-flex items-center gap-1 rounded-lg bg-emerald-500 px-2.5 py-1 text-[11px] font-semibold text-slate-950 hover:bg-emerald-400"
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
              className="flex-1 rounded-xl border border-slate-800 bg-slate-950 px-3.5 py-2 text-xs text-white placeholder:text-slate-500 focus:border-emerald-500 focus:outline-none"
            />
            <button
              type="submit"
              disabled={loading}
              className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-500 px-4 py-2 text-xs font-semibold text-slate-950 transition hover:bg-emerald-400 disabled:opacity-50"
            >
              <Send className="h-3.5 w-3.5" />
              <span>{loading ? "Analizando..." : "Consultar"}</span>
            </button>
          </form>
        </div>
      ) : (
        <div className="mt-4">
          {workOrder ? (
            <div className="rounded-xl border border-emerald-500/30 bg-slate-950/90 p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <span className="rounded-full bg-emerald-500/15 px-2 py-0.5 text-[10px] font-semibold text-emerald-300">
                    ORDEN TÉCNICA LISTA PARA CAMPO · {workOrder.category}
                  </span>
                  <h3 className="mt-1 text-sm font-semibold text-white">
                    {workOrder.friendly_name} ({workOrder.dwg_code})
                  </h3>
                  <p className="text-xs text-slate-400">
                    {workOrder.tablero} · Ventana: {workOrder.time_window} · Impacto:{" "}
                    <strong className="text-emerald-300">
                      {formatPEN(workOrder.est_impact_pen)}/mes
                    </strong>
                  </p>
                </div>

                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={handleCopy}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-medium text-white hover:border-emerald-500"
                  >
                    {copied ? (
                      <>
                        <Check className="h-3.5 w-3.5 text-emerald-400" />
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
                    className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-500 px-3 py-1.5 text-xs font-semibold text-slate-950 hover:bg-emerald-400"
                  >
                    <span>Enviar por WhatsApp</span>
                    <ExternalLink className="h-3.5 w-3.5" />
                  </a>
                </div>
              </div>

              <pre className="mt-3 whitespace-pre-wrap rounded-lg border border-slate-800 bg-slate-900/90 p-3 font-mono text-[11px] leading-relaxed text-slate-200">
                {workOrder.whatsapp_text}
              </pre>
            </div>
          ) : (
            <div className="rounded-xl border border-dashed border-slate-800 p-6 text-center text-xs text-slate-400">
              Haz clic en <strong>Orden WhatsApp →</strong> en cualquier alerta o circuito para
              generar la orden técnica lista para tu electricista.
            </div>
          )}
        </div>
      )}
    </section>
  );
}
