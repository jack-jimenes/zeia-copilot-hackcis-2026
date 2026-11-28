"use client";

import { useId } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { FileCheck2, Send, SlidersHorizontal } from "lucide-react";
import { formatPEN } from "@/lib/api";
import type { SimulationResult } from "@/lib/types";

interface PeakShavingSimProps {
  peakShavingKw: number;
  nightReductionPct: number;
  reactiveFixPct: number;
  numSites: number;
  onChange: (next: {
    peakShavingKw?: number;
    nightReductionPct?: number;
    reactiveFixPct?: number;
    numSites?: number;
  }) => void;
  simulation: SimulationResult | null;
  onOpenBusinessCase: () => void;
  onGenerateWorkOrder: (targetId: string) => void;
}

const SITE_PRESETS = [1, 10, 50, 150];

const SCENARIO_PRESETS = [
  {
    id: "pilot",
    label: "Piloto Salaverry (1 sede)",
    peakShavingKw: 45,
    nightReductionPct: 80,
    reactiveFixPct: 100,
    numSites: 1,
  },
  {
    id: "chain",
    label: "Cadena Retail (10 sedes)",
    peakShavingKw: 45,
    nightReductionPct: 80,
    reactiveFixPct: 100,
    numSites: 10,
  },
  {
    id: "corp",
    label: "Corporativo (50 sedes)",
    peakShavingKw: 65,
    nightReductionPct: 90,
    reactiveFixPct: 100,
    numSites: 50,
  },
];

