"use client";

import { useEffect, useRef, useState } from "react";
import { Building2, CheckCircle2, FileUp, Loader2, Sparkles, X } from "lucide-react";
import { loadSeptemberDemo, postOnboardSite, uploadInvoicePdf } from "@/lib/api";
import type { DashboardPayload, PipelineStep } from "@/lib/types";

interface PdfUploadModalProps {
  open: boolean;
  demoToolsEnabled: boolean;
  defaultTab?: "monthly" | "onboard";
  tc: number;
  onClose: () => void;
  onSuccess: (dashboard: DashboardPayload, insight: string) => void;
  onOnboardSuccess: (siteId: string, message: string) => void;
}

const DEFAULT_STAGES: PipelineStep[] = [
  { stage: "Lectura de recibo", status: "pending", detail: "Extracción de montos, periodos y suministro" },
  { stage: "Cruce por zonas", status: "pending", detail: "Desagregación proporcional por áreas de tienda" },
  { stage: "Cálculo de ahorro", status: "pending", detail: "Proyección a 30 días e identificación de mejoras" },
  { stage: "Diagnóstico listo", status: "pending", detail: "Resumen ejecutivo disponible para gerencia" },
];

export function PdfUploadModal({
  open,
  demoToolsEnabled,
  defaultTab = "monthly",
  tc,
  onClose,
  onSuccess,
  onOnboardSuccess,
}: PdfUploadModalProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [tab, setTab] = useState<"monthly" | "onboard">(defaultTab);
  const [dragging, setDragging] = useState(false);
  const [processing, setProcessing] = useState(false);
  const [steps, setSteps] = useState<PipelineStep[]>(DEFAULT_STAGES);
  const [error, setError] = useState<string | null>(null);
  const [insight, setInsight] = useState<string | null>(null);

  // Estado formulario "+ Nueva sede"
  const [siteName, setSiteName] = useState("");
  const [archetype, setArchetype] = useState("mediano");
  const [billFile, setBillFile] = useState<File | null>(null);
  const [planFile, setPlanFile] = useState<File | null>(null);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (open && !dialog.open) {
      setTab(defaultTab);
      setSteps(DEFAULT_STAGES);
      setError(null);
      setInsight(null);
      dialog.showModal();
    } else if (!open && dialog.open) {
      dialog.close();
    }
  }, [open, defaultTab]);

  async function runStageAnimation(finalPromise: ReturnType<typeof uploadInvoicePdf>) {
    setProcessing(true);
    setError(null);
    setInsight(null);
    setSteps(DEFAULT_STAGES.map((s, i) => ({ ...s, status: i === 0 ? "running" : "pending" })));

    try {
      const res = await finalPromise;
      for (let i = 0; i < res.pipeline_steps.length; i++) {
        await new Promise((r) => setTimeout(r, 180));
        setSteps((prev) =>
          prev.map((s, idx) =>
            idx <= i ? { ...res.pipeline_steps[idx], status: "done" } : s
          )
        );
      }
      setInsight(res.agent_insight);
      onSuccess(res.dashboard, res.agent_insight);
    } catch (err) {
      setError(err instanceof Error ? err.message : "No se pudo procesar el archivo.");
    } finally {
      setProcessing(false);
    }
  }

  function handleFile(file: File) {
    if (file.size > 4 * 1024 * 1024) {
      setError("El recibo supera el límite de 4 MiB.");
      return;
    }
    runStageAnimation(uploadInvoicePdf(file, tc));
  }

  async function handleOnboardSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!billFile) {
      setError("Adjunta el recibo eléctrico en PDF o imagen para activar la nueva sede.");
      return;
    }
    if (billFile.size + (planFile?.size ?? 0) > 4 * 1024 * 1024) {
      setError("El recibo y el plano juntos deben pesar como máximo 4 MiB.");
      return;
    }
    setProcessing(true);
    setError(null);
    setInsight(null);
    try {
      const form = new FormData();
      form.append("site_name", siteName.trim());
      form.append("archetype", archetype);
      form.append("tc", String(tc));
      form.append("bill_file", billFile);
      if (planFile) form.append("plan_file", planFile);

      const res = await postOnboardSite(form);
      setInsight(res.message);
      setSiteName("");
      setBillFile(null);
      setPlanFile(null);
      onOnboardSuccess(res.site.site_id, res.message);
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Error al activar la sede.");
    } finally {
      setProcessing(false);
    }
  }

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby="upload-modal-title"
      closedby="any"
      onClose={() => onClose()}
      className="fixed inset-0 m-auto max-h-[85vh] w-[min(92vw,600px)] overflow-y-auto rounded-xl border border-zinc-200 bg-white p-0 text-zinc-950 shadow-2xl"
    >
      <div className="border-b border-zinc-200 bg-white px-5 py-4 text-zinc-950">
        <div className="flex items-start justify-between gap-3">
          <div>
            <h1 id="upload-modal-title" className="text-sm font-semibold">
              Cargar Recibo o Incorporar Nueva Sede
            </h1>
            <p className="mt-0.5 text-xs text-zinc-500">
              Actualiza un mes de facturación o activa una tienda nueva desde su recibo y plano.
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

        <div className="mt-3 flex rounded-md border border-zinc-200 bg-zinc-50 p-0.5 text-xs">
          <button
            type="button"
            onClick={() => {
              setTab("monthly");
              setError(null);
            }}
            className={`flex-1 rounded px-3 py-1.5 font-medium transition ${
              tab === "monthly" ? "bg-white text-zinc-950 shadow-2xs" : "text-zinc-500 hover:text-zinc-950"
            }`}
          >
            Recibo mensual (Salaverry)
          </button>
          <button
            type="button"
            onClick={() => {
              setTab("onboard");
              setError(null);
            }}
            className={`flex-1 rounded px-3 py-1.5 font-medium transition ${
              tab === "onboard" ? "bg-white text-zinc-950 shadow-2xs" : "text-zinc-500 hover:text-zinc-950"
            }`}
          >
            + Incorporar nueva sede
          </button>
        </div>
      </div>

      <div className="p-5">
        {tab === "monthly" ? (
          <>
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
                Arrastra aquí el recibo mensual en PDF. Tamaño máximo de 4 MiB.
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
                {demoToolsEnabled && <button
                  type="button"
                  disabled={processing}
                  onClick={() => runStageAnimation(loadSeptemberDemo(tc))}
                  className="inline-flex items-center gap-1.5 rounded-md bg-[#185640] px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-900 disabled:opacity-50"
                >
                  <Sparkles className="h-3.5 w-3.5 text-emerald-200" />
                  <span>Cargar Setiembre 2026 (Demo)</span>
                </button>}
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
          </>
        ) : (
          <form onSubmit={handleOnboardSubmit} className="space-y-3.5 text-xs">
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <label className="block">
                <span className="font-medium text-zinc-800">Nombre de la sede *</span>
                <input
                  type="text"
                  required
                  minLength={2}
                  value={siteName}
                  onChange={(e) => setSiteName(e.target.value)}
                  placeholder="Ej. Plaza Norte"
                  className="mt-1 w-full rounded-md border border-zinc-300 bg-white px-3 py-2 text-xs text-zinc-950 focus:border-[#185640] focus:outline-none"
                />
              </label>

              <label className="block">
                <span className="font-medium text-zinc-800">Tamaño de local</span>
                <select
                  value={archetype}
                  onChange={(e) => setArchetype(e.target.value)}
                  className="mt-1 w-full rounded-md border border-zinc-300 bg-white px-3 py-2 text-xs text-zinc-950 focus:border-[#185640] focus:outline-none"
                >
                  <option value="grande">Formato Grande (Flagship)</option>
                  <option value="mediano">Formato Estándar</option>
                  <option value="compacto">Formato Compacto</option>
                </select>
              </label>
            </div>

            <label className="block rounded-lg border border-dashed border-zinc-300 bg-zinc-50 p-3">
              <span className="font-medium text-zinc-900">1. Recibo eléctrico (PDF o imagen) *</span>
              <span className="mt-0.5 block text-[11px] text-zinc-500">
                Acepta recibos de cualquier proveedor en PDF, PNG, JPG o WEBP.
              </span>
              <input
                type="file"
                required
                accept=".pdf,.png,.jpg,.jpeg,.webp"
                onChange={(e) => setBillFile(e.target.files?.[0] || null)}
                className="mt-2 block w-full text-[11px] text-zinc-700 file:mr-2 file:rounded file:border-0 file:bg-[#185640] file:px-2.5 file:py-1 file:text-[11px] file:font-medium file:text-white"
              />
            </label>

            <label className="block rounded-lg border border-dashed border-zinc-300 bg-zinc-50 p-3">
              <span className="font-medium text-zinc-900">2. Plano o distribución de tienda (opcional)</span>
              <span className="mt-0.5 block text-[11px] text-zinc-500">
                Imagen o PDF del plano; se visualizará automáticamente en Infraestructura.
              </span>
              <input
                type="file"
                accept=".png,.jpg,.jpeg,.webp,.pdf"
                onChange={(e) => setPlanFile(e.target.files?.[0] || null)}
                className="mt-2 block w-full text-[11px] text-zinc-700 file:mr-2 file:rounded file:border-0 file:bg-zinc-200 file:px-2.5 file:py-1 file:text-[11px] file:font-medium file:text-zinc-900"
              />
            </label>

            <button
              type="submit"
              disabled={processing}
              className="inline-flex w-full items-center justify-center gap-2 rounded-md bg-[#185640] px-4 py-2.5 text-xs font-medium text-white transition hover:bg-emerald-900 disabled:opacity-50"
            >
              {processing ? (
                <>
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  <span>Procesando sede...</span>
                </>
              ) : (
                <>
                  <Building2 className="h-3.5 w-3.5 text-emerald-200" />
                  <span>Activar sede y analizar ahorro</span>
                </>
              )}
            </button>
          </form>
        )}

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
              className="rounded-md bg-[#185640] px-4 py-2 text-xs font-medium text-white hover:bg-emerald-900"
            >
              Ver Dashboard Actualizado →
            </button>
          </div>
        )}
      </div>
    </dialog>
  );
}
