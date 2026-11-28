"use client";

import { AlertTriangle, ArrowUpRight, Building, DollarSign, PiggyBank } from "lucide-react";
import { formatPEN } from "@/lib/api";
import type { ForensicBreakdown, SimulationResult } from "@/lib/types";

interface ExecutiveKpisProps {
  kpis: ForensicBreakdown;
  simulation: SimulationResult | null;
  tc: number;
}

export function ExecutiveKpis({ kpis, simulation, tc }: ExecutiveKpisProps) {
  const multiAnnual =
    simulation?.multi_site.annual_savings_pen ?? kpis.desperdicio_total_pen * 12;
  const numSites = simulation?.multi_site.num_sites ?? 1;

  return (
    <section
      aria-label="Indicadores ejecutivos"
      className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4"
    >
      {/* 1. Factura Total Consolidada */}
      <article className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
        <div className="h-1 w-full bg-blue-700" />
        <div className="p-4">
          <div className="flex items-center justify-between gap-2 text-xs font-medium text-slate-500">
            <span>Factura Total ({kpis.label})</span>
            <span className="rounded-full bg-blue-50 px-2 py-0.5 text-[10px] font-semibold text-blue-800">
              AUDITADO
            </span>
          </div>
          <div className="mt-1.5 flex items-baseline justify-between">
            <span className="text-2xl font-bold tracking-tight text-slate-900 tabular-nums">
              {formatPEN(kpis.total_bill_pen)}
            </span>
            <DollarSign className="h-4 w-4 text-blue-700" />
          </div>
          <p className="mt-1.5 text-xs text-slate-500 tabular-nums">
            US$ {kpis.total_usd.toLocaleString("es-PE")} (×{tc.toFixed(2)}) + S/{" "}
            {kpis.total_pen_raw.toLocaleString("es-PE")}
          </p>
        </div>
      </article>

      {/* 2. Efecto Mercado Externo */}
      <article className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
        <div className="h-1 w-full bg-amber-500" />
        <div className="p-4">
          <div className="flex items-center justify-between gap-2 text-xs font-medium text-slate-500">
            <span>Efecto Mercado (vs Abr)</span>
            <span className="rounded-full bg-amber-50 px-2 py-0.5 text-[10px] font-semibold text-amber-800">
              AUDITADO
            </span>
          </div>
          <div className="mt-1.5 flex items-baseline justify-between">
            <span className="text-2xl font-bold tracking-tight text-amber-700 tabular-nums">
              {kpis.efecto_mercado_pen >= 0 ? "+" : ""}
              {formatPEN(kpis.efecto_mercado_pen)}
            </span>
            <ArrowUpRight className="h-4 w-4 text-amber-600" />
          </div>
          <p className="mt-1.5 text-xs text-slate-500">
            Tarifa HP efectiva:{" "}
            <strong className="font-semibold text-slate-800 tabular-nums">
              US$ {kpis.pu_efectivo_hp_usd_mwh.toFixed(2)}/MWh
            </strong>{" "}
            (vs US$ 38.59 Abr)
          </p>
        </div>
      </article>

      {/* 3. Desperdicio 100% Recuperable */}
      <article className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
        <div className="h-1 w-full bg-rose-600" />
        <div className="p-4">
          <div className="flex items-center justify-between gap-2 text-xs font-medium text-slate-500">
            <span>Desperdicio Recuperable</span>
            <span className="rounded-full bg-rose-50 px-2 py-0.5 text-[10px] font-semibold text-rose-800">
              AUDITADO
            </span>
          </div>
          <div className="mt-1.5 flex items-baseline justify-between">
            <span className="text-2xl font-bold tracking-tight text-rose-700 tabular-nums">
              {formatPEN(kpis.desperdicio_total_pen)}
              <span className="text-sm font-medium text-rose-500">/mes</span>
            </span>
            <AlertTriangle className="h-4 w-4 text-rose-600" />
          </div>
          <div className="mt-1.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-[11px] font-medium text-slate-600 tabular-nums">
            <span className="whitespace-nowrap">
              Nocturno {formatPEN(kpis.desperdicio_nocturno_pen)}
            </span>
            <span aria-hidden="true" className="text-slate-300">
              ·
            </span>
            <span className="whitespace-nowrap">
              Picos {formatPEN(kpis.desperdicio_picos_hp_pen)}
            </span>
            <span aria-hidden="true" className="text-slate-300">
              ·
            </span>
            <span className="whitespace-nowrap">
              Reactiva {formatPEN(kpis.desperdicio_reactiva_pen)}
            </span>
          </div>
        </div>
      </article>

      {/* 4. Ahorro Anual Multi-Sede (Proyección) */}
      <article className="overflow-hidden rounded-2xl border border-dashed border-emerald-400 bg-emerald-50/50 shadow-sm">
        <div className="h-1 w-full bg-emerald-600" />
        <div className="p-4">
          <div className="flex items-center justify-between gap-1.5 text-xs font-medium text-emerald-800">
            <span className="flex items-center gap-1 whitespace-nowrap">
              <Building className="h-3.5 w-3.5 shrink-0" />
              Escalamiento ({numSites} {numSites === 1 ? "sede" : "sedes"})
            </span>
            <span className="shrink-0 whitespace-nowrap rounded-full bg-emerald-100 px-2 py-0.5 text-[9.5px] font-semibold text-emerald-800">
              PROYECCIÓN · POR VALIDAR
            </span>
          </div>
          <div className="mt-1.5 flex items-baseline justify-between">
            <span className="text-2xl font-bold tracking-tight text-emerald-700 tabular-nums">
              {formatPEN(multiAnnual)}
              <span className="text-sm font-medium text-emerald-600">/año</span>
            </span>
            <PiggyBank className="h-4 w-4 text-emerald-600" />
          </div>
          <p className="mt-1.5 text-xs text-slate-600 tabular-nums">
            {simulation
              ? `1 sede: ${formatPEN(simulation.breakdown_1_site.monthly_savings_pen)}/mes (-${simulation.breakdown_1_site.reduction_pct}%) · Payback ~${simulation.breakdown_1_site.payback_months ?? "-"} m`
              : "Ajusta el simulador"}
          </p>
        </div>
      </article>
    </section>
  );
}
