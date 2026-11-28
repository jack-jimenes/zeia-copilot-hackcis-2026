"use client";

import { AlertTriangle, Building, DollarSign, TrendingUp } from "lucide-react";
import { formatPEN } from "@/lib/api";
import type { ForensicBreakdown, SimulationResult } from "@/lib/types";

interface ExecutiveKpisProps {
  kpis: ForensicBreakdown;
  simulation: SimulationResult | null;
  tc: number;
}

export function ExecutiveKpis({ kpis, simulation, tc }: ExecutiveKpisProps) {
  const numSites = simulation?.multi_site.num_sites ?? 1;
  const multiAnnual =
    simulation?.multi_site.annual_savings_pen ?? kpis.desperdicio_total_pen * 12;

  return (
    <section
      aria-label="Indicadores ejecutivos clave"
      className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4"
    >
      {/* 1. Factura Total */}
      <article className="rounded-xl border border-zinc-200 bg-white p-5 shadow-2xs">
        <div className="flex items-center justify-between gap-2 text-xs font-medium text-zinc-500">
          <span>Factura Total ({kpis.label})</span>
          <span className="shrink-0 rounded border border-zinc-200 bg-zinc-50 px-2 py-0.5 text-[10px] font-medium text-zinc-600">
            AUDITADO
          </span>
        </div>
        <div className="mt-2.5 flex items-baseline justify-between">
          <span className="text-2xl font-semibold tracking-tight text-zinc-950 tabular-nums">
            {formatPEN(kpis.total_bill_pen)}
          </span>
          <DollarSign className="h-4 w-4 text-zinc-400" />
        </div>
        <p className="mt-2 text-xs text-zinc-500 tabular-nums">
          US$ {kpis.total_usd.toLocaleString("en-US", { minimumFractionDigits: 2 })} (×{tc.toFixed(2)}) +{" "}
          {formatPEN(kpis.total_pen_raw)}
        </p>
      </article>

      {/* 2. Efecto Mercado Externo */}
      <article className="rounded-xl border border-zinc-200 bg-white p-5 shadow-2xs">
        <div className="flex items-center justify-between gap-2 text-xs font-medium text-zinc-500">
          <span>Efecto Mercado (vs Abr)</span>
          <span className="shrink-0 rounded border border-zinc-200 bg-zinc-50 px-2 py-0.5 text-[10px] font-medium text-zinc-600">
            AUDITADO
          </span>
        </div>
        <div className="mt-2.5 flex items-baseline justify-between">
          <span className="text-2xl font-semibold tracking-tight text-[#0052CC] tabular-nums">
            +{formatPEN(kpis.efecto_mercado_pen)}
          </span>
          <TrendingUp className="h-4 w-4 text-[#0052CC]" />
        </div>
        <p className="mt-2 text-xs text-zinc-500 tabular-nums">
          Tarifa HP efectiva:{" "}
          <strong className="font-medium text-zinc-800">
            US$ {kpis.pu_efectivo_hp_usd_mwh.toFixed(2)}/MWh
          </strong>{" "}
          (vs US$ 38.59 Abr)
        </p>
      </article>

      {/* 3. Desperdicio Recuperable */}
      <article className="rounded-xl border border-zinc-200 bg-white p-5 shadow-2xs">
        <div className="flex items-center justify-between gap-2 text-xs font-medium text-zinc-500">
          <span>Desperdicio Recuperable</span>
          <span className="shrink-0 rounded border border-zinc-200 bg-zinc-50 px-2 py-0.5 text-[10px] font-medium text-zinc-600">
            AUDITADO
          </span>
        </div>
        <div className="mt-2.5 flex items-baseline justify-between">
          <span className="text-2xl font-semibold tracking-tight text-rose-600 tabular-nums">
            {formatPEN(kpis.desperdicio_total_pen)}
            <span className="text-sm font-normal text-zinc-400">/mes</span>
          </span>
          <AlertTriangle className="h-4 w-4 text-rose-600" />
        </div>
        <div className="mt-2 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[11px] text-zinc-500 tabular-nums">
          <span>Nocturno {formatPEN(kpis.desperdicio_nocturno_pen)}</span>
          <span aria-hidden="true" className="text-zinc-300">
            ·
          </span>
          <span>Picos {formatPEN(kpis.desperdicio_picos_hp_pen)}</span>
          <span aria-hidden="true" className="text-zinc-300">
            ·
          </span>
          <span>Reactiva {formatPEN(kpis.desperdicio_reactiva_pen)}</span>
        </div>
      </article>

      {/* 4. Escalamiento Multi-Sede (Proyección) */}
      <article className="overflow-hidden rounded-xl border border-dashed border-zinc-300 bg-white p-5 shadow-2xs">
        <div className="flex items-center justify-between gap-2 text-xs font-medium text-zinc-600">
          <span className="flex min-w-0 items-center gap-1.5 truncate">
            <Building className="h-3.5 w-3.5 shrink-0 text-zinc-400" />
            <span className="truncate">
              Proyección ({numSites} {numSites === 1 ? "sede" : "sedes"})
            </span>
          </span>
          <span className="shrink-0 whitespace-nowrap rounded border border-blue-200 bg-blue-50 px-1.5 py-0.5 text-[9.5px] font-medium text-[#0052CC]">
            POR VALIDAR
          </span>
        </div>
        <div className="mt-2.5 flex items-baseline justify-between">
          <span className="text-2xl font-semibold tracking-tight text-zinc-950 tabular-nums">
            {formatPEN(multiAnnual)}
            <span className="text-sm font-normal text-zinc-400">/año</span>
          </span>
        </div>
        <p className="mt-2 text-xs text-zinc-500 tabular-nums">
          {simulation
            ? `1 sede: ${formatPEN(simulation.breakdown_1_site.monthly_savings_pen)}/mes (-${simulation.breakdown_1_site.reduction_pct}%) · Payback ~${simulation.breakdown_1_site.payback_months ?? "-"} m`
            : "Calculando proyección..."}
        </p>
      </article>
    </section>
  );
}
