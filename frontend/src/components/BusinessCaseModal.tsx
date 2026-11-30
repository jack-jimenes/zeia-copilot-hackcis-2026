"use client";

import { useEffect, useRef } from "react";
import { CheckCircle2, FileCheck2, Printer, X } from "lucide-react";
import { formatPEN } from "@/lib/api";
import type { DashboardPayload, SimulationResult } from "@/lib/types";

interface BusinessCaseModalProps {
  open: boolean;
  dashboard: DashboardPayload;
  simulation: SimulationResult | null;
  onClose: () => void;
}

export function BusinessCaseModal({
  open,
  dashboard,
  simulation,
  onClose,
}: BusinessCaseModalProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (open && !dialog.open) dialog.showModal();
    else if (!open && dialog.open) dialog.close();
  }, [open]);

  const k = dashboard.current_kpis;
  const b1 = simulation?.breakdown_1_site;
  const multi = simulation?.multi_site;
  const assumptions = simulation?.assumptions;

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby="bc-modal-title"
      closedby="any"
      onClose={() => onClose()}
      className="case-print fixed inset-0 m-auto max-h-[85vh] w-[min(94vw,820px)] overflow-y-auto rounded-2xl border border-slate-200 bg-white p-0 text-slate-900 shadow-2xl"
    >
      <div className="flex items-center justify-between gap-3 border-b border-zinc-200 bg-white px-6 py-4 text-zinc-950">
        <div className="flex items-center gap-2.5">
          <FileCheck2 className="h-5 w-5 text-[#185640]" />
          <div>
            <h1 id="bc-modal-title" className="text-sm font-semibold">
              Business Case Ejecutivo — Zeia Copilot para {dashboard.site.client}
            </h1>
            <p className="text-xs text-zinc-500">
              Separación estricta entre cifras confirmadas de {dashboard.site.branch} y proyecciones multi-sede
            </p>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => window.print()}
            className="inline-flex items-center gap-1.5 rounded-md bg-[#185640] px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-900"
          >
            <Printer className="h-3.5 w-3.5" />
            <span>Imprimir / PDF</span>
          </button>
          <form method="dialog">
            <button
              type="submit"
              aria-label="Cerrar Business Case"
              className="rounded-md p-1 text-zinc-400 hover:bg-zinc-100 hover:text-zinc-950"
            >
              <X className="h-4 w-4" />
            </button>
          </form>
        </div>
      </div>

      <div className="space-y-4 p-6">
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          {/* Columna A: Auditado */}
          <div className="rounded-xl border border-zinc-200 bg-zinc-50/70 p-4">
            <div className="flex items-center justify-between">
              <h2 className="text-xs font-semibold uppercase tracking-wide text-zinc-950">
                Diagnóstico del período ({k.label})
              </h2>
              <span className="rounded border border-zinc-200 bg-white px-2 py-0.5 text-[10px] font-medium text-zinc-700">
                {dashboard.data_status}
              </span>
            </div>
            <dl className="mt-3 space-y-2 text-xs">
              <div className="flex justify-between border-b border-blue-100 pb-1">
                <dt className="text-slate-600">Factura Consolidada ({dashboard.exchange_rate.toFixed(2)} S/ por USD)</dt>
                <dd className="font-bold text-slate-900 tabular-nums">{formatPEN(k.total_bill_pen)}</dd>
              </div>
              <div className="flex justify-between border-b border-blue-100 pb-1">
                <dt className="text-slate-600">Subida Externa de Tarifa (vs. abril)</dt>
                <dd className="font-semibold text-amber-700 tabular-nums">+{formatPEN(k.efecto_mercado_pen)}</dd>
              </div>
              <div className="flex justify-between border-b border-blue-100 pb-1">
                <dt className="text-slate-600">Gasto Interno Recuperable</dt>
                <dd className="font-bold text-rose-700 tabular-nums">{formatPEN(k.desperdicio_total_pen)}/mes</dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-slate-600">Cobertura Medida por Áreas</dt>
                <dd className="font-semibold text-slate-800">{k.covered_pct}% ({k.unmetered_pct}% resto de tienda)</dd>
              </div>
            </dl>
          </div>

          {/* Columna B: Proyección Multi-Sede */}
          <div className="rounded-xl border border-dashed border-zinc-300 bg-white p-4">
            <div className="flex items-center justify-between gap-2">
              <h2 className="whitespace-nowrap text-xs font-semibold uppercase tracking-wide text-zinc-950">
                2. Caso de Negocio ({multi?.num_sites ?? 1} locales)
              </h2>
              <span className="shrink-0 whitespace-nowrap rounded border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-[9.5px] font-medium text-[#185640]">
                PROYECCIÓN · POR VALIDAR
              </span>
            </div>
            <dl className="mt-3 space-y-2 text-xs">
              <div className="flex justify-between border-b border-emerald-100 pb-1">
                <dt className="text-slate-600">Ahorro Mensual (sede piloto)</dt>
                <dd className="font-bold text-emerald-800 tabular-nums">{b1 ? formatPEN(b1.monthly_savings_pen) : "—"}/mes</dd>
              </div>
              <div className="flex justify-between border-b border-emerald-100 pb-1">
                <dt className="text-slate-600">Ahorro Anual Segmentado ({multi?.num_sites ?? 1} locales)</dt>
                <dd className="font-bold text-emerald-700 tabular-nums">{multi ? formatPEN(multi.annual_savings_pen) : "—"}/año</dd>
              </div>
              <div className="flex justify-between border-b border-emerald-100 pb-1">
                <dt className="text-slate-600">Recuperación Estimada de Inversión</dt>
                <dd className="font-semibold text-slate-900 tabular-nums">~{b1?.payback_months ?? "-"} meses</dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-slate-600">Reducción Huella Ambiental</dt>
                <dd className="font-semibold text-emerald-800 tabular-nums">{multi?.co2_tons_year ?? 0} toneladas CO₂/año</dd>
              </div>
            </dl>
          </div>
        </div>

        {/* Plan de Acción 30 Días */}
        <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 text-xs">
          <h3 className="font-semibold text-slate-900">Hoja de Ruta de Implementación Inmediata ({dashboard.site.branch})</h3>
          <ul className="mt-2 space-y-1.5 text-slate-700">
            <li className="flex items-start gap-2">
              <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[#185640]" />
              <span><strong>Semana 1:</strong> Corte horario automático 10:15 p.m.–7:00 a.m. en Iluminación Comercial (Pisos 1–4) y servicios no críticos.</span>
            </li>
            <li className="flex items-start gap-2">
              <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[#185640]" />
              <span><strong>Semana 2:</strong> Regulación preventiva Zeia entre los 2 aires centrales para evitar picos simultáneos de 6:00 p.m. a 11:00 p.m.</span>
            </li>
            <li className="flex items-start gap-2">
              <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[#185640]" />
              <span><strong>Semana 3–4:</strong> Calibración del compensador en cuarto eléctrico sobre ventilación 24/7 para eliminar la multa mensual.</span>
            </li>
          </ul>
          <p className="mt-3 border-t border-slate-200 pt-2 text-[11px] text-slate-500">
            <strong>Supuestos explícitos (Por validar):</strong> Inversión referencial {assumptions ? formatPEN(assumptions.capex_per_site_pen) : "S/ 14,500"} por sede; proyección segmentada en formatos Grande, Estándar y Compacto sujeta a validación en piloto.
          </p>
        </div>
      </div>
    </dialog>
  );
}
