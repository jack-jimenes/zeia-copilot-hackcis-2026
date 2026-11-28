"use client";

import { useState } from "react";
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
  const [tab, setTab] = useState<"alerts" | "pareto">("alerts");
  const subcircuits = circuits.filter((c) => c.level === "subcircuit").slice(0, 8);
  const maxCost = Math.max(...subcircuits.map((c) => c.est_cost_pen), 1);

  return (
    <section className="flex h-full flex-col rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          {tab === "alerts" ? (
            <Flame className="h-4 w-4 text-rose-600" />
          ) : (
            <Cpu className="h-4 w-4 text-blue-700" />
          )}
          <h2 className="text-sm font-semibold text-slate-900">
            {tab === "alerts"
              ? "Alertas Auditadas: Sistémicas vs. Eventos Puntuales"
              : "Pareto de Circuitos — ¿Dónde se va el dinero?"}
          </h2>
        </div>

        <div className="flex rounded-xl border border-slate-200 bg-slate-100 p-0.5 text-[11px]">
          <button
            type="button"
            onClick={() => setTab("alerts")}
            className={`rounded-lg px-2.5 py-1 font-medium transition ${
              tab === "alerts"
                ? "bg-[#0B1F3A] text-white shadow-xs"
                : "text-slate-600 hover:text-slate-900"
            }`}
          >
            Alertas ({anomalies.length})
          </button>
          <button
            type="button"
            onClick={() => setTab("pareto")}
            className={`rounded-lg px-2.5 py-1 font-medium transition ${
              tab === "pareto"
                ? "bg-[#0B1F3A] text-white shadow-xs"
                : "text-slate-600 hover:text-slate-900"
            }`}
          >
            Pareto Circuitos
          </button>
        </div>
      </div>

      {tab === "alerts" ? (
        <div className="mt-3.5 max-h-[395px] space-y-2.5 overflow-y-auto pr-1">
          {anomalies.map((a) => {
            const isSystemic = a.category === "SISTEMICO";
            const scopeLabel = a.billing_scope === "MENSUAL" ? "/mes" : " (evento)";
            return (
              <div
                key={a.anomaly_id}
                className="rounded-xl border border-slate-200 bg-slate-50/70 p-3"
              >
                <div className="flex flex-wrap items-start justify-between gap-2.5">
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span
                        className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                          isSystemic
                            ? "bg-amber-100 text-amber-800"
                            : "bg-rose-100 text-rose-800"
                        }`}
                      >
                        {isSystemic ? "PROBLEMA SISTÉMICO" : "INCIDENCIA PUNTUAL"}
                      </span>
                      <code className="rounded bg-slate-200/80 px-1.5 py-0.5 font-mono text-[10px] font-medium text-slate-700">
                        {a.dwg_code}
                      </code>
                      <span className="text-[11px] text-slate-500">
                        {a.event_date} · {a.time_window}
                      </span>
                    </div>
                    <h3 className="mt-1 text-xs font-semibold text-slate-900">{a.title}</h3>
                    <p className="mt-0.5 text-[11px] leading-relaxed text-slate-600">
                      {a.business_summary}
                    </p>
                  </div>

                  <div className="flex shrink-0 flex-col items-end gap-1.5">
                    <span className="text-xs font-bold text-rose-700 tabular-nums">
                      {formatPEN(a.est_impact_pen)}
                      <span className="font-medium text-slate-500">{scopeLabel}</span>
                    </span>
                    <button
                      type="button"
                      onClick={() => onGenerateWorkOrder(a.anomaly_id)}
                      className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-2.5 py-1 text-[11px] font-semibold text-white transition hover:bg-emerald-700"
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
      ) : (
        <div className="mt-3.5 max-h-[395px] space-y-2.5 overflow-y-auto pr-1">
          {subcircuits.map((c) => {
            const pct = Math.max(Math.round((c.est_cost_pen / maxCost) * 100), 6);
            const badPf = c.avg_pf > 0 && c.avg_pf < 0.85;
            const highNight = c.night_avg_kw >= 3.0;
            return (
              <div
                key={c.circuit_id}
                className="rounded-xl border border-slate-200/90 bg-slate-50/70 p-3"
              >
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="text-xs font-semibold text-slate-900">
                        {c.friendly_name}
                      </span>
                      <code className="rounded bg-slate-200/80 px-1.5 py-0.5 font-mono text-[10px] font-medium text-slate-700">
                        {c.dwg_code}
                      </code>
                    </div>
                    <p className="mt-0.5 text-[11px] text-slate-500">
                      {c.area_negocio} · Noche: {c.night_avg_kw} kW · Pico HP: {c.peak_hp_kw} kW
                    </p>
                    {(badPf || highNight) && (
                      <div className="mt-1 flex flex-wrap gap-1.5">
                        {badPf && (
                          <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[10px] font-semibold text-amber-800">
                            Multa Reactiva (PF {c.avg_pf})
                          </span>
                        )}
                        {highNight && (
                          <span className="rounded-full bg-rose-100 px-2 py-0.5 text-[10px] font-semibold text-rose-800">
                            Carga Nocturna
                          </span>
                        )}
                      </div>
                    )}
                  </div>

                  <div className="flex shrink-0 items-center gap-2.5">
                    <span className="text-right text-xs font-bold text-slate-900 tabular-nums">
                      {formatPEN(c.est_cost_pen)}
                      <span className="font-normal text-slate-500">/mes</span>
                    </span>
                    <button
                      type="button"
                      onClick={() => onGenerateWorkOrder(c.circuit_id)}
                      className="inline-flex items-center gap-1 rounded-lg border border-emerald-200 bg-emerald-50 px-2.5 py-1 text-[11px] font-semibold text-emerald-800 transition hover:bg-emerald-600 hover:text-white"
                    >
                      <Wrench className="h-3 w-3" />
                      <span>Orden</span>
                    </button>
                  </div>
                </div>
                <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-slate-200">
                  <div
                    className="h-full rounded-full bg-gradient-to-r from-blue-700 to-emerald-500"
                    style={{ width: `${pct}%` }}
                  />
                </div>
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}
