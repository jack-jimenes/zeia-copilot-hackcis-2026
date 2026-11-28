"use client";

import { FilePlus2, RotateCcw, Sparkles, Square, Volume2 } from "lucide-react";
import type { NavView } from "@/components/AppSidebar";
import type { MonthOption, SiteInfo } from "@/lib/types";

interface HeaderBarProps {
  site: SiteInfo;
  activeView: NavView;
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
  onOpenAgent: () => void;
  onResetDemo: () => void;
}

const VIEW_META: Record<NavView, { title: string; subtitle: string }> = {
  overview: {
    title: "Resumen Ejecutivo",
    subtitle: "Desglose Mercado Externo vs. Desperdicio Interno Auditado",
  },
  peakguard: {
    title: "Peak-Guard & Telemetría",
    subtitle: "Simulación de intervención autónoma sobre rampa real 15-min",
  },
  unifilar: {
    title: "Gemelo Unifilar & Alertas",
    subtitle: "Topología eléctrica, problemas sistémicos y despacho a campo",
  },
  simulator: {
    title: "Simulador & Business Case",
    subtitle: "Intervenciones por tablero, retorno de inversión y escala multi-sede",
  },
};

export function HeaderBar({
  site,
  activeView,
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
  onOpenAgent,
  onResetDemo,
}: HeaderBarProps) {
  const meta = VIEW_META[activeView];

  return (
    <header className="sticky top-0 z-20 border-b border-zinc-200 bg-white/95 backdrop-blur-xs">
      <div className="mx-auto flex h-14 max-w-[1440px] items-center justify-between gap-3 px-4 sm:px-6">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <h1 className="truncate text-sm font-semibold tracking-tight text-zinc-950">
              {meta.title}
            </h1>
            <span className="hidden rounded border border-zinc-200 bg-zinc-50 px-1.5 py-0.5 text-[10px] font-medium text-zinc-600 sm:inline">
              {site.client}
            </span>
          </div>
          <p className="hidden truncate text-[11px] text-zinc-500 md:block">
            {meta.subtitle}
          </p>
        </div>

        <div className="flex shrink-0 items-center gap-2">
          {/* Selector de Mes */}
          <label className="flex h-8 items-center gap-1.5 rounded-md border border-zinc-200 bg-white px-2.5 text-xs text-zinc-600 shadow-2xs">
            <span className="hidden sm:inline text-zinc-400">Mes</span>
            <select
              aria-label="Mes facturado"
              value={selectedMonth}
              onChange={(e) => onSelectMonth(e.target.value)}
              className="bg-transparent font-medium text-zinc-950 outline-none"
            >
              {months.map((m) => (
                <option key={m.ym} value={m.ym} className="bg-white text-zinc-950">
                  {m.label}
                </option>
              ))}
            </select>
          </label>

          {/* Tipo de Cambio */}
          <label className="flex h-8 items-center gap-1 rounded-md border border-zinc-200 bg-white px-2.5 text-xs text-zinc-600 shadow-2xs">
            <span className="text-zinc-400">TC</span>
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
              className="w-12 bg-transparent text-right font-mono font-medium text-zinc-950 tabular-nums outline-none"
            />
          </label>

          {/* Audio Ejecutivo */}
          <button
            type="button"
            onClick={onToggleVoice}
            disabled={voiceLoading}
            className={`inline-flex h-8 items-center gap-1.5 rounded-md border px-2.5 text-xs font-medium transition ${
              isSpeaking
                ? "border-amber-300 bg-amber-50 text-amber-900"
                : "border-zinc-200 bg-white text-zinc-700 hover:bg-zinc-50 hover:text-zinc-950"
            }`}
          >
            {isSpeaking ? (
              <>
                <Square className="h-3 w-3 fill-current" />
                <span className="hidden sm:inline">Detener</span>
              </>
            ) : (
              <>
                <Volume2 className="h-3.5 w-3.5 text-zinc-500" />
                <span className="hidden sm:inline">
                  {voiceLoading ? "Cargando..." : "Audio 20s"}
                </span>
              </>
            )}
          </button>

          {/* Ingesta PDF */}
          <button
            type="button"
            onClick={onOpenUpload}
            className="inline-flex h-8 items-center gap-1.5 rounded-md border border-zinc-200 bg-white px-2.5 text-xs font-medium text-zinc-900 shadow-2xs transition hover:bg-zinc-50"
          >
            <FilePlus2 className="h-3.5 w-3.5 text-[#0052CC]" />
            <span className="hidden sm:inline">+ Recibo PDF</span>
          </button>

          {hasSeptember && (
            <button
              type="button"
              onClick={onResetDemo}
              title="Restaurar estado inicial (Abr–Ago)"
              className="inline-flex h-8 items-center gap-1 rounded-md border border-zinc-200 bg-white px-2.5 text-xs font-medium text-zinc-600 transition hover:bg-zinc-50 hover:text-zinc-950"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              <span className="hidden md:inline">Reset</span>
            </button>
          )}

          {/* Abrir Copiloto IA Drawer estilo Linear */}
          <button
            type="button"
            onClick={onOpenAgent}
            className="inline-flex h-8 items-center gap-2 rounded-md bg-zinc-950 px-3 text-xs font-medium text-white shadow-2xs transition hover:bg-zinc-800"
          >
            <Sparkles className="h-3.5 w-3.5 text-blue-400" />
            <span>Zeia IA</span>
            <kbd className="hidden rounded bg-white/15 px-1 py-0.5 font-mono text-[10px] text-zinc-200 md:inline">
              Ctrl K
            </kbd>
          </button>
        </div>
      </div>
    </header>
  );
}
