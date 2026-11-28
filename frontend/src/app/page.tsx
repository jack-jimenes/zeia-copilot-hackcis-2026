"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { AlertCircle, ArrowRight, Flame, Send, Sparkles, Volume2 } from "lucide-react";
import {
  fetchDashboard,
  formatPEN,
  postSimulate,
  postVoiceBriefing,
  postWorkOrder,
  resetDemoSeed,
} from "@/lib/api";
import type {
  DashboardPayload,
  SimulationResult,
  WorkOrderResponse,
} from "@/lib/types";
import { AppSidebar, type NavView } from "@/components/AppSidebar";
import { HeaderBar } from "@/components/HeaderBar";
import { ExecutiveKpis } from "@/components/ExecutiveKpis";
import { ForensicChart } from "@/components/ForensicChart";
import { PeakGuardReplay } from "@/components/PeakGuardReplay";
import { CircuitParetoMap } from "@/components/CircuitParetoMap";
import { PeakShavingSim } from "@/components/PeakShavingSim";
import { LinearAgentDrawer } from "@/components/LinearAgentDrawer";
import { PdfUploadModal } from "@/components/PdfUploadModal";
import { UnifilarModal } from "@/components/UnifilarModal";
import { BusinessCaseModal } from "@/components/BusinessCaseModal";

