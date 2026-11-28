"use client";

import {
  Building2,
  FilePlus2,
  RotateCcw,
  Square,
  Volume2,
  Zap,
} from "lucide-react";
import type { MonthOption, SiteInfo } from "@/lib/types";

interface HeaderBarProps {
  site: SiteInfo;
  months: MonthOption[];
  selectedMonth: string;
  onSelectMonth: (ym: string) => void;
  tc: number;
  onChangeTc: (tc: number) => void;
  hasSeptember: boolean;
  isSpeaking: boolean;
  voiceLoading: boolean;
  onToggleVoice: () => void;
  onOpenUpload: () => void;
  onResetDemo: () => void;
}

export function HeaderBar({
  site,
  months,
  selectedMonth,
  onSelectMonth,
  tc,
  onChangeTc,
  hasSeptember,
  isSpeaking,
  voiceLoading,
  onToggleVoice,
  onOpenUpload,
  onResetDemo,
}: HeaderBarProps) {
  return (
    <header className="sticky top-0 z-30 border-b border-slate-800/80 bg-slate-950/90 backdrop-blur-md">
      <div className="mx-auto flex max-w-[1440px] flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6">
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-emerald-500/15 text-emerald-400 ring-1 ring-emerald-500/30">
            <Zap className="h-5 w-5" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <span className="text-base font-semibold tracking-tight text-white">
                FisiOps · Zeia Copilot
              </span>
              <span className="rounded-full bg-emerald-500/15 px-2 py-0.5 text-[11px] font-medium text-emerald-300 ring-1 ring-emerald-500/30">
                Modo Ejecutivo
              </span>
            </div>
            <p className="flex items-center gap-1.5 text-xs text-slate-400">
              <Building2 className="h-3.5 w-3.5 text-slate-500" />
              <span>
                {site.client} · {site.branch} (Suministro {site.supply_id})
              </span>
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          {/* Selector de Mes */}
          <label className="flex items-center gap-1.5 rounded-lg border border-slate-800 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-300">
            <span className="text-slate-400">Mes:</span>
            <select
              aria-label="Mes facturado"
              value={selectedMonth}
              onChange={(e) => onSelectMonth(e.target.value)}
              className="bg-transparent font-medium text-white outline-none"
            >
              {months.map((m) => (
                <option key={m.ym} value={m.ym} className="bg-slate-900">
                  {m.label}
                </option>
              ))}
            </select>
          </label>

          {/* Tipo de Cambio editable en vivo */}
          <label className="flex items-center gap-1.5 rounded-lg border border-slate-800 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-300">
            <span className="text-slate-400">TC S/:</span>
            <input
              type="number"
              aria-label="Tipo de cambio en Soles por Dólar"
              step="0.01"
              min="2.50"
              max="5.50"
              value={tc}
              onChange={(e) => {
                const v = parseFloat(e.target.value);
                if (!Number.isNaN(v) && v > 0) onChangeTc(v);
              }}
              className="w-14 bg-transparent text-right font-mono font-semibold text-emerald-300 outline-none"
            />
          </label>

          {/* Botón Briefing de Voz (Sol AI / Web Speech) */}
          <button
            type="button"
            onClick={onToggleVoice}
            disabled={voiceLoading}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium transition ${
              isSpeaking
                ? "bg-amber-500/20 text-amber-200 ring-1 ring-amber-400/50"
                : "bg-slate-800 text-slate-100 hover:bg-slate-700 ring-1 ring-slate-700"
            }`}
          >
            {isSpeaking ? (
              <>
                <Square className="h-3.5 w-3.5 fill-current" />
                <span>Detener Audio</span>
              </>
            ) : (
              <>
                <Volume2 className="h-3.5 w-3.5 text-emerald-400" />
                <span>{voiceLoading ? "Generando..." : "Escuchar Resumen (30s)"}</span>
              </>
            )}
          </button>

          {/* Botón Modal Ingesta PDF */}
          <button
            type="button"
            onClick={onOpenUpload}
            className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-500 px-3 py-1.5 text-xs font-semibold text-slate-950 shadow-sm shadow-emerald-500/25 transition hover:bg-emerald-400"
          >
            <FilePlus2 className="h-3.5 w-3.5" />
            <span>+ Cargar Recibo PDF</span>
          </button>

          {hasSeptember && (
            <button
              type="button"
              onClick={onResetDemo}
              title="Volver al estado inicial de demo (Abr–Ago) para ensayar subida de Setiembre"
              className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-300 transition hover:border-slate-500 hover:text-white"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              <span className="hidden sm:inline">Reset Demo</span>
            </button>
          )}
        </div>
      </div>
    </header>
  );
}