export function PeakShavingSim({
  peakShavingKw,
  nightReductionPct,
  reactiveFixPct,
  numSites,
  onChange,
  simulation,
  onOpenBusinessCase,
  onGenerateWorkOrder,
}: PeakShavingSimProps) {
  const swPeakId = useId();
  const swNightId = useId();
  const swReactId = useId();

  const b1 = simulation?.breakdown_1_site;
  const multi = simulation?.multi_site;
  const currentBill = b1 ? b1.simulated_bill_pen + b1.monthly_savings_pen : 0;
  const compareData = b1
    ? [
        { name: "Factura Actual", amount: Math.round(currentBill), fill: "#18181b" },
        { name: "Factura Optimizada", amount: Math.round(b1.simulated_bill_pen), fill: "#0052cc" },
      ]
    : [];

  return (
    <div className="space-y-4">
      <section className="rounded-xl border border-zinc-200 bg-white p-5 shadow-2xs">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-zinc-100 pb-4">
          <div>
            <div className="flex items-center gap-2">
              <SlidersHorizontal className="h-4 w-4 text-[#0052CC]" />
              <h2 className="text-sm font-semibold tracking-tight text-zinc-950">
                Simulador por Tableros Eléctricos + Escalamiento Multi-Sede
              </h2>
              <span className="rounded border border-blue-200 bg-blue-50 px-2 py-0.5 text-[10px] font-medium text-[#0052CC] whitespace-nowrap">
                PROYECCIÓN · POR VALIDAR
              </span>
            </div>
            <p className="mt-0.5 text-xs text-zinc-500">
              Activa intervenciones reales sobre los tableros de Salaverry y proyecta su impacto comercial en cadena.
            </p>
          </div>

          {/* Presets 1 clic */}
          <div className="flex flex-wrap items-center gap-1.5">
            {SCENARIO_PRESETS.map((p) => (
              <button
                key={p.id}
                type="button"
                onClick={() =>
                  onChange({
                    peakShavingKw: p.peakShavingKw,
                    nightReductionPct: p.nightReductionPct,
                    reactiveFixPct: p.reactiveFixPct,
                    numSites: p.numSites,
                  })
                }
                className="rounded-md border border-zinc-200 bg-zinc-50 px-2.5 py-1 text-[11px] font-medium text-zinc-700 transition hover:border-zinc-400 hover:bg-white hover:text-zinc-950"
              >
                {p.label}
              </button>
            ))}
          </div>
        </div>

        <div className="mt-5 grid grid-cols-1 gap-5 lg:grid-cols-12">
          {/* Controles por tablero */}
          <div className="space-y-3 lg:col-span-7">
            {/* Tablero 1: CHILL1 + CHILL2 */}
            <div className="rounded-lg border border-zinc-200 bg-zinc-50/50 p-3.5">
              <div className="flex items-center justify-between gap-3">
                <label htmlFor={swPeakId} className="cursor-pointer">
                  <span className="block text-xs font-semibold text-zinc-950">
                    1. Enclavamiento CHILL1 + CHILL2 (TG-TR2 · 18:00–23:00 h)
                  </span>
                  <span className="text-[11px] text-zinc-500">
                    Bloquea arranque simultáneo en Hora Punta · Ahorro:{" "}
                    <strong className="font-medium text-zinc-900 tabular-nums">
                      {b1 ? formatPEN(b1.peak_savings_pen) : "—"}/mes
                    </strong>
                  </span>
                </label>
                <input
                  id={swPeakId}
                  type="checkbox"
                  role="switch"
                  {...({ switch: "" } as Record<string, string>)}
                  checked={peakShavingKw > 0}
                  onChange={(e) => onChange({ peakShavingKw: e.target.checked ? 45 : 0 })}
                  className="zeia-switch shrink-0"
                />
              </div>
              {peakShavingKw > 0 && (
                <div className="mt-2.5 flex items-center gap-3 border-t border-zinc-200/80 pt-2">
                  <input
                    type="range"
                    aria-label="Kilowatts recortados en Hora Punta"
                    min={5}
                    max={120}
                    step={5}
                    value={peakShavingKw}
                    onChange={(e) => onChange({ peakShavingKw: Number(e.target.value) })}
                    className="zeia-slider flex-1"
                  />
                  <span className="w-16 text-right font-mono text-xs font-semibold text-[#0052CC] tabular-nums">
                    -{peakShavingKw} kW
                  </span>
                </div>
              )}
            </div>

            {/* Tablero 2: TD-A2 / TG-TR1 */}
            <div className="rounded-lg border border-zinc-200 bg-zinc-50/50 p-3.5">
              <div className="flex items-center justify-between gap-3">
                <label htmlFor={swNightId} className="cursor-pointer">
                  <span className="block text-xs font-semibold text-zinc-950">
                    2. Corte Horario Puertas Cerradas (TG-TR1 / TD-A2 · 00:00–07:00 h)
                  </span>
                  <span className="text-[11px] text-zinc-500">
                    Apagado automático iluminación nocturna · Ahorro:{" "}
                    <strong className="font-medium text-zinc-900 tabular-nums">
                      {b1 ? formatPEN(b1.night_savings_pen) : "—"}/mes
                    </strong>
                  </span>
                </label>
                <input
                  id={swNightId}
                  type="checkbox"
                  role="switch"
                  {...({ switch: "" } as Record<string, string>)}
                  checked={nightReductionPct > 0}
                  onChange={(e) => onChange({ nightReductionPct: e.target.checked ? 80 : 0 })}
                  className="zeia-switch shrink-0"
                />
              </div>
              {nightReductionPct > 0 && (
                <div className="mt-2.5 flex items-center gap-3 border-t border-zinc-200/80 pt-2">
                  <input
                    type="range"
                    aria-label="Porcentaje de reducción nocturna"
                    min={10}
                    max={100}
                    step={5}
                    value={nightReductionPct}
                    onChange={(e) => onChange({ nightReductionPct: Number(e.target.value) })}
                    className="zeia-slider flex-1"
                  />
                  <span className="w-16 text-right font-mono text-xs font-semibold text-[#0052CC] tabular-nums">
                    {nightReductionPct}%
                  </span>
                </div>
              )}
            </div>

            {/* Tablero 3: Banco Condensadores / TF-VM */}
            <div className="rounded-lg border border-zinc-200 bg-zinc-50/50 p-3.5">
              <div className="flex items-center justify-between gap-3">
                <label htmlFor={swReactId} className="cursor-pointer">
                  <span className="block text-xs font-semibold text-zinc-950">
                    3. Compensación Banco Condensadores & TF-VM (TG-TR2 / TD-FE)
                  </span>
                  <span className="text-[11px] text-zinc-500">
                    Corrige factor de potencia (0.14–0.45) · Ahorro:{" "}
                    <strong className="font-medium text-zinc-900 tabular-nums">
                      {b1 ? formatPEN(b1.reactive_savings_pen) : "—"}/mes
                    </strong>
                  </span>
                </label>
                <input
                  id={swReactId}
                  type="checkbox"
                  role="switch"
                  {...({ switch: "" } as Record<string, string>)}
                  checked={reactiveFixPct > 0}
                  onChange={(e) => onChange({ reactiveFixPct: e.target.checked ? 100 : 0 })}
                  className="zeia-switch shrink-0"
                />
              </div>
              {reactiveFixPct > 0 && (
                <div className="mt-2.5 flex items-center gap-3 border-t border-zinc-200/80 pt-2">
                  <input
                    type="range"
                    aria-label="Porcentaje de corrección reactiva"
                    min={10}
                    max={100}
                    step={10}
                    value={reactiveFixPct}
                    onChange={(e) => onChange({ reactiveFixPct: Number(e.target.value) })}
                    className="zeia-slider flex-1"
                  />
                  <span className="w-16 text-right font-mono text-xs font-semibold text-[#0052CC] tabular-nums">
                    {reactiveFixPct}%
                  </span>
                </div>
              )}
            </div>

            {/* Escala Multi-Sede */}
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-zinc-200 bg-white px-3.5 py-2.5">
              <span className="text-xs font-medium text-zinc-700">
                Escala Multi-Sede ({numSites} {numSites === 1 ? "local" : "locales"})
              </span>
              <div className="flex gap-1.5">
                {SITE_PRESETS.map((n) => (
                  <button
                    key={n}
                    type="button"
                    onClick={() => onChange({ numSites: n })}
                    className={`rounded-md px-2.5 py-1 text-xs font-medium transition ${
                      numSites === n
                        ? "bg-zinc-950 text-white"
                        : "border border-zinc-200 bg-zinc-50 text-zinc-700 hover:bg-zinc-100"
                    }`}
                  >
                    {n}
                  </button>
                ))}
              </div>
            </div>
          </div>

          {/* Gráfico Antes vs. Después + Retorno */}
          <div className="flex flex-col justify-between space-y-4 lg:col-span-5">
            <div className="rounded-lg border border-zinc-200 bg-white p-4">
              <h3 className="text-xs font-semibold text-zinc-950">
                Comparativa Mensual (1 Sede Salaverry)
              </h3>
              <div className="mt-2 h-[175px] w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={compareData} margin={{ top: 8, right: 12, left: 0, bottom: 0 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#e4e4e7" vertical={false} />
                    <XAxis dataKey="name" stroke="#71717a" fontSize={11} tickLine={false} />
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
                      }}
                      formatter={(value) => formatPEN(Number(value ?? 0))}
                    />
                    <Bar dataKey="amount" radius={[6, 6, 0, 0]}>
                      {compareData.map((entry, idx) => (
                        <Cell key={idx} fill={entry.fill} />
                      ))}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>

            <div className="rounded-lg border border-zinc-200 bg-zinc-50/80 p-4">
              <div className="flex items-baseline justify-between border-b border-zinc-200 pb-2.5">
                <span className="text-xs font-medium text-zinc-600">Impacto Anual Proyectado</span>
                <span className="text-2xl font-semibold text-[#0052CC] tabular-nums">
                  {multi ? formatPEN(multi.annual_savings_pen) : "—"}
                </span>
              </div>
              <dl className="mt-2.5 space-y-1.5 text-xs tabular-nums">
                <div className="flex justify-between">
                  <dt className="text-zinc-500">Ahorro mensual (1 sede)</dt>
                  <dd className="font-medium text-zinc-950">
                    {b1 ? formatPEN(b1.monthly_savings_pen) : "—"}/mes (-{b1?.reduction_pct ?? 0}%)
                  </dd>
                </div>
                <div className="flex justify-between">
                  <dt className="text-zinc-500">Payback estimado</dt>
                  <dd className="font-medium text-zinc-950">~{b1?.payback_months ?? "-"} meses</dd>
                </div>
                <div className="flex justify-between">
                  <dt className="text-zinc-500">Reducción CO₂ (SEIN Perú 0.22)</dt>
                  <dd className="font-medium text-zinc-950">{multi?.co2_tons_year ?? 0} tCO₂/año</dd>
                </div>
              </dl>

              <div className="mt-3.5 grid grid-cols-1 gap-2 sm:grid-cols-2">
                <button
                  type="button"
                  onClick={onOpenBusinessCase}
                  className="inline-flex items-center justify-center gap-1.5 rounded-md bg-zinc-950 px-3 py-2 text-xs font-medium text-white transition hover:bg-zinc-800"
                >
                  <FileCheck2 className="h-3.5 w-3.5" />
                  <span>Business Case PDF</span>
                </button>
                <button
                  type="button"
                  onClick={() => onGenerateWorkOrder("SYS_NOCTURNO_TDA2")}
                  className="inline-flex items-center justify-center gap-1.5 rounded-md border border-zinc-200 bg-white px-3 py-2 text-xs font-medium text-zinc-900 transition hover:bg-zinc-50"
                >
                  <Send className="h-3.5 w-3.5 text-[#0052CC]" />
                  <span>Orden WhatsApp</span>
                </button>
              </div>
            </div>
          </div>
        </div>
      </section>
    </div>
  );
}
