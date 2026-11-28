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
      className="fixed inset-0 m-auto max-h-[85vh] w-[min(94vw,820px)] overflow-y-auto rounded-2xl border border-slate-200 bg-white p-0 text-slate-900 shadow-2xl"
    >
      <div className="flex items-center justify-between gap-3 border-b border-zinc-200 bg-white px-6 py-4 text-zinc-950">
        <div className="flex items-center gap-2.5">
          <FileCheck2 className="h-5 w-5 text-[#0052CC]" />
          <div>
            <h1 id="bc-modal-title" className="text-sm font-semibold">
              Business Case Ejecutivo — Zeia Copilot para {dashboard.site.client}
            </h1>
            <p className="text-xs text-zinc-500">
              Separación estricta entre cifras auditadas de Salaverry y proyecciones de escalamiento
            </p>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => window.print()}
            className="inline-flex items-center gap-1.5 rounded-md bg-zinc-950 px-3 py-1.5 text-xs font-medium text-white hover:bg-zinc-800"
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
                1. Diagnóstico Auditado ({k.label})
              </h2>
              <span className="rounded border border-zinc-200 bg-white px-2 py-0.5 text-[10px] font-medium text-zinc-700">
                CONFIRMADO
              </span>
            </div>
            <dl className="mt-3 space-y-2 text-xs">
              <div className="flex justify-between border-b border-blue-100 pb-1">
                <dt className="text-slate-600">Factura Kallpa Consolidada (TC {dashboard.exchange_rate.toFixed(2)})</dt>
                <dd className="font-bold text-slate-900 tabular-nums">{formatPEN(k.total_bill_pen)}</dd>
              </div>
              <div className="flex justify-between border-b border-blue-100 pb-1">
                <dt className="text-slate-600">Efecto Mercado Externo (vs Abr)</dt>
                <dd className="font-semibold text-amber-700 tabular-nums">+{formatPEN(k.efecto_mercado_pen)}</dd>
              </div>
              <div className="flex justify-between border-b border-blue-100 pb-1">
                <dt className="text-slate-600">Desperdicio Interno Recuperable</dt>
                <dd className="font-bold text-rose-700 tabular-nums">{formatPEN(k.desperdicio_total_pen)}/mes</dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-slate-600">Cobertura Telemetría Medida</dt>
                <dd className="font-semibold text-slate-800">{k.covered_pct}% ({k.unmetered_pct}% resto sede)</dd>
              </div>
            </dl>
          </div>

          {/* Columna B: Proyección Multi-Sede */}
          <div className="rounded-xl border border-dashed border-zinc-300 bg-white p-4">
            <div className="flex items-center justify-between gap-2">
              <h2 className="whitespace-nowrap text-xs font-semibold uppercase tracking-wide text-zinc-950">
                2. Caso de Negocio ({multi?.num_sites ?? 1} sedes)
              </h2>
              <span className="shrink-0 whitespace-nowrap rounded border border-blue-200 bg-blue-50 px-2 py-0.5 text-[9.5px] font-medium text-[#0052CC]">
                PROYECCIÓN · POR VALIDAR
              </span>
            </div>
            <dl className="mt-3 space-y-2 text-xs">
              <div className="flex justify-between border-b border-emerald-100 pb-1">
                <dt className="text-slate-600">Ahorro Mensual (1 sede piloto)</dt>
                <dd className="font-bold text-emerald-800 tabular-nums">{b1 ? formatPEN(b1.monthly_savings_pen) : "—"}/mes</dd>
              </div>
              <div className="flex justify-between border-b border-emerald-100 pb-1">
                <dt className="text-slate-600">Ahorro Anual Escalado ({multi?.num_sites ?? 1} locales)</dt>
                <dd className="font-bold text-emerald-700 tabular-nums">{multi ? formatPEN(multi.annual_savings_pen) : "—"}/año</dd>
              </div>
              <div className="flex justify-between border-b border-emerald-100 pb-1">
                <dt className="text-slate-600">Retorno de Inversión (Payback est.)</dt>
                <dd className="font-semibold text-slate-900 tabular-nums">~{b1?.payback_months ?? "-"} meses</dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-slate-600">Reducción Huella CO₂ (SEIN Perú)</dt>
                <dd className="font-semibold text-emerald-800 tabular-nums">{multi?.co2_tons_year ?? 0} tCO₂/año</dd>
              </div>
            </dl>
          </div>
        </div>

        {/* Plan de Acción 30 Días */}
        <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 text-xs">
          <h3 className="font-semibold text-slate-900">Hoja de Ruta de Implementación Inmediata (Piloto Salaverry)</h3>
          <ul className="mt-2 space-y-1.5 text-slate-700">
            <li className="flex items-start gap-2">
              <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-600" />
              <span><strong>Semana 1:</strong> Corte horario automático 22:00–07:00 h en tableros <code>TG-TR1</code> (<code>TD-A2</code>/<code>TD-A1</code>) y cargas no críticas de <code>TGE-TR1</code>.</span>
            </li>
            <li className="flex items-start gap-2">
              <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-600" />
              <span><strong>Semana 2:</strong> Enclavamiento Peak-Guard entre <code>CHILL1</code> y <code>CHILL2</code> en <code>TG-TR2</code> para evitar arranques simultáneos en 18:00–23:00 h.</span>
            </li>
            <li className="flex items-start gap-2">
              <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-600" />
              <span><strong>Semana 3–4:</strong> Mantenimiento de banco de condensadores en <code>TG-TR2</code> y compensación local en <code>TF-VM</code> y <code>TD-FE</code> para eliminar multa reactiva.</span>
            </li>
          </ul>
          <p className="mt-3 border-t border-slate-200 pt-2 text-[11px] text-slate-500">
            <strong>Supuestos explícitos (Por validar):</strong> Capex referencial {assumptions ? formatPEN(assumptions.capex_per_site_pen) : "S/ 14,500"}/sede; factor emisión SEIN Perú {assumptions?.co2_factor_kg_kwh ?? 0.22} kg CO₂/kWh; escalamiento lineal homogéneo sujeto a auditoría por tienda.
          </p>
        </div>
      </div>
    </dialog>
  );
}
