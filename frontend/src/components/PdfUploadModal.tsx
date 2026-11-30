"use client";

import { useEffect, useRef, useState } from "react";
import { Building2, CheckCircle2, FileUp, Loader2, X } from "lucide-react";
import { onboardSiteStream, uploadInvoicePdf, uploadSiteHistoryCsv } from "@/lib/api";
import type { DashboardPayload, OnboardProgress, PipelineStep } from "@/lib/types";

export type UploadTab = "monthly" | "onboard" | "history";
const AUTOCAD_NOTICE = "Los planos de AutoCAD (.dwg) deben exportarse primero a PDF (Ctrl+P → DWG to PDF) o imagen PNG para analizar sus pisos y circuitos.";
const MAX_UPLOAD_BYTES = 5 * 1024 * 1024;

interface PdfUploadModalProps {
  open: boolean;
  defaultTab?: UploadTab;
  tc: number;
  siteId?: string;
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
  defaultTab = "monthly",
  tc,
  siteId,
  onClose,
  onSuccess,
  onOnboardSuccess,
}: PdfUploadModalProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [tab, setTab] = useState<UploadTab>(defaultTab);
  const [dragging, setDragging] = useState(false);
  const [processing, setProcessing] = useState(false);
  const [steps, setSteps] = useState<PipelineStep[]>(DEFAULT_STAGES);
  const [error, setError] = useState<string | null>(null);
  const [insight, setInsight] = useState<string | null>(null);
  const [progress, setProgress] = useState<OnboardProgress | null>(null);
  const [historyFile, setHistoryFile] = useState<File | null>(null);
  const [planWarning, setPlanWarning] = useState("");
  const activeRequest = useRef<AbortController | null>(null);
  const planInput = useRef<HTMLInputElement>(null);

  // Estado formulario "+ Nueva sede"
  const [siteName, setSiteName] = useState("");
  const [archetype, setArchetype] = useState("mediano");
  const [billFile, setBillFile] = useState<File | null>(null);
  const [planFile, setPlanFile] = useState<File | null>(null);

  useEffect(() => () => activeRequest.current?.abort(), []);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (open && !dialog.open) {
      setTab(defaultTab);
      setSteps(DEFAULT_STAGES);
      setError(null);
      setInsight(null);
      setProgress(null);
      setHistoryFile(null);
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
    if (siteId && !processing) runStageAnimation(uploadInvoicePdf(file, tc, siteId));
  }

  async function handleOnboardSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!billFile) {
      setError("Adjunta el recibo eléctrico en PDF o imagen para activar la nueva sede.");
      return;
    }
    if (processing || planWarning) return;
    if (billFile.size > MAX_UPLOAD_BYTES || (planFile && planFile.size > MAX_UPLOAD_BYTES)) {
      setError("El recibo y el plano pueden pesar hasta 5 MB cada uno.");
      return;
    }
    setProgress({ progress: 0, message: "Preparando los archivos..." });
    setProcessing(true);
    setError(null);
    setInsight(null);
    const controller = new AbortController();
    activeRequest.current = controller;
    try {
      const form = new FormData();
      form.append("site_name", siteName.trim());
      form.append("archetype", archetype);
      form.append("tc", String(tc));
      form.append("bill_file", billFile);
      if (planFile) form.append("plan_file", planFile);

      const res = await onboardSiteStream(form, setProgress, controller.signal);
      if (controller.signal.aborted) return;
      setInsight(res.message);
      setSiteName("");
      setBillFile(null);
      setPlanFile(null);
      onOnboardSuccess(res.site.site_id, res.message);
    } catch (err) {
      if (!controller.signal.aborted) {
        setProgress(null);
        setError(err instanceof Error ? err.message : "No se pudo activar la sede.");
      }
    } finally {
      activeRequest.current = null;
      setProcessing(false);
    }
  }

  function selectPlan(file?: File) {
    const cad = /\.(dwg|dxf)$/i.test(file?.name || "");
    setPlanWarning(cad ? AUTOCAD_NOTICE : "");
    setPlanFile(cad ? null : file ?? null);
  }

  async function handleHistorySubmit(event: React.FormEvent) {
    event.preventDefault();
    if (!siteId || !historyFile || processing) return;
    if (!/\.csv$/i.test(historyFile.name) || historyFile.size > MAX_UPLOAD_BYTES) {
      setError("Selecciona un archivo CSV de hasta 5 MB.");
      return;
    }
    setProcessing(true);
    setError(null);
    const controller = new AbortController();
    activeRequest.current = controller;
    try {
      const res = await uploadSiteHistoryCsv(siteId, historyFile, tc, controller.signal);
      if (controller.signal.aborted) return;
      setHistoryFile(null);
      onSuccess(res.dashboard, res.message);
    } catch (err) {
      if (!controller.signal.aborted) setError(err instanceof Error ? err.message : "No se pudo cargar el histórico.");
    } finally {
      activeRequest.current = null;
      setProcessing(false);
    }
  }

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby="upload-modal-title"
      closedby={processing ? "none" : "any"}
      onCancel={event => { if (processing) event.preventDefault(); }}
      onClose={() => onClose()}
      className="fixed inset-0 m-auto max-h-[85vh] w-[min(92vw,600px)] overflow-y-auto rounded-xl border border-zinc-200 bg-white p-0 text-zinc-950 shadow-2xl"
    >
      <div className="border-b border-zinc-200 bg-white px-5 py-4 text-zinc-950">
        <div className="flex items-start justify-between gap-3">
          <div>
            <h1 id="upload-modal-title" className="text-sm font-semibold">
              Recibos, sedes e histórico
            </h1>
            <p className="mt-0.5 text-xs text-zinc-500">
              Registra una sede, actualiza su recibo o incorpora las lecturas de sus medidores.
            </p>
          </div>
          <form method="dialog">
            <button
              type="submit"
              disabled={processing}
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
            disabled={!siteId || processing}
            onClick={() => {
              setTab("monthly");
              setError(null);
              setInsight(null);
            }}
            className={`flex-1 rounded px-3 py-1.5 font-medium transition ${
              tab === "monthly" ? "bg-white text-zinc-950 shadow-2xs" : "text-zinc-500 hover:text-zinc-950"
            }`}
          >
            Recibo mensual
          </button>
          <button
            type="button"
            disabled={processing}
            onClick={() => {
              if (tab !== "onboard") {
                setBillFile(null);
                selectPlan();
                setProgress(null);
                setInsight(null);
              }
              setTab("onboard");
              setError(null);
            }}
            className={`flex-1 rounded px-3 py-1.5 font-medium transition ${
              tab === "onboard" ? "bg-white text-zinc-950 shadow-2xs" : "text-zinc-500 hover:text-zinc-950"
            }`}
          >
            + Incorporar nueva sede
          </button>
          {siteId && <button type="button" disabled={processing}
            onClick={() => { setTab("history"); setError(null); setInsight(null); }}
            className={`flex-1 rounded px-3 py-1.5 font-medium ${tab === "history" ? "bg-white text-zinc-950 shadow-2xs" : "text-zinc-500"}`}>
            Cargar histórico
          </button>}
        </div>
      </div>

      <div className="p-5">
        {tab === "monthly" && siteId ? (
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
                Arrastra aquí el recibo mensual en PDF o imagen
              </p>
              <div className="mt-3 flex flex-wrap justify-center gap-2">
                <button
                  type="button"
                  disabled={processing}
                  onClick={() => fileInputRef.current?.click()}
                  className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-800 hover:bg-slate-100 disabled:opacity-50"
                >
                  Seleccionar recibo
                </button>
              </div>
              <input
                ref={fileInputRef}
                type="file"
                accept=".pdf,.png,.jpg,.jpeg,.webp"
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
        ) : tab === "history" && siteId ? (
          <form className="space-y-4 text-sm" onSubmit={handleHistorySubmit}>
            <label className="block rounded-lg border border-dashed border-zinc-300 bg-zinc-50 p-3">
              <span className="font-medium">Lecturas históricas de la sede</span>
              <span className="mt-1 block text-xs text-zinc-600">Adjunta el archivo CSV de lecturas de tus medidores. Tamaño máximo de 5 MB.</span>
              <input className="mt-3 block w-full text-xs" type="file" accept=".csv,text/csv" required disabled={processing}
                onChange={e => { setHistoryFile(e.target.files?.[0] ?? null); setError(null); }}/>
            </label>
            {historyFile && <p role="status" className="text-xs text-zinc-600">
              {processing ? "Validando lecturas de medidores y organizando consumos por área..." : "El archivo está listo para validar las lecturas de los medidores."}
            </p>}
            {processing && <progress className="w-full accent-emerald-700" aria-label="Organizando consumos por área"/>}
            <button type="submit" className="primary-action" disabled={processing || !historyFile}>Cargar histórico</button>
          </form>
        ) : progress?.progress === 100 ? null : (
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
                  className="mt-1 w-full rounded-md border border-zinc-300 bg-white px-3 py-2 text-xs text-zinc-950 focus:border-[#0052CC] focus:outline-none"
                />
              </label>

              <label className="block">
                <span className="font-medium text-zinc-800">Tamaño de local</span>
                <select
                  value={archetype}
                  onChange={(e) => setArchetype(e.target.value)}
                  className="mt-1 w-full rounded-md border border-zinc-300 bg-white px-3 py-2 text-xs text-zinc-950 focus:border-[#0052CC] focus:outline-none"
                >
                  <option value="grande">Formato Grande</option>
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
                className="mt-2 block w-full text-[11px] text-zinc-700 file:mr-2 file:rounded file:border-0 file:bg-zinc-950 file:px-2.5 file:py-1 file:text-[11px] file:font-medium file:text-white"
              />
            </label>

            <label className="block rounded-lg border border-dashed border-zinc-300 bg-zinc-50 p-3">
              <span className="font-medium text-zinc-900">2. Plano o distribución de tienda (opcional)</span>
              <span className="mt-0.5 block text-[11px] text-zinc-500">
                Adjunta un plano en PDF o imagen para identificar los pisos y sus equipos.
              </span>
              <input
                ref={planInput}
                type="file"
                accept=".png,.jpg,.jpeg,.webp,.pdf,.dwg,.dxf"
                onChange={(e) => selectPlan(e.target.files?.[0])}
                className="mt-2 block w-full text-[11px] text-zinc-700 file:mr-2 file:rounded file:border-0 file:bg-zinc-200 file:px-2.5 file:py-1 file:text-[11px] file:font-medium file:text-zinc-900"
              />
            </label>
            {planWarning && <div role="alert" className="rounded-lg bg-amber-50 p-3 text-amber-900">
              <p>{planWarning}</p>
              <button type="button" className="mt-2 underline" onClick={() => {
                if (planInput.current) planInput.current.value = "";
                selectPlan();
              }}>Quitar plano</button>
            </div>}

            <button
              type="submit"
              disabled={processing || Boolean(planWarning)}
              className="inline-flex w-full items-center justify-center gap-2 rounded-md bg-zinc-950 px-4 py-2.5 text-xs font-medium text-white transition hover:bg-zinc-800 disabled:opacity-50"
            >
              {processing ? (
                <>
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  <span>Procesando sede...</span>
                </>
              ) : (
                <>
                  <Building2 className="h-3.5 w-3.5 text-blue-400" />
                  <span>Activar sede y analizar ahorro</span>
                </>
              )}
            </button>
          </form>
        )}

        {progress && tab === "onboard" && <div role="status" className="mt-4 rounded-lg border border-emerald-100 bg-emerald-50 p-3">
          <div className="mb-2 flex justify-between gap-3 text-sm">
            <span>{progress.message}</span><strong>{progress.progress}%</strong>
          </div>
          <progress className="h-2 w-full accent-emerald-700" value={progress.progress} max={100} aria-label="Avance del alta de sede"/>
        </div>}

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
              Ver panel actualizado →
            </button>
          </div>
        )}
      </div>
    </dialog>
  );
}
