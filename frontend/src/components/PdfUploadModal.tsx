"use client";

import { useEffect, useRef, useState } from "react";
import { CheckCircle2, FileUp, Loader2, Sparkles, X } from "lucide-react";
import { loadSeptemberDemo, uploadInvoicePdf } from "@/lib/api";
import type { DashboardPayload, PipelineStep } from "@/lib/types";

interface PdfUploadModalProps {
  open: boolean;
  tc: number;
  onClose: () => void;
  onSuccess: (dashboard: DashboardPayload, insight: string) => void;
}

const DEFAULT_STAGES: PipelineStep[] = [
  { stage: "Bronze", status: "pending", detail: "Extracción estructurada del PDF de Kallpa" },
  { stage: "Silver", status: "pending", detail: "Cruce con telemetría DuckDB (15-min)" },
  { stage: "Gold", status: "pending", detail: "Recálculo forense Mercado vs. Desperdicio + Forecast" },
  { stage: "Agente", status: "pending", detail: "Diagnóstico ejecutivo automático" },
];

export function PdfUploadModal({ open, tc, onClose, onSuccess }: PdfUploadModalProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);
  const [processing, setProcessing] = useState(false);
  const [steps, setSteps] = useState<PipelineStep[]>(DEFAULT_STAGES);
  const [error, setError] = useState<string | null>(null);
  const [insight, setInsight] = useState<string | null>(null);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (open && !dialog.open) {
      setSteps(DEFAULT_STAGES);
      setError(null);
      setInsight(null);
      dialog.showModal();
    } else if (!open && dialog.open) {
      dialog.close();
    }
  }, [open]);

  async function runStageAnimation(finalPromise: ReturnType<typeof uploadInvoicePdf>) {
    setProcessing(true);
    setError(null);
    setInsight(null);
    setSteps(DEFAULT_STAGES.map((s, i) => ({ ...s, status: i === 0 ? "running" : "pending" })));

    try {
      const res = await finalPromise;
      for (let i = 0; i < res.pipeline_steps.length; i++) {
        await new Promise((r) => setTimeout(r, 200));
        setSteps((prev) =>
          prev.map((s, idx) =>
            idx <= i ? { ...res.pipeline_steps[idx], status: "done" } : s
          )
        );
      }
      setInsight(res.agent_insight);
      onSuccess(res.dashboard, res.agent_insight);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Error al procesar el PDF");
    } finally {
      setProcessing(false);
    }
  }

  function handleFile(file: File) {
    runStageAnimation(uploadInvoicePdf(file, tc));
  }

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby="upload-modal-title"
      closedby="any"
      onClose={() => onClose()}
      className="fixed inset-0 m-auto max-h-[85vh] w-[min(92vw,580px)] overflow-y-auto rounded-xl border border-zinc-200 bg-white p-0 text-zinc-950 shadow-2xl"
    >
      <div className="border-b border-zinc-200 bg-white px-5 py-4 text-zinc-950">
        <div className="flex items-start justify-between gap-3">
          <div>
            <h1 id="upload-modal-title" className="text-sm font-semibold">
              Ingesta Automática de Recibo PDF (Medallón en Vivo)
            </h1>
            <p className="mt-0.5 text-xs text-zinc-500">
              Arrastra un recibo Kallpa para ejecutar Bronze → Silver → Gold → Agente al instante.
            </p>
          </div>
          <form method="dialog">
            <button
              type="submit"
              aria-label="Cerrar modal"
              className="rounded-md p-1 text-zinc-400 hover:bg-zinc-100 hover:text-zinc-950"
            >
              <X className="h-4 w-4" />
            </button>
          </form>
        </div>
      </div>

      <div className="p-5">
        {/* Zona Drag & Drop */}
        <div
          onDragOver={(e) => {
            e.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragging(false);
            const f = e.dataTransfer.files?.[0];
            if (f) handleFile(f);
          }}
          className={`flex flex-col items-center justify-center rounded-xl border-2 border-dashed p-5 text-center transition ${
            dragging
              ? "border-emerald-500 bg-emerald-50"
              : "border-slate-300 bg-slate-50"
          }`}
        >
          <FileUp className="h-7 w-7 text-emerald-600" />
          <p className="mt-1.5 text-xs font-medium text-slate-700">
            Arrastra aquí <code className="font-semibold text-emerald-700">SET 2026 - Kallpa (Salaverry).pdf</code>
          </p>
          <div className="mt-3 flex flex-wrap justify-center gap-2">
            <button
              type="button"
              disabled={processing}
              onClick={() => fileInputRef.current?.click()}
              className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-800 hover:bg-slate-100 disabled:opacity-50"
            >
              Seleccionar archivo PDF
            </button>
            <button
              type="button"
              disabled={processing}
              onClick={() => runStageAnimation(loadSeptemberDemo(tc))}
              className="inline-flex items-center gap-1.5 rounded-md bg-zinc-950 px-3 py-1.5 text-xs font-medium text-white hover:bg-zinc-800 disabled:opacity-50"
            >
              <Sparkles className="h-3.5 w-3.5 text-blue-400" />
              <span>Simular Subida Setiembre 2026 (Demo)</span>
            </button>
          </div>
          <input
            ref={fileInputRef}
            type="file"
            accept="application/pdf,.pdf"
            className="hidden"
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) handleFile(f);
            }}
          />
        </div>

        {/* Progreso Medallón compacto */}
        <div className="mt-4 space-y-1.5">
          {steps.map((s) => (
            <div
              key={s.stage}
              className="flex items-start gap-2.5 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-xs"
            >
              {s.status === "done" ? (
                <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" />
              ) : s.status === "running" ? (
                <Loader2 className="mt-0.5 h-4 w-4 shrink-0 animate-spin text-amber-600" />
              ) : (
                <span className="mt-1 h-2.5 w-2.5 shrink-0 rounded-full bg-slate-300" />
              )}
              <div className="leading-snug">
                <span className="font-semibold text-slate-900">{s.stage}:</span>{" "}
                <span className="text-slate-600">{s.detail}</span>
              </div>
            </div>
          ))}
        </div>

        {error && (
          <div className="mt-3 rounded-xl border border-rose-200 bg-rose-50 p-3 text-xs text-rose-800">
            {error}
          </div>
        )}

        {insight && (
          <div className="mt-4 flex items-center justify-end">
            <button
              type="button"
              onClick={onClose}
              className="rounded-md bg-zinc-950 px-4 py-2 text-xs font-medium text-white hover:bg-zinc-800"
            >
              Ver Dashboard Actualizado →
            </button>
          </div>
        )}
      </div>
    </dialog>
  );
}
