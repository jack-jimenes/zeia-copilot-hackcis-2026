"use client";

import { SlidersHorizontal } from "lucide-react";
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
}

const SITE_PRESETS = [1, 10, 50, 150];

export function PeakShavingSim({
  peakShavingKw,
  nightReductionPct,
  reactiveFixPct,
  numSites,
  onChange,
  simulation,
}: PeakShavingSimProps) {
  const b1 = simulation?.breakdown_1_site;
  const multi = simulation?.multi_site;

  return (
    <section className="flex flex-col justify-between rounded-2xl border border-slate-800 bg-slate-900/75 p-4 sm:p-5">
      <div>
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <SlidersHorizontal className="h-4 w-4 text-emerald-400" />
            <h2 className="text-sm font-semibold text-white">
              Simulador Peak Shaving + Multi-Sede
            </h2>
          </div>
          <span className="rounded-full bg-emerald-500/15 px-2 py-0.5 text-[11px] font-medium text-emerald-300">
            En vivo
          </span>
        </div>
        <p className="mt-1 text-xs text-slate-400">
          Simula acciones operativas sin jerga técnica y escala el ahorro a toda la cadena.
        </p>

        <div className="mt-4 space-y-4">
          {/* Slider 1: Recorte Hora Punta */}
          <div>
            <div className="flex justify-between text-xs">
              <label htmlFor="slider-peak" className="font-medium text-slate-200">
                1. Escalonar Chillers en Hora Punta (18–23h)
              </label>
              <span className="font-mono font-semibold text-emerald-300">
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
              className="zeia-slider mt-1.5 w-full"
            />
            <div className="flex justify-between text-[11px] text-slate-400">
              <span>0 kW</span>
              <span>Ahorro: {b1 ? formatPEN(b1.peak_savings_pen) : "—"} / mes</span>
              <span>120 kW</span>
            </div>
          </div>

          {/* Slider 2: Apagado Nocturno */}
          <div>
            <div className="flex justify-between text-xs">
              <label htmlFor="slider-night" className="font-medium text-slate-200">
                2. Corte Nocturno Puertas Cerradas (00–07h)
              </label>
              <span className="font-mono font-semibold text-emerald-300">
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
              className="zeia-slider mt-1.5 w-full"
            />
            <div className="flex justify-between text-[11px] text-slate-400">
              <span>0%</span>
              <span>Ahorro: {b1 ? formatPEN(b1.night_savings_pen) : "—"} / mes</span>
              <span>100%</span>
            </div>
          </div>

          {/* Slider 3: Corrección Reactiva */}
          <div>
            <div className="flex justify-between text-xs">
              <label htmlFor="slider-reactive" className="font-medium text-slate-200">
                3. Eliminar Multa por Reactiva (Banco TG-TR2)
              </label>
              <span className="font-mono font-semibold text-emerald-300">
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
              className="zeia-slider mt-1.5 w-full"
            />
            <div className="flex justify-between text-[11px] text-slate-400">
              <span>0%</span>
              <span>Ahorro: {b1 ? formatPEN(b1.reactive_savings_pen) : "—"} / mes</span>
              <span>100%</span>
            </div>
          </div>

          {/* Multiplicador Multi-Sede */}
          <div>
            <div className="flex items-center justify-between text-xs">
              <span className="font-medium text-slate-200">
                Escalar a Red de Tiendas (Multi-Sede)
              </span>
              <span className="font-mono text-emerald-300">{numSites} locales</span>
            </div>
            <div className="mt-2 grid grid-cols-4 gap-2">
              {SITE_PRESETS.map((n) => (
                <button
                  key={n}
                  type="button"
                  onClick={() => onChange({ numSites: n })}
                  className={`rounded-lg py-1.5 text-xs font-semibold transition ${
                    numSites === n
                      ? "bg-emerald-500 text-slate-950"
                      : "border border-slate-700 bg-slate-950 text-slate-300 hover:border-slate-500"
                  }`}
                >
                  {n} {n === 1 ? "sede" : "sedes"}
                </button>
              ))}
            </div>
          </div>
        </div>
      </div>

      {/* Resultado consolidado */}
      <div className="mt-5 rounded-xl border border-emerald-500/30 bg-emerald-950/25 p-3.5">
        <div className="flex items-baseline justify-between">
          <span className="text-xs text-emerald-200">Impacto Anual Escalado</span>
          <span className="text-xl font-bold text-emerald-300">
            {multi ? formatPEN(multi.annual_savings_pen) : "—"}
          </span>
        </div>
        <div className="mt-1.5 flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-300">
          <span>
            Nueva factura 1 sede:{" "}
            <strong className="text-white">
              {b1 ? formatPEN(b1.simulated_bill_pen) : "—"}
            </strong>
          </span>
          <span>
            CO₂ evitado:{" "}
            <strong className="text-emerald-300">
              {multi ? `${multi.co2_tons_year} t/año` : "—"}
            </strong>
          </span>
        </div>
      </div>
    </section>
  );
}
