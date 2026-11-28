"use client";

import { useState } from "react";
import { Cpu, Flame, Maximize2, Network, Send, Wrench } from "lucide-react";
import { formatPEN } from "@/lib/api";
import type { AnomalyItem, CircuitPareto } from "@/lib/types";

interface CircuitParetoMapProps {
  circuits: CircuitPareto[];
  anomalies: AnomalyItem[];
  coveredPct: number;
  unmeteredPct: number;
  onGenerateWorkOrder: (targetId: string) => void;
  onOpenUnifilarModal: () => void;
}

export function CircuitParetoMap({
  circuits,
  anomalies,
  coveredPct,
  unmeteredPct,
  onGenerateWorkOrder,
  onOpenUnifilarModal,
}: CircuitParetoMapProps) {
  const [tab, setTab] = useState<"alerts" | "pareto">("alerts");
  const [selectedFeeder, setSelectedFeeder] = useState<string | null>(null);

  const feeders = circuits.filter((c) => c.level === "feeder");
  const byParent = (parentId: string) =>
    circuits.filter((c) => c.level === "subcircuit" && c.parent_id === parentId);

  const subcircuits = circuits
    .filter(
      (c) => c.level === "subcircuit" && (!selectedFeeder || c.parent_id === selectedFeeder)
    )
    .slice(0, 10);
  const maxCost = Math.max(...subcircuits.map((c) => c.est_cost_pen), 1);

  const norm = (s: string) => s.toLowerCase().replace(/_/g, "-");
  const visibleAnomalies = selectedFeeder
    ? anomalies.filter((a) => {
        const feederNorm = norm(selectedFeeder);
        const childTokens = byParent(selectedFeeder).flatMap((k) => [
          norm(k.circuit_id),
          norm(k.dwg_code),
        ]);
        const tokens = [feederNorm, ...childTokens].filter(Boolean);
        const hay = norm(`${a.circuit_id} ${a.dwg_code} ${a.tablero} ${a.title} ${a.business_summary}`);
        return tokens.some((tok) => hay.includes(tok));
      })
    : anomalies;

  return (
    <div className="space-y-4">
      {/* Gemelo Unifilar interactivo (clic para filtrar por alimentador) */}
      <section className="rounded-xl border border-zinc-200 bg-white p-5 shadow-2xs">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <div className="flex items-center gap-2">
              <Network className="h-4 w-4 text-[#0052CC]" />
              <h2 className="text-sm font-semibold tracking-tight text-zinc-950">
                Gemelo Unifilar de Sede Salaverry
              </h2>
            </div>
            <p className="mt-0.5 text-xs text-zinc-500">
              Medidor Kallpa 0000000 · {coveredPct}% sub-medido en 3 alimentadores + {unmeteredPct}% cargas generales. Haz clic en un alimentador para filtrar.
            </p>
          </div>

          <div className="flex items-center gap-2">
            {selectedFeeder && (
              <button
                type="button"
                onClick={() => setSelectedFeeder(null)}
                className="rounded-md border border-zinc-200 bg-white px-2.5 py-1 text-xs font-medium text-zinc-700 hover:bg-zinc-50"
              >
                Ver todos
              </button>
            )}
            <button
              type="button"
              onClick={onOpenUnifilarModal}
              className="inline-flex items-center gap-1.5 rounded-md border border-zinc-200 bg-white px-2.5 py-1.5 text-xs font-medium text-zinc-900 hover:bg-zinc-50"
            >
              <Maximize2 className="h-3.5 w-3.5 text-[#0052CC]" />
              <span>Plano AutoCAD / DWG</span>
            </button>
          </div>
        </div>

        <div className="mt-4 grid grid-cols-1 gap-3 md:grid-cols-3">
          {feeders.map((feeder) => {
            const kids = byParent(feeder.circuit_id).slice(0, 4);
            const active = selectedFeeder === feeder.circuit_id;
            return (
              <div
                key={feeder.circuit_id}
                className={`rounded-lg border p-3 transition ${
                  active
                    ? "border-[#0052CC] bg-blue-50/30 ring-1 ring-[#0052CC]/20"
                    : "border-zinc-200 bg-zinc-50/60"
                }`}
              >
                <div className="flex items-center justify-between border-b border-zinc-200 pb-2">
                  <button
                    type="button"
                    onClick={() =>
                      setSelectedFeeder((prev) =>
                        prev === feeder.circuit_id ? null : feeder.circuit_id
                      )
                    }
                    className="text-left"
                  >
                    <code className="rounded border border-zinc-200 bg-white px-1.5 py-0.5 font-mono text-[11px] font-semibold text-zinc-950">
                      {feeder.dwg_code}
                    </code>
                  </button>
                  <span className="text-xs font-semibold text-zinc-950 tabular-nums">
                    {formatPEN(feeder.est_cost_pen)}/mes
                  </span>
                </div>

                <div className="mt-2.5 space-y-1.5">
                  {kids.map((k) => {
                    const hasAlert = (k.avg_pf > 0 && k.avg_pf < 0.85) || k.night_avg_kw >= 3;
                    return (
                      <div
                        key={k.circuit_id}
                        className="flex items-center justify-between rounded-md border border-zinc-200 bg-white px-2.5 py-1.5 text-xs"
                      >
                        <div className="min-w-0 pr-2">
                          <div className="flex items-center gap-1.5">
                            <span
                              className={`h-1.5 w-1.5 shrink-0 rounded-full ${
                                hasAlert ? "bg-rose-600" : "bg-emerald-600"
                              }`}
                            />
                            <span className="truncate font-medium text-zinc-900">{k.dwg_code}</span>
                          </div>
                          <div className="mt-0.5 truncate pl-3 text-[10px] text-zinc-500 tabular-nums">
                            Noche {k.night_avg_kw} kW · PF {k.avg_pf}
                          </div>
                        </div>
                        <button
                          type="button"
                          onClick={() => onGenerateWorkOrder(k.circuit_id)}
                          className="inline-flex shrink-0 items-center gap-1 rounded border border-zinc-200 bg-white px-2 py-1 text-[10px] font-medium text-zinc-700 hover:bg-zinc-950 hover:text-white"
                        >
                          <Send className="h-2.5 w-2.5" />
                          <span>Orden</span>
                        </button>
                      </div>
                    );
                  })}
                </div>
              </div>
            );
          })}
        </div>
      </section>

      {/* Alertas Auditadas & Pareto */}
      <section className="rounded-xl border border-zinc-200 bg-white p-5 shadow-2xs">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            {tab === "alerts" ? (
              <Flame className="h-4 w-4 text-rose-600" />
            ) : (
              <Cpu className="h-4 w-4 text-[#0052CC]" />
            )}
            <h2 className="text-sm font-semibold tracking-tight text-zinc-950">
              {tab === "alerts"
                ? "Alertas Auditadas: Sistémicas vs. Eventos Puntuales"
                : "Pareto de Circuitos — Consumo Económico Mensual"}
            </h2>
          </div>

          <div className="flex rounded-md border border-zinc-200 bg-zinc-50 p-0.5 text-xs">
            <button
              type="button"
              onClick={() => setTab("alerts")}
              className={`rounded px-2.5 py-1 text-xs font-medium transition ${
                tab === "alerts"
                  ? "bg-white text-zinc-950 shadow-2xs"
                  : "text-zinc-500 hover:text-zinc-950"
              }`}
            >
              Alertas ({visibleAnomalies.length})
            </button>
            <button
              type="button"
              onClick={() => setTab("pareto")}
              className={`rounded px-2.5 py-1 text-xs font-medium transition ${
                tab === "pareto"
                  ? "bg-white text-zinc-950 shadow-2xs"
                  : "text-zinc-500 hover:text-zinc-950"
              }`}
            >
              Pareto Circuitos
            </button>
          </div>
        </div>

        {tab === "alerts" ? (
          <div className="mt-4 divide-y divide-zinc-200 rounded-lg border border-zinc-200">
            {visibleAnomalies.map((a) => {
              const isSystemic = a.category === "SISTEMICO";
              const scopeLabel = a.billing_scope === "MENSUAL" ? "/mes" : " (evento)";
              return (
                <div
                  key={a.anomaly_id}
                  className="flex flex-wrap items-start justify-between gap-3 bg-white p-3.5 first:rounded-t-lg last:rounded-b-lg"
                >
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span
                        className={`rounded border px-1.5 py-0.5 text-[10px] font-medium ${
                          isSystemic
                            ? "border-amber-200 bg-amber-50 text-amber-800"
                            : "border-rose-200 bg-rose-50 text-rose-700"
                        }`}
                      >
                        {isSystemic ? "PROBLEMA SISTÉMICO" : "INCIDENCIA PUNTUAL"}
                      </span>
                      <code className="rounded bg-zinc-100 px-1.5 py-0.5 font-mono text-[10px] font-medium text-zinc-800">
                        {a.dwg_code}
                      </code>
                      <span className="text-[11px] text-zinc-500">
                        {a.event_date} · {a.time_window}
                      </span>
                    </div>
                    <h3 className="mt-1.5 text-xs font-semibold text-zinc-950">{a.title}</h3>
                    <p className="mt-0.5 text-xs leading-relaxed text-zinc-600">
                      {a.business_summary}
                    </p>
                  </div>

                  <div className="flex shrink-0 flex-col items-end gap-1.5">
                    <span className="text-xs font-semibold text-rose-600 tabular-nums">
                      {formatPEN(a.est_impact_pen)}
                      <span className="font-normal text-zinc-500">{scopeLabel}</span>
                    </span>
                    <button
                      type="button"
                      onClick={() => onGenerateWorkOrder(a.anomaly_id)}
                      className="inline-flex items-center gap-1 rounded-md bg-zinc-950 px-2.5 py-1 text-[11px] font-medium text-white transition hover:bg-zinc-800"
                    >
                      <Send className="h-3 w-3" />
                      <span>Orden WhatsApp →</span>
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        ) : (
          <div className="mt-4 space-y-2.5">
            {subcircuits.map((c) => {
              const pct = Math.max(Math.round((c.est_cost_pen / maxCost) * 100), 6);
              const badPf = c.avg_pf > 0 && c.avg_pf < 0.85;
              const highNight = c.night_avg_kw >= 3.0;
              return (
                <div
                  key={c.circuit_id}
                  className="rounded-lg border border-zinc-200 bg-zinc-50/60 p-3"
                >
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="text-xs font-semibold text-zinc-950">
                          {c.friendly_name}
                        </span>
                        <code className="rounded bg-zinc-200/80 px-1.5 py-0.5 font-mono text-[10px] font-medium text-zinc-700">
                          {c.dwg_code}
                        </code>
                        {badPf && (
                          <span className="rounded border border-amber-200 bg-amber-50 px-1.5 py-0.5 text-[10px] font-medium text-amber-800">
                            Reactiva PF {c.avg_pf}
                          </span>
                        )}
                        {highNight && (
                          <span className="rounded border border-rose-200 bg-rose-50 px-1.5 py-0.5 text-[10px] font-medium text-rose-700">
                            Carga Nocturna
                          </span>
                        )}
                      </div>
                      <p className="mt-0.5 text-[11px] text-zinc-500 tabular-nums">
                        {c.area_negocio} · Noche: {c.night_avg_kw} kW · Pico HP: {c.peak_hp_kw} kW
                      </p>
                    </div>

                    <div className="flex shrink-0 items-center gap-2.5">
                      <span className="text-right text-xs font-semibold text-zinc-950 tabular-nums">
                        {formatPEN(c.est_cost_pen)}
                        <span className="font-normal text-zinc-500">/mes</span>
                      </span>
                      <button
                        type="button"
                        onClick={() => onGenerateWorkOrder(c.circuit_id)}
                        className="inline-flex items-center gap-1 rounded-md border border-zinc-200 bg-white px-2.5 py-1 text-[11px] font-medium text-zinc-800 transition hover:bg-zinc-950 hover:text-white"
                      >
                        <Wrench className="h-3 w-3" />
                        <span>Orden</span>
                      </button>
                    </div>
                  </div>
                  <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-zinc-200">
                    <div
                      className="h-full rounded-full bg-[#0052CC]"
                      style={{ width: `${pct}%` }}
                    />
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>
    </div>
  );
}
