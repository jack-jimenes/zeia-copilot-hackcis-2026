"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { AlertCircle, CheckCircle2, Sparkles, Volume2 } from "lucide-react";
import {
  fetchDashboard,
  fetchPortfolio,
  formatPEN,
  postSimulate,
  postToggleAction,
  postVoiceBriefing,
  resetDemoSeed,
} from "@/lib/api";
import type {
  DashboardPayload,
  PortfolioPayload,
  SimulationResult,
} from "@/lib/types";
import { AppSidebar, type NavView } from "@/components/AppSidebar";
import { HeaderBar } from "@/components/HeaderBar";
import { ExecutiveKpis } from "@/components/ExecutiveKpis";
import { ForensicChart } from "@/components/ForensicChart";
import { SavingsLedgerPanel } from "@/components/SavingsLedgerPanel";
import { PortfolioView } from "@/components/PortfolioView";
import { CircuitParetoMap } from "@/components/CircuitParetoMap";
import { PeakShavingSim } from "@/components/PeakShavingSim";
import { LinearAgentDrawer } from "@/components/LinearAgentDrawer";
import { PdfUploadModal } from "@/components/PdfUploadModal";
import { UnifilarModal } from "@/components/UnifilarModal";
import { BusinessCaseModal } from "@/components/BusinessCaseModal";