export default function HomePage() {
  const [tc, setTc] = useState<number>(3.75);
  const [selectedMonth, setSelectedMonth] = useState<string | undefined>(undefined);
  const [dashboard, setDashboard] = useState<DashboardPayload | null>(null);
  const [simulation, setSimulation] = useState<SimulationResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Navegación Samsara / shadcn
  const [activeView, setActiveView] = useState<NavView>("overview");

  // Simulador por tableros
  const [peakShavingKw, setPeakShavingKw] = useState<number>(45);
  const [nightReductionPct, setNightReductionPct] = useState<number>(80);
  const [reactiveFixPct, setReactiveFixPct] = useState<number>(100);
  const [numSites, setNumSites] = useState<number>(10);

  // Copiloto Linear Drawer
  const [agentDrawerOpen, setAgentDrawerOpen] = useState(false);
  const [agentTab, setAgentTab] = useState<"executive" | "field">("executive");
  const [workOrder, setWorkOrder] = useState<WorkOrderResponse | null>(null);

  // Voz & Modales
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const [isSpeaking, setIsSpeaking] = useState(false);
  const [voiceLoading, setVoiceLoading] = useState(false);
  const [voiceScript, setVoiceScript] = useState<string | null>(null);
  const [voiceBadge, setVoiceBadge] = useState<string | null>(null);
  const [uploadOpen, setUploadOpen] = useState(false);
  const [unifilarOpen, setUnifilarOpen] = useState(false);
  const [businessCaseOpen, setBusinessCaseOpen] = useState(false);
  const [bannerInsight, setBannerInsight] = useState<string | null>(null);

  // Atajo global Ctrl+K / Cmd+K para Copiloto Linear
  useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setAgentDrawerOpen((v) => !v);
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  const loadAll = useCallback(
    async (nextTc: number, month?: string, signal?: AbortSignal) => {
      try {
        setError(null);
        const data = await fetchDashboard(nextTc, month);
        if (signal?.aborted) return;
        setDashboard(data);
        setSelectedMonth(data.selected_month);
      } catch (err) {
        if (signal?.aborted) return;
        setError(
          err instanceof Error
            ? err.message
            : "No se pudo conectar al backend FastAPI (puerto 8001)"
        );
      }
    },
    []
  );

  useEffect(() => {
    const controller = new AbortController();
    loadAll(tc, selectedMonth, controller.signal);
    return () => controller.abort();
  }, [tc, selectedMonth, loadAll]);

  useEffect(() => {
    if (!dashboard) return;
    let active = true;
    postSimulate({
      tc,
      month: dashboard.selected_month,
      peak_shaving_kw: peakShavingKw,
      night_reduction_pct: nightReductionPct,
      reactive_fix_pct: reactiveFixPct,
      num_sites: numSites,
    })
      .then((res) => {
        if (active) setSimulation(res);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [dashboard, tc, peakShavingKw, nightReductionPct, reactiveFixPct, numSites]);

  async function handleToggleVoice() {
    if (isSpeaking) {
      if (audioRef.current) {
        audioRef.current.pause();
        audioRef.current.currentTime = 0;
        audioRef.current = null;
      }
      if (typeof window !== "undefined" && "speechSynthesis" in window) {
        window.speechSynthesis.cancel();
      }
      setIsSpeaking(false);
      setVoiceScript(null);
      setVoiceBadge(null);
      return;
    }
    if (!dashboard) return;
    setVoiceLoading(true);
    try {
      const res = await postVoiceBriefing({ tc, month: dashboard.selected_month });
      setVoiceScript(res.script);
      setVoiceBadge(
        res.provider === "sol_ai"
          ? res.cached
            ? "Sol AI · Instantáneo"
            : "Sol AI · Streaming"
          : "Web Speech es-PE"
      );
      const src = res.audio_base64
        ? `data:${res.mime_type || "audio/mpeg"};base64,${res.audio_base64}`
        : res.audio_url;
      if (src) {
        const audio = new Audio(src);
        audioRef.current = audio;
        audio.onended = () => {
          audioRef.current = null;
          setIsSpeaking(false);
        };
        audio.onerror = () => {
          audioRef.current = null;
          setIsSpeaking(false);
        };
        setIsSpeaking(true);
        await audio.play();
      } else if (typeof window !== "undefined" && "speechSynthesis" in window) {
        window.speechSynthesis.cancel();
        const utter = new SpeechSynthesisUtterance(res.script);
        utter.lang = res.lang || "es-PE";
        utter.rate = 1.03;
        utter.onend = () => setIsSpeaking(false);
        utter.onerror = () => setIsSpeaking(false);
        setIsSpeaking(true);
        window.speechSynthesis.speak(utter);
      }
    } finally {
      setVoiceLoading(false);
    }
  }

  async function handleGenerateWorkOrder(targetId: string) {
    if (!dashboard) return;
    const wo = await postWorkOrder({
      target_id: targetId,
      tc,
      month: dashboard.selected_month,
    });
    setWorkOrder(wo);
    setAgentTab("field");
    setAgentDrawerOpen(true);
  }

  async function handleResetDemo() {
    const data = await resetDemoSeed(tc);
    setDashboard(data);
    setSelectedMonth(data.selected_month);
    setBannerInsight(null);
    setVoiceScript(null);
    setVoiceBadge(null);
  }

  if (error) {
    return (
      <main className="mx-auto flex min-h-screen max-w-2xl flex-col items-center justify-center p-6 text-center">
        <AlertCircle className="h-10 w-10 text-rose-600" />
        <h1 className="mt-3 text-lg font-semibold text-zinc-950">
          Backend FastAPI no disponible
        </h1>
        <p className="mt-1 text-xs text-zinc-500">{error}</p>
        <button
          type="button"
          onClick={() => loadAll(tc, selectedMonth)}
          className="mt-4 rounded-md bg-zinc-950 px-4 py-2 text-xs font-medium text-white hover:bg-zinc-800"
        >
          Reintentar conexión
        </button>
      </main>
    );
  }

  if (!dashboard) {
    return (
      <main className="flex min-h-screen items-center justify-center bg-[#FAFAFA] text-xs font-medium text-zinc-500">
        Cargando FisiOps · Zeia Telemetry...
      </main>
    );
  }

  const topPriorities = dashboard.anomalies.slice(0, 3);

  return (
    <div className="flex min-h-screen flex-col bg-[#FAFAFA] text-zinc-950 lg:flex-row">
      <AppSidebar
        site={dashboard.site}
        activeView={activeView}
        onSelectView={setActiveView}
        anomalyCount={dashboard.anomalies.length}
        coveredPct={dashboard.current_kpis.covered_pct}
        onOpenAgent={() => {
          setAgentTab("executive");
          setAgentDrawerOpen(true);
        }}
      />

      <div className="flex min-w-0 flex-1 flex-col">
        <HeaderBar
          site={dashboard.site}
          activeView={activeView}
          months={dashboard.active_months}
          selectedMonth={dashboard.selected_month}
          onSelectMonth={(ym) => {
            setSelectedMonth(ym);
            setVoiceScript(null);
            setVoiceBadge(null);
          }}
          tc={tc}
          onChangeTc={setTc}
          hasSeptember={dashboard.has_september}
          isSpeaking={isSpeaking}
          voiceLoading={voiceLoading}
          onToggleVoice={handleToggleVoice}
          onOpenUpload={() => setUploadOpen(true)}
          onOpenAgent={() => {
            setAgentTab("executive");
            setAgentDrawerOpen(true);
          }}
          onResetDemo={handleResetDemo}
        />

        <main className="mx-auto w-full max-w-[1440px] flex-1 space-y-5 px-4 py-5 sm:px-6">
          {bannerInsight && (
            <div className="rounded-lg border border-zinc-200 bg-white px-4 py-2.5 text-xs text-zinc-800 shadow-2xs">
              <strong className="font-semibold text-[#0052CC]">Agente Medallón en vivo:</strong>{" "}
              {bannerInsight}
            </div>
          )}

          {voiceScript && (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-zinc-200 bg-white px-4 py-2.5 text-xs text-zinc-700 shadow-2xs">
              <div className="flex items-start gap-2">
                <Volume2 className="mt-0.5 h-4 w-4 shrink-0 text-[#0052CC]" />
                <p>{voiceScript}</p>
              </div>
              {voiceBadge && (
                <span className="rounded border border-zinc-200 bg-zinc-50 px-2 py-0.5 text-[10px] font-medium text-zinc-700">
                  {voiceBadge}
                </span>
              )}
            </div>
          )}

          {activeView === "overview" && (
            <>
              <ExecutiveKpis
                kpis={dashboard.current_kpis}
                simulation={simulation}
                tc={tc}
              />

              <div className="grid grid-cols-1 gap-4 xl:grid-cols-12">
                <div className="xl:col-span-8">
                  <ForensicChart
                    monthly={dashboard.monthly_forensic}
                    current={dashboard.current_kpis}
                    hourly={dashboard.hourly_profile}
                    forecast={dashboard.forecast_30d}
                    onNavigatePeakGuard={() => setActiveView("peakguard")}
                  />
                </div>

                {/* Top 3 Prioridades Operativas (sin saturar la pantalla principal) */}
                <section className="flex h-full flex-col justify-between rounded-xl border border-zinc-200 bg-white p-5 shadow-2xs xl:col-span-4">
                  <div>
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        <Flame className="h-4 w-4 text-rose-600" />
                        <h2 className="text-sm font-semibold tracking-tight text-zinc-950">
                          Prioridades de Ahorro
                        </h2>
                      </div>
                      <button
                        type="button"
                        onClick={() => setActiveView("unifilar")}
                        className="text-xs font-medium text-[#0052CC] hover:underline"
                      >
                        Ver {dashboard.anomalies.length} →
                      </button>
                    </div>
                    <p className="mt-0.5 text-xs text-zinc-500">
                      Principales tableros auditados listos para intervención técnica.
                    </p>

                    <div className="mt-4 divide-y divide-zinc-200 rounded-lg border border-zinc-200">
                      {topPriorities.map((a) => (
                        <div key={a.anomaly_id} className="p-3">
                          <div className="flex items-center justify-between gap-2">
                            <code className="rounded bg-zinc-100 px-1.5 py-0.5 font-mono text-[10px] font-medium text-zinc-800">
                              {a.dwg_code}
                            </code>
                            <span className="text-xs font-semibold text-rose-600 tabular-nums">
                              {formatPEN(a.est_impact_pen)}
                              <span className="font-normal text-zinc-500">
                                {a.billing_scope === "MENSUAL" ? "/mes" : " (ev.)"}
                              </span>
                            </span>
                          </div>
                          <p className="mt-1.5 line-clamp-2 text-xs font-medium text-zinc-900">
                            {a.title}
                          </p>
                          <div className="mt-2 flex items-center justify-between">
                            <span className="text-[10px] uppercase tracking-wide text-zinc-400">
                              {a.category === "SISTEMICO" ? "Sistémico" : "Evento Puntual"}
                            </span>
                            <button
                              type="button"
                              onClick={() => handleGenerateWorkOrder(a.anomaly_id)}
                              className="inline-flex items-center gap-1 rounded border border-zinc-200 bg-white px-2 py-1 text-[11px] font-medium text-zinc-800 transition hover:bg-zinc-950 hover:text-white"
                            >
                              <Send className="h-3 w-3" />
                              <span>Orden WhatsApp</span>
                            </button>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>

                  <div className="mt-4 space-y-2 border-t border-zinc-100 pt-3">
                    <button
                      type="button"
                      onClick={() => {
                        setAgentTab("executive");
                        setAgentDrawerOpen(true);
                      }}
                      className="flex w-full items-center justify-between rounded-md bg-zinc-950 px-3.5 py-2.5 text-xs font-medium text-white transition hover:bg-zinc-800"
                    >
                      <span className="flex items-center gap-2">
                        <Sparkles className="h-3.5 w-3.5 text-blue-400" />
                        <span>Preguntar al Copiloto Agéntico (DuckDB)</span>
                      </span>
                      <ArrowRight className="h-3.5 w-3.5 text-zinc-400" />
                    </button>
                  </div>
                </section>
              </div>
            </>
          )}

          {activeView === "peakguard" && (
            <PeakGuardReplay tc={tc} onTriggerWorkOrder={handleGenerateWorkOrder} />
          )}

          {activeView === "unifilar" && (
            <CircuitParetoMap
              circuits={dashboard.pareto_circuits}
              anomalies={dashboard.anomalies}
              coveredPct={dashboard.current_kpis.covered_pct}
              unmeteredPct={dashboard.current_kpis.unmetered_pct}
              onGenerateWorkOrder={handleGenerateWorkOrder}
              onOpenUnifilarModal={() => setUnifilarOpen(true)}
            />
          )}

          {activeView === "simulator" && (
            <PeakShavingSim
              peakShavingKw={peakShavingKw}
              nightReductionPct={nightReductionPct}
              reactiveFixPct={reactiveFixPct}
              numSites={numSites}
              onChange={(next) => {
                if (next.peakShavingKw !== undefined) setPeakShavingKw(next.peakShavingKw);
                if (next.nightReductionPct !== undefined)
                  setNightReductionPct(next.nightReductionPct);
                if (next.reactiveFixPct !== undefined) setReactiveFixPct(next.reactiveFixPct);
                if (next.numSites !== undefined) setNumSites(next.numSites);
              }}
              simulation={simulation}
              onOpenBusinessCase={() => setBusinessCaseOpen(true)}
              onGenerateWorkOrder={handleGenerateWorkOrder}
            />
          )}
        </main>
      </div>

      <LinearAgentDrawer
        open={agentDrawerOpen}
        onClose={() => setAgentDrawerOpen(false)}
        activeTab={agentTab}
        onTabChange={setAgentTab}
        tc={tc}
        selectedMonth={dashboard.selected_month}
        monthLabel={dashboard.current_kpis.label}
        workOrder={workOrder}
        onSelectWorkOrder={handleGenerateWorkOrder}
        onNavigateSimulator={() => {
          setAgentDrawerOpen(false);
          setActiveView("simulator");
        }}
      />

      <PdfUploadModal
        open={uploadOpen}
        tc={tc}
        onClose={() => setUploadOpen(false)}
        onSuccess={(nextDash, insight) => {
          setDashboard(nextDash);
          setSelectedMonth(nextDash.selected_month);
          setBannerInsight(insight);
          setVoiceScript(null);
          setVoiceBadge(null);
        }}
      />

      <UnifilarModal
        open={unifilarOpen}
        circuits={dashboard.pareto_circuits}
        coveredPct={dashboard.current_kpis.covered_pct}
        unmeteredPct={dashboard.current_kpis.unmetered_pct}
        onClose={() => setUnifilarOpen(false)}
        onGenerateWorkOrder={handleGenerateWorkOrder}
      />

      <BusinessCaseModal
        open={businessCaseOpen}
        dashboard={dashboard}
        simulation={simulation}
        onClose={() => setBusinessCaseOpen(false)}
      />
    </div>
  );
}
