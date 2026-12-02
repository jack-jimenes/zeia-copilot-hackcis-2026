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
import { FileCheck2, SlidersHorizontal } from "lucide-react";
import { ToggleSwitch } from "@/components/ToggleSwitch";
import { formatPEN } from "@/lib/api";
import type { SimulationResult } from "@/lib/types";
import { ZeiaLoading } from "./ZeiaLoading";

interface PeakShavingSimProps {
  activeSiteName?: string;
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
  error?: string;
  onRetry: () => void;
  onOpenBusinessCase: () => void;
}

const SITE_PRESETS = [1, 10, 50, 150, 300];

const SCENARIO_PRESETS = [
  {
    id: "pilot",
    label: "Una sede",
    peakShavingKw: 45,
    nightReductionPct: 80,
    reactiveFixPct: 100,
    numSites: 1,
  },
  {
    id: "chain",
    label: "Cadena Regional (10 sedes)",
    peakShavingKw: 45,
    nightReductionPct: 80,
    reactiveFixPct: 100,
    numSites: 10,
  },
  {
    id: "corp",
    label: "Red Nacional (300 locales)",
    peakShavingKw: 60,
    nightReductionPct: 85,
    reactiveFixPct: 100,
    numSites: 300,
  },
];

export function PeakShavingSim({
  activeSiteName = "Sede activa",
  peakShavingKw,
  nightReductionPct,
  reactiveFixPct,
  numSites,
  onChange,
  simulation,
  error,
  onRetry,
  onOpenBusinessCase,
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
        { name: "Con Controles Zeia", amount: Math.round(b1.simulated_bill_pen), fill: "#0052cc" },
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
                Simulador de Decisiones y Escala de Red (1–300 locales)
              </h2>
              <span className="rounded border border-blue-200 bg-blue-50 px-2 py-0.5 text-[10px] font-medium text-[#0052CC] whitespace-nowrap">
                PROYECCIÓN · POR VALIDAR
              </span>
            </div>
            <p className="mt-0.5 text-xs text-zinc-500">
              Activa cada medida de ahorro operativo y evalúa su impacto financiero y retorno mensual.
            </p>
          </div>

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
          <div className="space-y-3 lg:col-span-7">
            {/* Medida 1 */}
            <div className="rounded-lg border border-zinc-200 bg-zinc-50/50 p-3.5">
              <div className="flex items-center justify-between gap-3">
                <label htmlFor={swPeakId} className="cursor-pointer">
                  <span className="block text-xs font-semibold text-zinc-950">
                    1. Escalonar los 2 aires centrales en horario crítico (6–11 p.m.)
                  </span>
                  <span className="text-[11px] text-zinc-500">
                    Evita arranques simultáneos que encarecen la factura
                    {b1 && <strong className="font-medium text-zinc-900 tabular-nums"> · Ahorro de {formatPEN(b1.peak_savings_pen)}/mes</strong>}
                  </span>
                </label>
                <ToggleSwitch
                  id={swPeakId}
                  checked={peakShavingKw > 0}
                  onChange={(checked) => onChange({ peakShavingKw: checked ? 45 : 0 })}
                  ariaLabel="Activar escalonamiento de aire acondicionado"
                />
              </div>
              {peakShavingKw > 0 && (
                <div className="mt-2.5 flex items-center gap-3 border-t border-zinc-200/80 pt-2">
                  <input
                    type="range"
                    aria-label="Nivel de recorte de demanda pico"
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

            {/* Medida 2 */}
            <div className="rounded-lg border border-zinc-200 bg-zinc-50/50 p-3.5">
              <div className="flex items-center justify-between gap-3">
                <label htmlFor={swNightId} className="cursor-pointer">
                  <span className="block text-xs font-semibold text-zinc-950">
                    2. Apagar luces automáticamente con tienda cerrada (12–7 a.m.)
                  </span>
                  <span className="text-[11px] text-zinc-500">
                    Reduce el consumo fuera de horario
                    {b1 && <strong className="font-medium text-zinc-900 tabular-nums"> · Ahorro de {formatPEN(b1.night_savings_pen)}/mes</strong>}
                  </span>
                </label>
                <ToggleSwitch
                  id={swNightId}
                  checked={nightReductionPct > 0}
                  onChange={(checked) => onChange({ nightReductionPct: checked ? 80 : 0 })}
                  ariaLabel="Activar apagado nocturno"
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

            {/* Medida 3 */}
            <div className="rounded-lg border border-zinc-200 bg-zinc-50/50 p-3.5">
              <div className="flex items-center justify-between gap-3">
                <label htmlFor={swReactId} className="cursor-pointer">
                  <span className="block text-xs font-semibold text-zinc-950">
                    3. Corregir ventilación 24/7 para eliminar multa mensual
                  </span>
                  <span className="text-[11px] text-zinc-500">
                    Reduce el recargo por energía reactiva
                    {b1 && <strong className="font-medium text-zinc-900 tabular-nums"> · Ahorro de {formatPEN(b1.reactive_savings_pen)}/mes</strong>}
                  </span>
                </label>
                <ToggleSwitch
                  id={swReactId}
                  checked={reactiveFixPct > 0}
                  onChange={(checked) => onChange({ reactiveFixPct: checked ? 100 : 0 })}
                  ariaLabel="Activar corrección de multa por ventilación"
                />
              </div>
              {reactiveFixPct > 0 && (
                <div className="mt-2.5 flex items-center gap-3 border-t border-zinc-200/80 pt-2">
                  <input
                    type="range"
                    aria-label="Porcentaje de corrección de multa"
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

            <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-zinc-200 bg-white px-3.5 py-2.5">
              <span className="text-xs font-medium text-zinc-700">
                Escala Multi-Sede ({numSites} {numSites === 1 ? "local" : "locales"})
              </span>
              <div className="flex flex-wrap gap-1.5">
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

          <div className="flex flex-col justify-between space-y-4 lg:col-span-5">
            {!simulation ? error ? <div className="evidence-panel">
              <p role="alert">{error}</p>
              <button type="button" className="approval-button mt-3" onClick={onRetry}>Reintentar</button>
            </div> : <ZeiaLoading title="Calculando el impacto de la simulación…"/> : <>
            <div className="rounded-lg border border-zinc-200 bg-white p-4">
              <h3 className="text-xs font-semibold text-zinc-950">
                Comparativa Mensual — {activeSiteName}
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
                <div>
                  <span className="block text-xs font-medium text-zinc-600">
                    Impacto Anual Proyectado ({numSites} {numSites === 1 ? "sede" : "locales"})
                  </span>
                  {multi && numSites > 1 && (
                    <span className="text-[10px] text-zinc-500 tabular-nums">
                      Rango conservador–optimista: {formatPEN(multi.annual_range_low_pen)} – {formatPEN(multi.annual_range_high_pen)}
                    </span>
                  )}
                </div>
                <span className="text-2xl font-semibold text-[#0052CC] tabular-nums">
                  {multi ? formatPEN(multi.annual_savings_pen) : "—"}
                </span>
              </div>
              <dl className="mt-2.5 space-y-1.5 text-xs tabular-nums">
                <div className="flex justify-between">
                  <dt className="text-zinc-500">Ahorro mensual ({activeSiteName})</dt>
                  <dd className="font-medium text-zinc-950">
                    {b1 ? formatPEN(b1.monthly_savings_pen) : "—"}/mes (-{b1?.reduction_pct ?? 0}%)
                  </dd>
                </div>
                <div className="flex justify-between">
                  <dt className="text-zinc-500">Recuperación estimada de inversión</dt>
                  <dd className="font-medium text-zinc-950">~{b1?.payback_months ?? "-"} meses</dd>
                </div>
                <div className="flex justify-between">
                  <dt className="text-zinc-500">Reducción de huella ambiental</dt>
                  <dd className="font-medium text-zinc-950">{multi?.co2_tons_year ?? 0} toneladas CO₂/año</dd>
                </div>
              </dl>

              {multi && multi.num_sites > 1 && multi.archetype_mix && (
                <div className="mt-3 rounded-md border border-dashed border-zinc-300 bg-white p-2.5 text-[11px]">
                  <div className="flex items-center justify-between font-medium text-zinc-800">
                    <span>Distribución por tamaño de local</span>
                    <span className="text-[10px] text-[#0052CC]">
                      {multi.audited_sites_count} auditada(s) · {multi.modeled_sites_count} modelada(s)
                    </span>
                  </div>
                  <div className="mt-1.5 space-y-1 text-zinc-600 tabular-nums">
                    {multi.archetype_mix.map((ar) => (
                      <div key={ar.archetype} className="flex justify-between">
                        <span>{ar.count} × {ar.archetype}</span>
                        <span className="font-medium text-zinc-900">{formatPEN(ar.annual_savings_pen)}/año</span>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              <button
                type="button"
                onClick={onOpenBusinessCase}
                className="mt-3.5 inline-flex w-full items-center justify-center gap-1.5 rounded-md bg-zinc-950 px-3 py-2.5 text-xs font-medium text-white transition hover:bg-zinc-800"
              >
                <FileCheck2 className="h-3.5 w-3.5" />
                <span>Generar Business Case Directorio (PDF)</span>
              </button>
            </div>
            </>}
          </div>
        </div>
      </section>
    </div>
  );
}
