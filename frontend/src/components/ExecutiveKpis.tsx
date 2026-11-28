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
    <section aria-label="Indicadores ejecutivos" className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
      {/* 1. Factura Total Consolidada */}
      <article className="rounded-2xl border border-slate-800 bg-slate-900/75 p-4">
        <div className="flex items-center justify-between text-xs text-slate-400">
          <span>Factura Total ({kpis.label})</span>
          <DollarSign className="h-4 w-4 text-slate-500" />
        </div>
        <div className="mt-2 text-2xl font-bold tracking-tight text-white">
          {formatPEN(kpis.total_bill_pen)}
        </div>
        <p className="mt-1 text-xs text-slate-400">
          US$ {kpis.total_usd.toLocaleString("es-PE")} (×{tc.toFixed(2)}) + S/{" "}
          {kpis.total_pen_raw.toLocaleString("es-PE")}
        </p>
      </article>

      {/* 2. Efecto Mercado Externo */}
      <article className="rounded-2xl border border-amber-500/25 bg-slate-900/75 p-4">
        <div className="flex items-center justify-between text-xs text-amber-300/90">
          <span>Efecto Mercado Externo (vs Abr)</span>
          <ArrowUpRight className="h-4 w-4 text-amber-400" />
        </div>
        <div className="mt-2 text-2xl font-bold tracking-tight text-amber-300">
          {kpis.efecto_mercado_pen >= 0 ? "+" : ""}
          {formatPEN(kpis.efecto_mercado_pen)}
        </div>
        <p className="mt-1 text-xs text-slate-400">
          Tarifa HP efectiva:{" "}
          <span className="font-medium text-slate-200">
            US$ {kpis.pu_efectivo_hp_usd_mwh.toFixed(2)}/MWh
          </span>{" "}
          (vs US$ 38.59 en Abr)
        </p>
      </article>

      {/* 3. Desperdicio 100% Recuperable */}
      <article className="rounded-2xl border border-rose-500/30 bg-rose-950/15 p-4">
        <div className="flex items-center justify-between text-xs text-rose-300">
          <span>Desperdicio 100% Recuperable</span>
          <AlertTriangle className="h-4 w-4 text-rose-400" />
        </div>
        <div className="mt-2 text-2xl font-bold tracking-tight text-rose-300">
          {formatPEN(kpis.desperdicio_total_pen)}
          <span className="text-sm font-normal text-rose-300/80">/mes</span>
        </div>
        <p className="mt-1 text-xs text-slate-300">
          Nocturno {formatPEN(kpis.desperdicio_nocturno_pen)} · Picos{" "}
          {formatPEN(kpis.desperdicio_picos_hp_pen)} · Reactiva{" "}
          {formatPEN(kpis.desperdicio_reactiva_pen)}
        </p>
      </article>

      {/* 4. Ahorro Anual Multi-Sede */}
      <article className="rounded-2xl border border-emerald-500/35 bg-emerald-950/20 p-4">
        <div className="flex items-center justify-between text-xs text-emerald-300">
          <span className="flex items-center gap-1">
            <Building className="h-3.5 w-3.5" />
            Ahorro Simulado ({numSites} {numSites === 1 ? "sede" : "sedes"})
          </span>
          <PiggyBank className="h-4 w-4 text-emerald-400" />
        </div>
        <div className="mt-2 text-2xl font-bold tracking-tight text-emerald-300">
          {formatPEN(multiAnnual)}
          <span className="text-sm font-normal text-emerald-300/80">/año</span>
        </div>
        <p className="mt-1 text-xs text-slate-300">
          {simulation
            ? `1 sede: ${formatPEN(simulation.breakdown_1_site.monthly_savings_pen)}/mes (-${simulation.breakdown_1_site.reduction_pct}%) · Payback ~${simulation.breakdown_1_site.payback_months ?? "-"} m`
            : "Ajusta los sliders del simulador para proyectar"}
        </p>
      </article>
    </section>
  );
}
