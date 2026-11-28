"use client";

import {
  Activity,
  LayoutDashboard,
  Network,
  SlidersHorizontal,
  Sparkles,
  Zap,
} from "lucide-react";
import type { SiteInfo } from "@/lib/types";

export type NavView = "overview" | "peakguard" | "unifilar" | "simulator";

interface AppSidebarProps {
  site: SiteInfo;
  activeView: NavView;
  onSelectView: (view: NavView) => void;
  anomalyCount: number;
  coveredPct: number;
  onOpenAgent: () => void;
}

const NAV_ITEMS: { id: NavView; label: string; icon: typeof LayoutDashboard }[] = [
  { id: "overview", label: "Resumen Ejecutivo", icon: LayoutDashboard },
  { id: "peakguard", label: "Peak-Guard & Telemetría", icon: Activity },
  { id: "unifilar", label: "Gemelo Unifilar & Alertas", icon: Network },
  { id: "simulator", label: "Simulador & Business Case", icon: SlidersHorizontal },
];

export function AppSidebar({
  site,
  activeView,
  onSelectView,
  anomalyCount,
  coveredPct,
  onOpenAgent,
}: AppSidebarProps) {
  return (
    <>
      {/* Sidebar Desktop estilo Samsara / shadcn */}
      <aside className="hidden lg:flex lg:w-[240px] lg:shrink-0 lg:flex-col lg:justify-between border-r border-zinc-200 bg-white">
        <div className="p-3.5">
          <div className="flex items-center gap-2.5 px-2 py-1.5">
            <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md bg-zinc-950 text-white">
              <Zap className="h-3.5 w-3.5" />
            </div>
            <div className="min-w-0">
              <p className="truncate text-sm font-semibold tracking-tight text-zinc-950">
                FisiOps · Zeia
              </p>
              <p className="truncate text-[11px] text-zinc-500">
                {site.branch} · {site.supply_id}
              </p>
            </div>
          </div>

          <div className="mt-5">
            <p className="px-2 text-[10px] font-medium uppercase tracking-wider text-zinc-400">
              Plataforma
            </p>
            <nav aria-label="Navegación principal" className="mt-1.5 space-y-0.5">
              {NAV_ITEMS.map((item) => {
                const Icon = item.icon;
                const active = activeView === item.id;
                return (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => onSelectView(item.id)}
                    aria-current={active ? "page" : undefined}
                    className={`relative flex w-full items-center justify-between rounded-md px-2.5 py-2 text-left text-xs transition ${
                      active
                        ? "bg-zinc-100 font-medium text-zinc-950"
                        : "text-zinc-600 hover:bg-zinc-50 hover:text-zinc-950"
                    }`}
                  >
                    {active && (
                      <span
                        aria-hidden="true"
                        className="absolute inset-y-1.5 left-0 w-0.5 rounded-full bg-[#0052CC]"
                      />
                    )}
                    <span className="flex items-center gap-2 truncate">
                      <Icon
                        className={`h-3.5 w-3.5 shrink-0 ${
                          active ? "text-[#0052CC]" : "text-zinc-400"
                        }`}
                      />
                      <span className="truncate">{item.label}</span>
                    </span>
                    {item.id === "unifilar" && anomalyCount > 0 && (
                      <span className="ml-1.5 rounded bg-zinc-200/80 px-1.5 py-0.5 font-mono text-[10px] font-medium text-zinc-700 tabular-nums">
                        {anomalyCount}
                      </span>
                    )}
                  </button>
                );
              })}
            </nav>
          </div>
        </div>

        <div className="space-y-2.5 border-t border-zinc-200 p-3.5">
          <div className="rounded-lg border border-zinc-200 bg-zinc-50/80 px-3 py-2.5 text-[11px]">
            <div className="flex items-center justify-between text-zinc-700">
              <span className="flex items-center gap-1.5 font-medium">
                <span className="h-1.5 w-1.5 rounded-full bg-emerald-600" />
                <span>Gemini 3.5 Flash Lite</span>
              </span>
              <span className="font-mono text-[10px] text-zinc-500">Live</span>
            </div>
            <p className="mt-1 text-zinc-500 tabular-nums">
              Cobertura telemetría: <strong className="font-medium text-zinc-800">{coveredPct}%</strong>
            </p>
          </div>

          <button
            type="button"
            onClick={onOpenAgent}
            className="flex w-full items-center justify-between rounded-lg border border-zinc-200 bg-white px-3 py-2 text-xs font-medium text-zinc-900 shadow-2xs transition hover:border-zinc-300 hover:bg-zinc-50"
          >
            <span className="flex items-center gap-2">
              <Sparkles className="h-3.5 w-3.5 text-[#0052CC]" />
              <span>Copiloto Agéntico</span>
            </span>
            <kbd className="rounded border border-zinc-200 bg-zinc-50 px-1.5 py-0.5 font-mono text-[10px] text-zinc-500">
              Ctrl K
            </kbd>
          </button>
        </div>
      </aside>

      {/* Sub-barra compacta en pantallas < lg */}
      <div className="border-b border-zinc-200 bg-white px-3 py-1.5 lg:hidden">
        <div className="flex items-center gap-1 overflow-x-auto">
          {NAV_ITEMS.map((item) => {
            const active = activeView === item.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => onSelectView(item.id)}
                className={`shrink-0 rounded-md px-2.5 py-1 text-xs font-medium transition ${
                  active
                    ? "bg-zinc-950 text-white"
                    : "text-zinc-600 hover:bg-zinc-100 hover:text-zinc-950"
                }`}
              >
                {item.label}
              </button>
            );
          })}
        </div>
      </div>
    </>
  );
}
