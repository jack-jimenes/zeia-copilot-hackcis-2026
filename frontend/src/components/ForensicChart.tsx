"use client";

import { useState } from "react";
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ReferenceArea,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { Info, Send, Zap } from "lucide-react";
import { formatPEN } from "@/lib/api";
import type {
  CircuitPareto,
  ForensicBreakdown,
  Forecast30d,
  HourlyPoint,
} from "@/lib/types";
import { PeakGuardReplay } from "@/components/PeakGuardReplay";

interface ForensicChartProps {
  monthly: ForensicBreakdown[];
  current: ForensicBreakdown;
  hourly: HourlyPoint[];
  forecast: Forecast30d;
  circuits: CircuitPareto[];
  tc: number;
  onGenerateWorkOrder: (targetId: string) => void;
  onOpenUnifilarModal: () => void;
}

export function ForensicChart({
  monthly,
  current,
  hourly,
  forecast,
  circuits,
  tc,
  onGenerateWorkOrder,
  onOpenUnifilarModal,
}: ForensicChartProps) {
  const [tab, setTab] = useState<"forensic" | "peakguard" | "unifilar" | "hourly" | "forecast">("forensic");

  const monthlyChartData = monthly.map((m) => ({
    label: m.label,
    "Base Operativa (S/)": Math.round(m.base_operativa_pen),
    "Alza Mercado Externo (S/)": Math.max(Math.round(m.efecto_mercado_pen), 0),
    "Desperdicio Recuperable (S/)": Math.round(m.desperdicio_total_pen),
  }));

  const feeders = circuits.filter((c) => c.level === "feeder");
  const byParent = (parentId: string) =>
    circuits.filter((c) => c.level === "subcircuit" && c.parent_id === parentId);

  return (
    <section className="flex h-full flex-col justify-between rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
      <div>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-sm font-semibold text-slate-900">
              Inteligencia Forense, Peak-Guard y Gemelo Unifilar
            </h2>
            <p className="text-xs text-slate-500">
              Auditado contra recibos Kallpa + telemetría 15-min de Salaverry.
            </p>
          </div>

          <div className="flex flex-wrap rounded-xl border border-slate-200 bg-slate-100 p-1 text-[11px]">
            {[
              { id: "forensic", label: "Mercado vs. Desperdicio" },
              { id: "peakguard", label: "⚡ Peak-Guard Replay" },
              { id: "unifilar", label: "Gemelo Unifilar" },
              { id: "hourly", label: "Perfil 24h" },
              { id: "forecast", label: "Forecast 30d" },
            ].map((item) => (
              <button
                key={item.id}
                type="button"
                onClick={() => setTab(item.id as typeof tab)}
                className={`rounded-lg px-2.5 py-1.5 font-semibold transition ${
                  tab === item.id
                    ? "bg-[#0B1F3A] text-white shadow-xs"
                    : "text-slate-600 hover:text-slate-900"
                }`}
              >
                {item.label}
              </button>
            ))}
          </div>
        </div>

        <div className="mt-4">
          {tab === "forensic" && (
            <div className="h-[275px] w-full">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={monthlyChartData} margin={{ top: 10, right: 12, left: 4, bottom: 0 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                  <XAxis dataKey="label" stroke="#64748b" fontSize={12} />
                  <YAxis
                    stroke="#64748b"
                    fontSize={11}
                    tickFormatter={(v) => `S/${Math.round(Number(v) / 1000)}k`}
                  />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: "#ffffff",
                      borderColor: "#cbd5e1",
                      borderRadius: "12px",
                      fontSize: "12px",
                      color: "#0f172a",
                    }}
                    formatter={(value) => formatPEN(Number(value ?? 0))}
                  />
                  <Legend wrapperStyle={{ fontSize: "12px" }} />
                  <Bar dataKey="Base Operativa (S/)" stackId="bill" fill="#1D4ED8" />
                  <Bar dataKey="Alza Mercado Externo (S/)" stackId="bill" fill="#D97706" />
                  <Bar dataKey="Desperdicio Recuperable (S/)" stackId="bill" fill="#E11D48" radius={[6, 6, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}

          {tab === "peakguard" && (
            <PeakGuardReplay tc={tc} onTriggerWorkOrder={onGenerateWorkOrder} />
          )}

          {tab === "unifilar" && (
            <div className="space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-blue-200 bg-blue-50/60 px-3 py-2 text-xs">
                <span className="font-medium text-blue-950">
                  <strong>Medidor Kallpa 0000000</strong> ({current.covered_pct}% sub-medido en 3 tableros + {current.unmetered_pct}% cargas generales)
                </span>
                <button
                  type="button"
                  onClick={onOpenUnifilarModal}
                  className="rounded-lg bg-[#0B1F3A] px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-slate-800"
                >
                  Ampliar Plano / AutoCAD →
                </button>
              </div>
              <div className="grid grid-cols-1 gap-2.5 md:grid-cols-3">
                {feeders.map((feeder) => {
                  const kids = byParent(feeder.circuit_id).slice(0, 4);
                  return (
                    <div key={feeder.circuit_id} className="rounded-xl border border-slate-200 bg-slate-50/70 p-2.5">
                      <div className="flex items-center justify-between border-b border-slate-200 pb-1.5 text-[11px]">
                        <code className="rounded bg-blue-100 px-1.5 py-0.5 font-mono font-bold text-blue-900">
                          {feeder.dwg_code}
                        </code>
                        <span className="font-bold text-slate-900 tabular-nums">
                          {formatPEN(feeder.est_cost_pen)}/mes
                        </span>
                      </div>
                      <div className="mt-1.5 space-y-1.5">
                        {kids.map((k) => {
                          const hasAlert = (k.avg_pf > 0 && k.avg_pf < 0.85) || k.night_avg_kw >= 3;
                          return (
                            <div
                              key={k.circuit_id}
                              className={`flex items-center justify-between rounded-lg border px-2 py-1.5 text-[11px] ${
                                hasAlert ? "border-rose-200 bg-rose-50/80" : "border-slate-200 bg-white"
                              }`}
                            >
                              <div className="min-w-0 pr-2">
                                <div className="truncate font-semibold text-slate-900">{k.dwg_code}</div>
                                <div className="truncate text-[10px] text-slate-500">
                                  Noche {k.night_avg_kw} kW · PF {k.avg_pf}
                                </div>
                              </div>
                              <button
                                type="button"
                                onClick={() => onGenerateWorkOrder(k.circuit_id)}
                                className="inline-flex shrink-0 items-center gap-0.5 rounded bg-emerald-600 px-1.5 py-0.5 text-[10px] font-semibold text-white hover:bg-emerald-700"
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
            </div>
          )}

          {tab === "hourly" && (
            <div className="h-[275px] w-full">
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={hourly} margin={{ top: 22, right: 12, left: 4, bottom: 0 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                  <ReferenceArea x1="00:00" x2="07:00" fill="#E11D48" fillOpacity={0.1} />
                  <ReferenceLine
                    x="03:00"
                    stroke="transparent"
                    label={{ value: "Noche (00–07h)", position: "insideTop", fill: "#be123c", fontSize: 10, fontWeight: 600 }}
                  />
                  <ReferenceArea
                    x1="18:00"
                    x2="22:00"
                    fill="#D97706"
                    fillOpacity={0.12}
                    label={{ value: "Hora Punta (18–23h)", position: "insideTop", fill: "#b45309", fontSize: 10, fontWeight: 600 }}
                  />
                  <XAxis dataKey="hour" stroke="#64748b" fontSize={11} interval={2} />
                  <YAxis stroke="#64748b" fontSize={11} unit=" kW" />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: "#ffffff",
                      borderColor: "#cbd5e1",
                      borderRadius: "12px",
                      fontSize: "12px",
                      color: "#0f172a",
                    }}
                  />
                  <Legend wrapperStyle={{ fontSize: "12px" }} />
                  <Area type="monotone" dataKey="hvac_kw" name="Climatización (HVAC)" stackId="1" stroke="#1D4ED8" fill="#3B82F6" fillOpacity={0.35} />
                  <Area type="monotone" dataKey="tg_tr1_kw" name="Iluminación (TG-TR1)" stackId="1" stroke="#E11D48" fill="#FB7185" fillOpacity={0.45} />
                  <Area type="monotone" dataKey="tge_tr1_kw" name="Servicios y Fuerza (TGE-TR1)" stackId="1" stroke="#7C3AED" fill="#A78BFA" fillOpacity={0.35} />
                </AreaChart>
              </ResponsiveContainer>
            </div>
          )}

          {tab === "forecast" && (
            <div className="h-[275px] w-full">
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={forecast.series} margin={{ top: 10, right: 12, left: 4, bottom: 0 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                  <XAxis dataKey="date" stroke="#64748b" fontSize={11} interval={4} />
                  <YAxis stroke="#64748b" fontSize={11} tickFormatter={(v) => `S/${Math.round(Number(v) / 1000)}k`} />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: "#ffffff",
                      borderColor: "#cbd5e1",
                      borderRadius: "12px",
                      fontSize: "12px",
                      color: "#0f172a",
                    }}
                    formatter={(value) => formatPEN(Number(value ?? 0))}
                  />
                  <Legend wrapperStyle={{ fontSize: "12px" }} />
                  <Area type="monotone" dataKey="baseline_cum_pen" name="Proyección Sin Intervención (S/)" stroke="#E11D48" fill="#FFE4E6" fillOpacity={0.55} strokeWidth={2.5} />
                  <Area type="monotone" dataKey="optimized_cum_pen" name="Proyección Con Simulador (S/)" stroke="#059669" fill="#D1FAE5" fillOpacity={0.75} strokeWidth={2.5} />
                </AreaChart>
              </ResponsiveContainer>
            </div>
          )}
        </div>
      </div>

      {/* Strip inferior de Desperdicio Recuperable + Transparencia */}
      <div className="mt-3 space-y-2.5">
        <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
          <div className="flex items-center justify-between rounded-xl border border-rose-200 bg-rose-50/70 px-3 py-1.5 text-xs">
            <span className="font-medium text-rose-900">Desperdicio Nocturno</span>
            <strong className="font-bold text-rose-700 tabular-nums">
              {formatPEN(current.desperdicio_nocturno_pen)}/mes
            </strong>
          </div>
          <div className="flex items-center justify-between rounded-xl border border-amber-200 bg-amber-50/70 px-3 py-1.5 text-xs">
            <span className="font-medium text-amber-900">Picos Hora Punta</span>
            <strong className="font-bold text-amber-700 tabular-nums">
              {formatPEN(current.desperdicio_picos_hp_pen)}/mes
            </strong>
          </div>
          <div className="flex items-center justify-between rounded-xl border border-slate-200 bg-slate-100/80 px-3 py-1.5 text-xs">
            <span className="font-medium text-slate-700">Multa Reactiva</span>
            <strong className="font-bold text-slate-900 tabular-nums">
              {formatPEN(current.desperdicio_reactiva_pen)}/mes
            </strong>
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-[11px]">
          <div className="flex items-center gap-1.5 text-slate-600">
            <Info className="h-3.5 w-3.5 shrink-0 text-blue-700" />
            <span>
              <strong className="text-slate-900">Cobertura ({current.label}):</strong>{" "}
              <strong className="text-emerald-700">{current.covered_pct}% sub-medido</strong> +{" "}
              {current.unmetered_pct}% Cargas No Sub-medidas = {(current.medidor_kwh / 1000).toFixed(1)} MWh Kallpa.
            </span>
          </div>
          {tab === "forecast" ? (
            <span className="rounded-full bg-emerald-100 px-2.5 py-0.5 font-semibold text-emerald-800 tabular-nums">
              -{formatPEN(forecast.projected_savings_30d_pen)} ahorrados en 30d
            </span>
          ) : tab !== "peakguard" ? (
            <button
              type="button"
              onClick={() => setTab("peakguard")}
              className="inline-flex items-center gap-1 font-semibold text-emerald-700 hover:underline"
            >
              <Zap className="h-3 w-3" />
              <span>Ver Replay Peak-Guard →</span>
            </button>
          ) : null}
        </div>
      </div>
    </section>
  );
}
