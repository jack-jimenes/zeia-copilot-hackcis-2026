"use client";

import { FileCheck2, SlidersHorizontal } from "lucide-react";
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
}

const SITE_PRESETS = [1, 10, 50, 150];

export function PeakShavingSim({
  peakShavingKw,
  nightReductionPct,
  reactiveFixPct,
  numSites,
  onChange,
  simulation,
  onOpenBusinessCase,
}: PeakShavingSimProps) {
  const b1 = simulation?.breakdown_1_site;
  const multi = simulation?.multi_site;

  return (
    <section className="flex h-full flex-col justify-between rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
      <div>
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <SlidersHorizontal className="h-4 w-4 text-emerald-600" />
            <h2 className="text-sm font-semibold text-slate-900">
              Simulador Peak Shaving + Multi-Sede
            </h2>
          </div>
          <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-semibold text-emerald-800">
            PROYECCIÓN · POR VALIDAR
          </span>
        </div>
        <p className="mt-1 text-xs text-slate-500">
          Simula acciones operativas y proyecta el retorno anual a nivel cadena.
        </p>

        <div className="mt-3.5 space-y-3.5">
          {/* Slider 1: Recorte Hora Punta */}
          <div>
            <div className="flex justify-between text-xs">
              <label htmlFor="slider-peak" className="font-medium text-slate-800">
                1. Escalonar Chillers en Hora Punta (18–23h)
              </label>
              <span className="font-mono font-semibold text-emerald-700 tabular-nums">
                -{peakShavingKw} kW
              </span>
            </div>
            <input
              id="slider-peak"
              type="range"
              min={0}
              max={120}
              step={5}
              value={peakShavingKw}
              aria-valuetext={`Recorte de ${peakShavingKw} kilowatts en Hora Punta`}
              onChange={(e) => onChange({ peakShavingKw: Number(e.target.value) })}
              className="zeia-slider mt-1 w-full"
            />
            <div className="flex justify-between text-[11px] text-slate-500 tabular-nums">
              <span>0 kW</span>
              <span>Ahorro: {b1 ? formatPEN(b1.peak_savings_pen) : "—"}/mes</span>
              <span>120 kW</span>
            </div>
          </div>

          {/* Slider 2: Apagado Nocturno */}
          <div>
            <div className="flex justify-between text-xs">
              <label htmlFor="slider-night" className="font-medium text-slate-800">
                2. Corte Nocturno Puertas Cerradas (00–07h)
              </label>
              <span className="font-mono font-semibold text-emerald-700 tabular-nums">
                {nightReductionPct}%
              </span>
            </div>
            <input
              id="slider-night"
              type="range"
              min={0}
              max={100}
              step={5}
              value={nightReductionPct}
              aria-valuetext={`Reducción nocturna del ${nightReductionPct} por ciento`}
              onChange={(e) => onChange({ nightReductionPct: Number(e.target.value) })}
              className="zeia-slider mt-1 w-full"
            />
            <div className="flex justify-between text-[11px] text-slate-500 tabular-nums">
              <span>0%</span>
              <span>Ahorro: {b1 ? formatPEN(b1.night_savings_pen) : "—"}/mes</span>
              <span>100%</span>
            </div>
          </div>

          {/* Slider 3: Corrección Reactiva */}
          <div>
            <div className="flex justify-between text-xs">
              <label htmlFor="slider-reactive" className="font-medium text-slate-800">
                3. Eliminar Multa por Reactiva (Banco TG-TR2)
              </label>
              <span className="font-mono font-semibold text-emerald-700 tabular-nums">
                {reactiveFixPct}%
              </span>
            </div>
            <input
              id="slider-reactive"
              type="range"
              min={0}
              max={100}
              step={10}
              value={reactiveFixPct}
              aria-valuetext={`Corrección de multa reactiva al ${reactiveFixPct} por ciento`}
              onChange={(e) => onChange({ reactiveFixPct: Number(e.target.value) })}
              className="zeia-slider mt-1 w-full"
            />
            <div className="flex justify-between text-[11px] text-slate-500 tabular-nums">
              <span>0%</span>
              <span>Ahorro: {b1 ? formatPEN(b1.reactive_savings_pen) : "—"}/mes</span>
              <span>100%</span>
            </div>
          </div>

          {/* Multiplicador Multi-Sede */}
          <div>
            <div className="flex items-center justify-between text-xs">
              <span className="font-medium text-slate-800">
                Escalar a Red de Tiendas (Multi-Sede)
              </span>
              <span className="font-mono font-semibold text-emerald-700 tabular-nums">
                {numSites} {numSites === 1 ? "local" : "locales"}
              </span>
            </div>
            <div className="mt-1.5 grid grid-cols-4 gap-2">
              {SITE_PRESETS.map((n) => (
                <button
                  key={n}
                  type="button"
                  onClick={() => onChange({ numSites: n })}
                  className={`rounded-lg py-1.5 text-xs font-semibold transition ${
                    numSites === n
                      ? "bg-[#0B1F3A] text-white shadow-xs"
                      : "border border-slate-200 bg-slate-50 text-slate-700 hover:border-slate-300 hover:bg-slate-100"
                  }`}
                >
                  {n} {n === 1 ? "sede" : "sedes"}
                </button>
              ))}
            </div>
          </div>
        </div>
      </div>

      {/* Resultado consolidado + Business Case PDF */}
      <div className="mt-4 space-y-2.5">
        <div className="rounded-xl bg-[#0B1F3A] p-3.5 text-white">
          <div className="flex items-baseline justify-between gap-2">
            <span className="text-xs font-medium text-slate-300">Impacto Anual Proyectado</span>
            <span className="text-xl font-bold text-emerald-400 tabular-nums">
              {multi ? formatPEN(multi.annual_savings_pen) : "—"}
            </span>
          </div>
          <div className="mt-1.5 flex flex-wrap items-center justify-between gap-2 border-t border-white/10 pt-1.5 text-[11px] text-slate-300 tabular-nums">
            <span>
              Factura sim. 1 sede:{" "}
              <strong className="text-white">
                {b1 ? formatPEN(b1.simulated_bill_pen) : "—"}
              </strong>
            </span>
            <span>
              CO₂ SEIN:{" "}
              <strong className="text-emerald-300">
                {multi ? `${multi.co2_tons_year} t/año` : "—"}
              </strong>
            </span>
          </div>
        </div>

        <button
          type="button"
          onClick={onOpenBusinessCase}
          className="flex w-full items-center justify-center gap-2 rounded-xl border border-emerald-300 bg-emerald-50 px-3 py-2 text-xs font-semibold text-emerald-900 transition hover:bg-emerald-100"
        >
          <FileCheck2 className="h-4 w-4 text-emerald-700" />
          <span>Generar Business Case Directorio (PDF) →</span>
        </button>
      </div>
    </section>
  );
}
