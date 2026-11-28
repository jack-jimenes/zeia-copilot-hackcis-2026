"use client";

import { useState } from "react";
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ReferenceArea,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { Info } from "lucide-react";
import { formatPEN } from "@/lib/api";
import type {
  ForensicBreakdown,
  Forecast30d,
  HourlyPoint,
} from "@/lib/types";

interface ForensicChartProps {
  monthly: ForensicBreakdown[];
  current: ForensicBreakdown;
  hourly: HourlyPoint[];
  forecast: Forecast30d;
}

export function ForensicChart({
  monthly,
  current,
  hourly,
  forecast,
}: ForensicChartProps) {
  const [tab, setTab] = useState<"forensic" | "hourly" | "forecast">("forensic");

  const monthlyChartData = monthly.map((m) => ({
    label: m.label,
    "Base Abr (S/)": Math.round(m.base_bill_pen),
    "Alza Mercado (S/)": Math.max(Math.round(m.efecto_mercado_pen), 0),
    "Desperdicio Recuperable (S/)": Math.round(m.desperdicio_total_pen),
    "Total Factura (S/)": Math.round(m.total_bill_pen),
    "Consumo Medidor (MWh)": Math.round(m.medidor_kwh / 1000),
  }));

  return (
    <section className="rounded-2xl border border-slate-800 bg-slate-900/75 p-4 sm:p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold text-white">
            Auditoría Forense, Perfil 24h y Proyección de Cierre
          </h2>
          <p className="text-xs text-slate-400">
            Separa lo que cobra el mercado externo de lo que está bajo control operativo en tienda.
          </p>
        </div>

        <div className="flex rounded-xl border border-slate-800 bg-slate-950 p-1 text-xs">
          {[
            { id: "forensic", label: "Mercado vs. Desperdicio" },
            { id: "hourly", label: "Perfil 24h (Noche / Punta)" },
            { id: "forecast", label: "Proyección 30 Días" },
          ].map((item) => (
            <button
              key={item.id}
              type="button"
              onClick={() => setTab(item.id as typeof tab)}
              className={`rounded-lg px-3 py-1.5 font-medium transition ${
                tab === item.id
                  ? "bg-emerald-500 text-slate-950"
                  : "text-slate-300 hover:text-white"
              }`}
            >
              {item.label}
            </button>
          ))}
        </div>
      </div>

      <div className="mt-4 h-[290px] w-full">
        {tab === "forensic" && (
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={monthlyChartData} margin={{ top: 10, right: 12, left: 4, bottom: 0 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
              <XAxis dataKey="label" stroke="#94a3b8" fontSize={12} />
              <YAxis
                stroke="#94a3b8"
                fontSize={11}
                tickFormatter={(v) => `S/${Math.round(Number(v) / 1000)}k`}
              />
              <Tooltip
                contentStyle={{
                  backgroundColor: "#0f172a",
                  borderColor: "#334155",
                  borderRadius: "12px",
                  fontSize: "12px",
                }}
                formatter={(value) => formatPEN(Number(value ?? 0))}
              />
              <Legend wrapperStyle={{ fontSize: "12px" }} />
              <Bar dataKey="Total Factura (S/)" fill="#38bdf8" radius={[6, 6, 0, 0]} />
              <Bar dataKey="Alza Mercado (S/)" fill="#f59e0b" radius={[6, 6, 0, 0]} />
              <Bar dataKey="Desperdicio Recuperable (S/)" fill="#f43f5e" radius={[6, 6, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        )}

        {tab === "hourly" && (
          <ResponsiveContainer width="100%" height="100%">
            <AreaChart data={hourly} margin={{ top: 10, right: 12, left: 4, bottom: 0 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
              <ReferenceArea x1="00:00" x2="06:00" fill="#f43f5e" fillOpacity={0.12} />
              <ReferenceArea x1="18:00" x2="22:00" fill="#f59e0b" fillOpacity={0.12} />
              <XAxis dataKey="hour" stroke="#94a3b8" fontSize={11} interval={2} />
              <YAxis stroke="#94a3b8" fontSize={11} unit=" kW" />
              <Tooltip
                contentStyle={{
                  backgroundColor: "#0f172a",
                  borderColor: "#334155",
                  borderRadius: "12px",
                  fontSize: "12px",
                }}
              />
              <Legend wrapperStyle={{ fontSize: "12px" }} />
              <Area
                type="monotone"
                dataKey="hvac_kw"
                name="Climatización (HVAC)"
                stackId="1"
                stroke="#38bdf8"
                fill="#38bdf8"
                fillOpacity={0.45}
              />
              <Area
                type="monotone"
                dataKey="tg_tr1_kw"
                name="Iluminación (TG-TR1)"
                stackId="1"
                stroke="#fb7185"
                fill="#fb7185"
                fillOpacity={0.55}
              />
              <Area
                type="monotone"
                dataKey="tge_tr1_kw"
                name="Servicios y Fuerza (TGE-TR1)"
                stackId="1"
                stroke="#a78bfa"
                fill="#a78bfa"
                fillOpacity={0.45}
              />
            </AreaChart>
          </ResponsiveContainer>
        )}

        {tab === "forecast" && (
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={forecast.series} margin={{ top: 10, right: 12, left: 4, bottom: 0 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
              <XAxis dataKey="date" stroke="#94a3b8" fontSize={11} interval={4} />
              <YAxis
                stroke="#94a3b8"
                fontSize={11}
                tickFormatter={(v) => `S/${Math.round(Number(v) / 1000)}k`}
              />
              <Tooltip
                contentStyle={{
                  backgroundColor: "#0f172a",
                  borderColor: "#334155",
                  borderRadius: "12px",
                  fontSize: "12px",
                }}
                formatter={(value) => formatPEN(Number(value ?? 0))}
              />
              <Legend wrapperStyle={{ fontSize: "12px" }} />
              <Line
                type="monotone"
                dataKey="baseline_cum_pen"
                name="Proyección Sin Intervención (S/)"
                stroke="#f43f5e"
                strokeWidth={2.5}
                dot={false}
              />
              <Line
                type="monotone"
                dataKey="optimized_cum_pen"
                name="Proyección Con Simulador (S/)"
                stroke="#10b981"
                strokeWidth={2.5}
                dot={false}
              />
            </LineChart>
          </ResponsiveContainer>
        )}
      </div>

      {/* Barra de transparencia de sub-medición */}
      <div className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-800/80 bg-slate-950/70 px-3.5 py-2.5 text-xs">
        <div className="flex items-center gap-2 text-slate-300">
          <Info className="h-4 w-4 shrink-0 text-sky-400" />
          <span>
            <strong>Cobertura de Medición ({current.label}):</strong>{" "}
            <span className="text-emerald-300">{current.covered_pct}% sub-medido</span> (
            {(current.sum3_kwh / 1000).toFixed(1)} MWh en 3 alimentadores) +{" "}
            <span className="text-slate-400">
              {current.unmetered_pct}% Cargas No Sub-medidas
            </span>{" "}
            ({(current.unmetered_kwh / 1000).toFixed(1)} MWh) ={" "}
            {(current.medidor_kwh / 1000).toFixed(1)} MWh medidor Kallpa.
          </span>
        </div>
        {tab === "forecast" && (
          <span className="font-semibold text-emerald-300">
            Ahorro proyectado 30d: {formatPEN(forecast.projected_savings_30d_pen)}
          </span>
        )}
      </div>
    </section>
  );
}
