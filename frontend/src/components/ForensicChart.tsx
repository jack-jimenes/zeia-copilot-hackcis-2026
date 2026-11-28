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
    "Base Operativa (S/)": Math.round(m.base_operativa_pen),
    "Alza Mercado Externo (S/)": Math.max(Math.round(m.efecto_mercado_pen), 0),
    "Desperdicio Recuperable (S/)": Math.round(m.desperdicio_total_pen),
  }));

  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold text-slate-900">
            Auditoría Forense, Perfil 24h y Proyección de Cierre
          </h2>
          <p className="text-xs text-slate-500">
            Composición real de la factura: tarifa externa de mercado vs. desperdicio recuperable en tienda.
          </p>
        </div>

        <div className="flex rounded-xl border border-slate-200 bg-slate-100 p-1 text-xs">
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
                  ? "bg-[#0B1F3A] text-white shadow-xs"
                  : "text-slate-600 hover:text-slate-900"
              }`}
            >
              {item.label}
            </button>
          ))}
        </div>
      </div>

      <div className="mt-4 h-[270px] w-full">
        {tab === "forensic" && (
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
              <Bar dataKey="Base Operativa (S/)" stackId="bill" fill="#1D4ED8" radius={[0, 0, 0, 0]} />
              <Bar dataKey="Alza Mercado Externo (S/)" stackId="bill" fill="#D97706" radius={[0, 0, 0, 0]} />
              <Bar dataKey="Desperdicio Recuperable (S/)" stackId="bill" fill="#E11D48" radius={[6, 6, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        )}

        {tab === "hourly" && (
          <ResponsiveContainer width="100%" height="100%">
            <AreaChart data={hourly} margin={{ top: 22, right: 12, left: 4, bottom: 0 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
              <ReferenceArea
                x1="00:00"
                x2="07:00"
                fill="#E11D48"
                fillOpacity={0.1}
              />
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
              <Area
                type="monotone"
                dataKey="hvac_kw"
                name="Climatización (HVAC)"
                stackId="1"
                stroke="#1D4ED8"
                fill="#3B82F6"
                fillOpacity={0.35}
              />
              <Area
                type="monotone"
                dataKey="tg_tr1_kw"
                name="Iluminación (TG-TR1)"
                stackId="1"
                stroke="#E11D48"
                fill="#FB7185"
                fillOpacity={0.45}
              />
              <Area
                type="monotone"
                dataKey="tge_tr1_kw"
                name="Servicios y Fuerza (TGE-TR1)"
                stackId="1"
                stroke="#7C3AED"
                fill="#A78BFA"
                fillOpacity={0.35}
              />
            </AreaChart>
          </ResponsiveContainer>
        )}

        {tab === "forecast" && (
          <ResponsiveContainer width="100%" height="100%">
            <AreaChart data={forecast.series} margin={{ top: 10, right: 12, left: 4, bottom: 0 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
              <XAxis dataKey="date" stroke="#64748b" fontSize={11} interval={4} />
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
              <Area
                type="monotone"
                dataKey="baseline_cum_pen"
                name="Proyección Sin Intervención (S/)"
                stroke="#E11D48"
                fill="#FFE4E6"
                fillOpacity={0.55}
                strokeWidth={2.5}
              />
              <Area
                type="monotone"
                dataKey="optimized_cum_pen"
                name="Proyección Con Simulador (S/)"
                stroke="#059669"
                fill="#D1FAE5"
                fillOpacity={0.75}
                strokeWidth={2.5}
              />
            </AreaChart>
          </ResponsiveContainer>
        )}
      </div>

      {/* Strip visual de Desperdicio Recuperable del mes seleccionado */}
      <div className="mt-3 grid grid-cols-1 gap-2 sm:grid-cols-3">
        <div className="flex items-center justify-between rounded-xl border border-rose-200 bg-rose-50/70 px-3 py-2 text-xs">
          <span className="font-medium text-rose-900">Desperdicio Nocturno</span>
          <strong className="font-bold text-rose-700 tabular-nums">
            {formatPEN(current.desperdicio_nocturno_pen)}/mes
          </strong>
        </div>
        <div className="flex items-center justify-between rounded-xl border border-amber-200 bg-amber-50/70 px-3 py-2 text-xs">
          <span className="font-medium text-amber-900">Picos Hora Punta</span>
          <strong className="font-bold text-amber-700 tabular-nums">
            {formatPEN(current.desperdicio_picos_hp_pen)}/mes
          </strong>
        </div>
        <div className="flex items-center justify-between rounded-xl border border-slate-200 bg-slate-100/80 px-3 py-2 text-xs">
          <span className="font-medium text-slate-700">Multa Reactiva</span>
          <strong className="font-bold text-slate-900 tabular-nums">
            {formatPEN(current.desperdicio_reactiva_pen)}/mes
          </strong>
        </div>
      </div>

      {/* Barra de transparencia de sub-medición */}
      <div className="mt-3 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-xs">
        <div className="flex items-center gap-2 text-slate-600">
          <Info className="h-4 w-4 shrink-0 text-blue-700" />
          <span>
            <strong className="text-slate-900">Cobertura ({current.label}):</strong>{" "}
            <span className="font-semibold text-emerald-700">{current.covered_pct}% sub-medido</span> (
            {(current.sum3_kwh / 1000).toFixed(1)} MWh) +{" "}
            <span className="text-slate-500">
              {current.unmetered_pct}% Cargas No Sub-medidas
            </span>{" "}
            ({(current.unmetered_kwh / 1000).toFixed(1)} MWh) ={" "}
            <strong className="text-slate-900">{(current.medidor_kwh / 1000).toFixed(1)} MWh</strong> medidor Kallpa.
          </span>
        </div>
        {tab === "forecast" && (
          <span className="rounded-full bg-emerald-100 px-3 py-1 font-semibold text-emerald-800 tabular-nums">
            -{formatPEN(forecast.projected_savings_30d_pen)} ahorrados en 30d
          </span>
        )}
      </div>
    </section>
  );
}
