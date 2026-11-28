"use client";

import { Cpu, Flame, Send, Wrench } from "lucide-react";
import { formatPEN } from "@/lib/api";
import type { AnomalyItem, CircuitPareto } from "@/lib/types";

interface CircuitParetoMapProps {
  circuits: CircuitPareto[];
  anomalies: AnomalyItem[];
  onGenerateWorkOrder: (targetId: string) => void;
}

export function CircuitParetoMap({
  circuits,
  anomalies,
  onGenerateWorkOrder,
}: CircuitParetoMapProps) {
  const subcircuits = circuits.filter((c) => c.level === "subcircuit").slice(0, 7);
  const maxCost = Math.max(...subcircuits.map((c) => c.est_cost_pen), 1);

  return (
    <section className="grid grid-cols-1 gap-4 xl:grid-cols-12">
      {/* Pareto por circuito */}
      <div className="rounded-2xl border border-slate-800 bg-slate-900/75 p-4 sm:p-5 xl:col-span-6">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Cpu className="h-4 w-4 text-sky-400" />
            <h2 className="text-sm font-semibold text-white">
              Mapa de Circuitos — ¿Dónde se va el dinero?
            </h2>
          </div>
          <span className="text-[11px] text-slate-400">Top Sub-tableros Salaverry</span>
        </div>

        <div className="mt-4 space-y-3">
          {subcircuits.map((c) => {
            const pct = Math.max(Math.round((c.est_cost_pen / maxCost) * 100), 6);
            const badPf = c.avg_pf > 0 && c.avg_pf < 0.85;
            const highNight = c.night_avg_kw >= 3.0;
            return (
              <div
                key={c.circuit_id}
                className="rounded-xl border border-slate-800/80 bg-slate-950/60 p-3"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="text-xs font-semibold text-white">
                        {c.friendly_name}
                      </span>
                      <code className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-sky-300">
                        {c.dwg_code}
                      </code>
                    </div>
                    <p className="mt-0.5 text-[11px] text-slate-400">
                      {c.area_negocio} · Noche: {c.night_avg_kw} kW · Pico HP: {c.peak_hp_kw} kW
                    </p>
                  </div>

                  <div className="flex items-center gap-2">
                    {badPf && (
                      <span className="rounded-full bg-amber-500/15 px-2 py-0.5 text-[10px] font-medium text-amber-300">
                        Multa Reactiva (PF {c.avg_pf})
                      </span>
                    )}
                    {highNight && (
                      <span className="rounded-full bg-rose-500/15 px-2 py-0.5 text-[10px] font-medium text-rose-300">
                        Carga Nocturna
                      </span>
                    )}
                    <span className="text-xs font-bold text-white">
                      {formatPEN(c.est_cost_pen)}
                    </span>
                    <button
                      type="button"
                      onClick={() => onGenerateWorkOrder(c.circuit_id)}
                      title="Generar Orden WhatsApp para este circuito"
                      className="inline-flex items-center gap-1 rounded-lg bg-slate-800 px-2 py-1 text-[11px] font-medium text-emerald-300 transition hover:bg-emerald-500 hover:text-slate-950"
                    >
                      <Wrench className="h-3 w-3" />
                      <span>Orden</span>
                    </button>
                  </div>
                </div>
                <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-slate-800">
                  <div
                    className="h-full rounded-full bg-gradient-to-r from-sky-500 to-emerald-400"
                    style={{ width: `${pct}%` }}
                  />
                </div>
              </div>
            );
          })}
        </div>
      </div>

      {/* Hallazgos Sistémicos vs Incidencias Puntuales */}
      <div className="rounded-2xl border border-slate-800 bg-slate-900/75 p-4 sm:p-5 xl:col-span-6">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Flame className="h-4 w-4 text-rose-400" />
            <h2 className="text-sm font-semibold text-white">
              Alertas Priorizadas: Sistémicas vs. Incidencias Puntuales
            </h2>
          </div>
          <span className="text-[11px] text-slate-400">1-clic a WhatsApp</span>
        </div>

        <div className="mt-4 space-y-2.5">
          {anomalies.slice(0, 6).map((a) => {
            const isSystemic = a.category === "SISTEMICO";
            return (
              <div
                key={a.anomaly_id}
                className="rounded-xl border border-slate-800 bg-slate-950/70 p-3"
              >
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span
                        className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                          isSystemic
                            ? "bg-amber-500/15 text-amber-300 ring-1 ring-amber-500/30"
                            : "bg-rose-500/15 text-rose-300 ring-1 ring-rose-500/30"
                        }`}
                      >
                        {isSystemic ? "PROBLEMA SISTÉMICO" : "INCIDENCIA PUNTUAL"}
                      </span>
                      <code className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-slate-300">
                        {a.dwg_code}
                      </code>
                      <span className="text-[11px] text-slate-400">
                        {a.event_date} · {a.time_window}
                      </span>
                    </div>
                    <h3 className="mt-1.5 text-xs font-semibold text-white">{a.title}</h3>
                    <p className="mt-1 text-[11px] leading-relaxed text-slate-400">
                      {a.business_summary}
                    </p>
                  </div>

                  <div className="flex flex-col items-end gap-2">
                    <span className="text-xs font-bold text-rose-300">
                      {formatPEN(a.est_impact_pen)}/mes
                    </span>
                    <button
                      type="button"
                      onClick={() => onGenerateWorkOrder(a.anomaly_id)}
                      className="inline-flex items-center gap-1 rounded-lg bg-emerald-500/15 px-2.5 py-1 text-[11px] font-semibold text-emerald-300 ring-1 ring-emerald-500/30 transition hover:bg-emerald-500 hover:text-slate-950"
                    >
                      <Send className="h-3 w-3" />
                      <span>Orden WhatsApp →</span>
                    </button>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      </div>
    </section>
  );
}