export default function HomePage() {
  const [tc, setTc] = useState<number>(3.75);
  const [selectedMonth, setSelectedMonth] = useState<string | undefined>(undefined);
  const [siteId, setSiteId] = useState<string>("salaverry");
  const [dashboard, setDashboard] = useState<DashboardPayload | null>(null);
  const [portfolio, setPortfolio] = useState<PortfolioPayload | null>(null);
  const [simulation, setSimulation] = useState<SimulationResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Navegación ejecutiva
  const [activeView, setActiveView] = useState<NavView>("overview");
  const [selectedAreaId, setSelectedAreaId] = useState<string | undefined>(undefined);

  // Simulador multi-sede
  const [peakShavingKw, setPeakShavingKw] = useState<number>(45);
  const [nightReductionPct, setNightReductionPct] = useState<number>(80);
  const [reactiveFixPct, setReactiveFixPct] = useState<number>(100);
  const [numSites, setNumSites] = useState<number>(10);

  // Copiloto Linear Drawer
  const [agentDrawerOpen, setAgentDrawerOpen] = useState(false);

  // Voz & Modales
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const [isSpeaking, setIsSpeaking] = useState(false);
  const [voiceLoading, setVoiceLoading] = useState(false);
  const [voiceScript, setVoiceScript] = useState<string | null>(null);
  const [voiceBadge, setVoiceBadge] = useState<string | null>(null);
  const [uploadOpen, setUploadOpen] = useState(false);
  const [uploadTab, setUploadTab] = useState<"monthly" | "onboard">("monthly");
  const [unifilarOpen, setUnifilarOpen] = useState(false);
  const [businessCaseOpen, setBusinessCaseOpen] = useState(false);
  const [bannerInsight, setBannerInsight] = useState<string | null>(null);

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
    async (nextTc: number, month: string | undefined, nextSiteId: string, signal?: AbortSignal) => {
      try {
        setError(null);
        const [data, port] = await Promise.all([
          fetchDashboard(nextTc, month, nextSiteId),
          fetchPortfolio(nextTc, month),
        ]);
        if (signal?.aborted) return;
        setDashboard(data);
        setPortfolio(port);
        setSelectedMonth(data.selected_month);
      } catch (err) {
        if (signal?.aborted) return;
        setError(
          err instanceof Error
            ? err.message
            : "No se pudo conectar con el servicio de análisis."
        );
      }
    },
    []
  );

  useEffect(() => {
    const controller = new AbortController();
    loadAll(tc, selectedMonth, siteId, controller.signal);
    return () => controller.abort();
  }, [tc, selectedMonth, siteId, loadAll]);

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
      site_id: siteId,
    })
      .then((res) => {
        if (active) setSimulation(res);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [dashboard, tc, siteId, peakShavingKw, nightReductionPct, reactiveFixPct, numSites]);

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
      const res = await postVoiceBriefing({
        tc,
        month: dashboard.selected_month,
        site_id: siteId,
      });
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

  async function handleToggleAction(actionId: string, approved: boolean) {
    if (!dashboard) return;
    setDashboard((prev) =>
      prev
        ? {
            ...prev,
            savings_ledger: prev.savings_ledger.map((it) =>
              it.action_id === actionId ? { ...it, approved } : it
            ),
            proactive_decision:
              prev.proactive_decision && prev.proactive_decision.action_id === actionId
                ? { ...prev.proactive_decision, approved }
                : prev.proactive_decision,
          }
        : prev
    );
    try {
      await postToggleAction({
        site_id: dashboard.site_id,
        action_id: actionId,
        approved,
      });
    } catch {
      // Revert only on network error via reload
      loadAll(tc, selectedMonth, siteId);
    }
  }

  async function handleResetDemo() {
    const data = await resetDemoSeed(tc);
    setSiteId("salaverry");
    setDashboard(data);
    setSelectedMonth(data.selected_month);
    setBannerInsight(null);
    setVoiceScript(null);
    setVoiceBadge(null);
    fetchPortfolio(tc, data.selected_month).then(setPortfolio).catch(() => {});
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
          onClick={() => loadAll(tc, selectedMonth, siteId)}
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
        Cargando Consola Ejecutiva Zeia...
      </main>
    );
  }

  return (
    <div className="flex min-h-screen flex-col bg-[#FAFAFA] text-zinc-950 lg:flex-row">
      <AppSidebar
        activeView={activeView}
        onSelectView={setActiveView}
        activeSiteName={dashboard.site.branch}
        dataStatus={dashboard.data_status}
        isSimulated={dashboard.is_simulated}
        onResetSiteToSalaverry={() => setSiteId("salaverry")}
        coveredPct={dashboard.current_kpis.covered_pct}
        siteCountBadge={`${portfolio?.portfolio_kpis.audited_sites ?? 1}+${portfolio?.portfolio_kpis.simulated_preview_sites ?? 5}`}
      />

      <div className="flex min-w-0 flex-1 flex-col">
        <HeaderBar
          site={dashboard.site}
          siteId={siteId}
          availableSites={dashboard.available_sites || []}
          dataStatus={dashboard.data_status}
          isSimulated={dashboard.is_simulated}
          onSelectSite={(nextId) => {
            setSiteId(nextId);
            setVoiceScript(null);
            setVoiceBadge(null);
          }}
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
          onOpenUpload={(tab = "monthly") => {
            setUploadTab(tab);
            setUploadOpen(true);
          }}
          onOpenAgent={() => setAgentDrawerOpen(true)}
          onResetDemo={handleResetDemo}
        />

        <main className="mx-auto w-full max-w-[1440px] flex-1 space-y-5 px-4 py-5 sm:px-6">
          {bannerInsight && (
            <div className="rounded-lg border border-zinc-200 bg-white px-4 py-2.5 text-xs text-zinc-800 shadow-2xs">
              <strong className="font-semibold text-[#0052CC]">Diagnóstico actualizado:</strong>{" "}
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
              {dashboard.proactive_decision && (
                <section
                  aria-label="Decisión prioritaria del mes"
                  className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-blue-200 bg-blue-50/50 px-4 py-3 text-xs shadow-2xs"
                >
                  <div className="flex items-start gap-2.5">
                    <Sparkles className="mt-0.5 h-4 w-4 shrink-0 text-[#0052CC]" />
                    <div>
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="rounded bg-[#0052CC] px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-white">
                          Decisión #1 del mes
                        </span>
                        <span className="font-semibold text-zinc-950">
                          {dashboard.proactive_decision.title}
                        </span>
                      </div>
                      <p className="mt-1 text-[11px] text-zinc-600">
                        {dashboard.proactive_decision.why_now} · Ahorro estimado:{" "}
                        <strong className="font-semibold text-zinc-950 tabular-nums">
                          {formatPEN(dashboard.proactive_decision.monthly_savings_pen)}/mes
                        </strong>{" "}
                        ({formatPEN(dashboard.proactive_decision.annual_savings_pen)}/año)
                      </p>
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() =>
                      handleToggleAction(
                        dashboard.proactive_decision!.action_id,
                        !dashboard.proactive_decision!.approved
                      )
                    }
                    className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition ${
                      dashboard.proactive_decision.approved
                        ? "border border-emerald-200 bg-emerald-50 text-emerald-800 hover:bg-emerald-100"
                        : "bg-zinc-950 text-white hover:bg-zinc-800"
                    }`}
                  >
                    <CheckCircle2 className="h-3.5 w-3.5" />
                    <span>
                      {dashboard.proactive_decision.approved
                        ? "Medida aprobada en web"
                        : "Aprobar medida"}
                    </span>
                  </button>
                </section>
              )}

              <ExecutiveKpis
                kpis={dashboard.current_kpis}
                simulation={simulation}
                tc={tc}
                dataStatus={dashboard.data_status}
              />

              <div className="grid grid-cols-1 gap-4 xl:grid-cols-12">
                <div className="xl:col-span-8">
                  <ForensicChart
                    monthly={dashboard.monthly_forensic}
                    current={dashboard.current_kpis}
                    hourly={dashboard.hourly_profile}
                    forecast={simulation?.forecast_30d ?? dashboard.forecast_30d}
                    tc={tc}
                    siteId={siteId}
                    onNavigateSimulator={() => setActiveView("simulator")}
                  />
                </div>

                <div className="xl:col-span-4">
                  <SavingsLedgerPanel
                    items={dashboard.savings_ledger}
                    onInspectArea={(areaId) => {
                      setSelectedAreaId(areaId);
                      setActiveView("infrastructure");
                    }}
                    onOpenSimulator={() => setActiveView("simulator")}
                    onToggleAction={handleToggleAction}
                  />
                </div>
              </div>
            </>
          )}

          {activeView === "portfolio" && (
            <PortfolioView
              portfolio={portfolio}
              onSelectSite={(nextSiteId) => {
                setSiteId(nextSiteId);
                setActiveView("infrastructure");
              }}
              onNavigateSimulator={() => setActiveView("simulator")}
              onOpenOnboard={() => {
                setUploadTab("onboard");
                setUploadOpen(true);
              }}
            />
          )}

          {activeView === "infrastructure" && (
            <CircuitParetoMap
              siteName={dashboard.site.branch}
              dataStatus={dashboard.data_status}
              isSimulated={dashboard.is_simulated}
              areas={dashboard.business_areas}
              floors={dashboard.floor_comparison}
              selectedAreaId={selectedAreaId}
              onOpenUnifilarModal={() => setUnifilarOpen(true)}
              onNavigateSimulator={() => setActiveView("simulator")}
              onResetToSalaverry={() => setSiteId("salaverry")}
            />
          )}

          {activeView === "simulator" && (
            <PeakShavingSim
              activeSiteName={dashboard.site.branch}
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
            />
          )}
        </main>
      </div>

      <LinearAgentDrawer
        open={agentDrawerOpen}
        onClose={() => setAgentDrawerOpen(false)}
        tc={tc}
        siteId={siteId}
        siteName={dashboard.site.branch}
        selectedMonth={dashboard.selected_month}
        monthLabel={dashboard.current_kpis.label}
        onNavigateInfrastructure={() => {
          setAgentDrawerOpen(false);
          setActiveView("infrastructure");
        }}
        onNavigateSimulator={() => {
          setAgentDrawerOpen(false);
          setActiveView("simulator");
        }}
      />

      <PdfUploadModal
        open={uploadOpen}
        defaultTab={uploadTab}
        tc={tc}
        onClose={() => setUploadOpen(false)}
        onSuccess={(nextDash, insight) => {
          setSiteId("salaverry");
          setDashboard(nextDash);
          setSelectedMonth(nextDash.selected_month);
          setBannerInsight(insight);
          setVoiceScript(null);
          setVoiceBadge(null);
          fetchPortfolio(tc, nextDash.selected_month).then(setPortfolio).catch(() => {});
        }}
        onOnboardSuccess={(newSiteId, message) => {
          setSiteId(newSiteId);
          setBannerInsight(message);
          setVoiceScript(null);
          setVoiceBadge(null);
          loadAll(tc, selectedMonth, newSiteId);
        }}
      />

      <UnifilarModal
        open={unifilarOpen}
        siteName={dashboard.site.branch}
        supplyId={dashboard.site.supply_id}
        planAssetUrl={dashboard.plan_asset_url}
        areas={dashboard.business_areas}
        coveredPct={dashboard.current_kpis.covered_pct}
        unmeteredPct={dashboard.current_kpis.unmetered_pct}
        onClose={() => setUnifilarOpen(false)}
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
