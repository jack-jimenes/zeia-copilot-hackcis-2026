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
import { Info } from "lucide-react";
import { formatPEN } from "@/lib/api";
import { PeakGuardReplay } from "@/components/PeakGuardReplay";
import type { ForensicBreakdown, Forecast30d, HourlyPoint } from "@/lib/types";

interface ForensicChartProps {
  monthly: ForensicBreakdown[];
  current: ForensicBreakdown;
  hourly: HourlyPoint[];
  forecast: Forecast30d;
  tc: number;
  siteId: string;
  onNavigateSimulator: () => void;
}

export function ForensicChart({
  monthly,
  current,
  hourly,
  forecast,
  tc,
  siteId,
  onNavigateSimulator,
}: ForensicChartProps) {
  const [tab, setTab] = useState<"forensic" | "hourly" | "forecast" | "replay">("forensic");

  const monthlyChartData = monthly.map((m) => ({
    label: m.label,
    "Consumo base normal (S/)": Math.round(m.base_operativa_pen),
    "Subida tarifa externa (S/)": Math.max(Math.round(m.efecto_mercado_pen), 0),
    "Gasto evitable en tienda (S/)": Math.round(m.desperdicio_total_pen),
  }));

  return (
    <section className="flex h-full flex-col justify-between rounded-xl border border-zinc-200 bg-white p-5 shadow-2xs">
      <div>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold tracking-tight text-zinc-950">
              Análisis Financiero y Operativo de la Tienda
            </h2>
            <p className="mt-0.5 text-xs text-zinc-500">
              Diferencia entre alza tarifaria externa y gasto evitable interno.
            </p>
          </div>

          <div className="flex flex-wrap rounded-md border border-zinc-200 bg-zinc-50 p-0.5 text-[11px]">
            {[
              { id: "forensic", label: "¿Por qué subió la factura?" },
              { id: "hourly", label: "Por hora del día" },
              { id: "forecast", label: "Proyección 30 días" },
              { id: "replay", label: "Control 15-min" },
            ].map((item) => (
              <button
                key={item.id}
                type="button"
                onClick={() => setTab(item.id as typeof tab)}
                className={`rounded px-2.5 py-1 font-medium transition ${
                  tab === item.id
                    ? "bg-white text-zinc-950 shadow-2xs"
                    : "text-zinc-500 hover:text-zinc-950"
                }`}
              >
                {item.label}
              </button>
            ))}
          </div>
        </div>

        <div className="mt-4">
          {tab === "forensic" && (
            <div className="h-[290px] w-full">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={monthlyChartData} margin={{ top: 10, right: 12, left: 0, bottom: 0 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#e4e4e7" vertical={false} />
                  <XAxis dataKey="label" stroke="#71717a" fontSize={12} tickLine={false} />
                  <YAxis
                    stroke="#71717a"
                    fontSize={11}
                    tickLine={false}
                    axisLine={false}
                    tickFormatter={(v) => `S/${Math.round(Number(v) / 1000)}k`}
                  />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: "#ffffff",
                      borderColor: "#e4e4e7",
                      borderRadius: "8px",
                      fontSize: "12px",
                      color: "#09090b",
                    }}
                    formatter={(value) => formatPEN(Number(value ?? 0))}
                  />
                  <Legend wrapperStyle={{ fontSize: "12px" }} />
                  <Bar dataKey="Consumo base normal (S/)" stackId="bill" fill="#18181b" />
                  <Bar dataKey="Subida tarifa externa (S/)" stackId="bill" fill="#0052cc" />
                  <Bar
                    dataKey="Gasto evitable en tienda (S/)"
                    stackId="bill"
                    fill="#e11d48"
                    radius={[4, 4, 0, 0]}
                  />
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}

          {tab === "hourly" && (
            <div className="h-[290px] w-full">
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={hourly} margin={{ top: 22, right: 12, left: 0, bottom: 0 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#e4e4e7" vertical={false} />
                  <ReferenceArea x1="00:00" x2="07:00" fill="#e11d48" fillOpacity={0.07} />
                  <ReferenceLine
                    x="03:00"
                    stroke="transparent"
                    label={{
                      value: "Tienda Cerrada (12–7 a.m.)",
                      position: "insideTop",
                      fill: "#be123c",
                      fontSize: 10,
                      fontWeight: 600,
                    }}
                  />
                  <ReferenceArea
                    x1="18:00"
                    x2="22:00"
                    fill="#0052cc"
                    fillOpacity={0.08}
                    label={{
                      value: "Horario Tarifario Caro (6–11 p.m.)",
                      position: "insideTop",
                      fill: "#0052cc",
                      fontSize: 10,
                      fontWeight: 600,
                    }}
                  />
                  <XAxis dataKey="hour" stroke="#71717a" fontSize={11} interval={2} tickLine={false} />
                  <YAxis stroke="#71717a" fontSize={11} unit=" kW" tickLine={false} axisLine={false} />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: "#ffffff",
                      borderColor: "#e4e4e7",
                      borderRadius: "8px",
                      fontSize: "12px",
                      color: "#09090b",
                    }}
                  />
                  <Legend wrapperStyle={{ fontSize: "12px" }} />
                  <Area
                    type="monotone"
                    dataKey="hvac_kw"
                    name="Aire Acondicionado y Ventilación"
                    stackId="1"
                    stroke="#0052cc"
                    fill="#0052cc"
                    fillOpacity={0.22}
                  />
                  <Area
                    type="monotone"
                    dataKey="tg_tr1_kw"
                    name="Iluminación de Tienda (Pisos 1–4)"
                    stackId="1"
                    stroke="#e11d48"
                    fill="#e11d48"
                    fillOpacity={0.24}
                  />
                  <Area
                    type="monotone"
                    dataKey="tge_tr1_kw"
                    name="Cajas, Escaleras y Servicios"
                    stackId="1"
                    stroke="#3f3f46"
                    fill="#71717a"
                    fillOpacity={0.18}
                  />
                </AreaChart>
              </ResponsiveContainer>
            </div>
          )}

          {tab === "forecast" && (
            <div className="h-[290px] w-full">
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={forecast.series} margin={{ top: 10, right: 12, left: 0, bottom: 0 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#e4e4e7" vertical={false} />
                  <XAxis dataKey="date" stroke="#71717a" fontSize={11} interval={4} tickLine={false} />
                  <YAxis
                    stroke="#71717a"
                    fontSize={11}
                    tickLine={false}
                    axisLine={false}
                    tickFormatter={(v) => `S/${Math.round(Number(v) / 1000)}k`}
                  />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: "#ffffff",
                      borderColor: "#e4e4e7",
                      borderRadius: "8px",
                      fontSize: "12px",
                      color: "#09090b",
                    }}
                    formatter={(value) => formatPEN(Number(value ?? 0))}
                  />
                  <Legend wrapperStyle={{ fontSize: "12px" }} />
                  <Area
                    type="monotone"
                    dataKey="baseline_cum_pen"
                    name="Gasto estimado sin cambios (S/)"
                    stroke="#71717a"
                    fill="#e4e4e7"
                    fillOpacity={0.45}
                    strokeWidth={2}
                  />
                  <Area
                    type="monotone"
                    dataKey="optimized_cum_pen"
                    name="Gasto optimizado con controles Zeia (S/)"
                    stroke="#0052cc"
                    fill="#0052cc"
                    fillOpacity={0.18}
                    strokeWidth={2.5}
                  />
                </AreaChart>
              </ResponsiveContainer>
            </div>
          )}

          {tab === "replay" && (
            <PeakGuardReplay tc={tc} siteId={siteId} compact onNavigateSimulator={onNavigateSimulator} />
          )}
        </div>
      </div>

      {tab !== "replay" && (
        <div className="mt-4 space-y-2.5 border-t border-zinc-100 pt-3.5">
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
            <div className="flex items-center justify-between rounded-lg border border-zinc-200 bg-zinc-50/70 px-3 py-2 text-xs">
              <span className="text-zinc-600">Luz / Cargas de noche</span>
              <strong className="font-semibold text-zinc-950 tabular-nums">
                {formatPEN(current.desperdicio_nocturno_pen)}/mes
              </strong>
            </div>
            <div className="flex items-center justify-between rounded-lg border border-zinc-200 bg-zinc-50/70 px-3 py-2 text-xs">
              <span className="text-zinc-600">Picos de aire (6–11 p.m.)</span>
              <strong className="font-semibold text-zinc-950 tabular-nums">
                {formatPEN(current.desperdicio_picos_hp_pen)}/mes
              </strong>
            </div>
            <div className="flex items-center justify-between rounded-lg border border-zinc-200 bg-zinc-50/70 px-3 py-2 text-xs">
              <span className="text-zinc-600">Multa mensual evitable</span>
              <strong className="font-semibold text-zinc-950 tabular-nums">
                {formatPEN(current.desperdicio_reactiva_pen)}/mes
              </strong>
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-zinc-200 bg-zinc-50 px-3 py-2 text-[11px]">
            <div className="flex items-center gap-1.5 text-zinc-600">
              <Info className="h-3.5 w-3.5 shrink-0 text-[#0052CC]" />
              <span>
                <strong className="font-medium text-zinc-900">
                  Cobertura ({current.label}):
                </strong>{" "}
                <strong className="font-medium text-zinc-900">
                  {current.covered_pct}% medido por áreas
                </strong>{" "}
                + {current.unmetered_pct}% otros equipos sin medidor individual.
              </span>
            </div>
            {tab === "forecast" ? (
              <span className="rounded border border-blue-200 bg-blue-50 px-2 py-0.5 font-medium text-[#0052CC] tabular-nums">
                -{formatPEN(forecast.projected_savings_30d_pen)} ahorrados en 30d
              </span>
            ) : (
              <button
                type="button"
                onClick={() => setTab("replay")}
                className="font-medium text-[#0052CC] hover:underline"
              >
                Ver Replay Control 15-min →
              </button>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
