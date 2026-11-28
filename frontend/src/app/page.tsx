"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { AlertCircle, Volume2 } from "lucide-react";
import {
  fetchDashboard,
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
import { HeaderBar } from "@/components/HeaderBar";
import { ExecutiveKpis } from "@/components/ExecutiveKpis";
import { ForensicChart } from "@/components/ForensicChart";
import { PeakShavingSim } from "@/components/PeakShavingSim";
import { CircuitParetoMap } from "@/components/CircuitParetoMap";
import { DualAgentPanel } from "@/components/DualAgentPanel";
import { PdfUploadModal } from "@/components/PdfUploadModal";
import { UnifilarModal } from "@/components/UnifilarModal";
import { BusinessCaseModal } from "@/components/BusinessCaseModal";

export default function HomePage() {
  const [tc, setTc] = useState<number>(3.75);
  const [selectedMonth, setSelectedMonth] = useState<string | undefined>(undefined);
  const [dashboard, setDashboard] = useState<DashboardPayload | null>(null);
  const [simulation, setSimulation] = useState<SimulationResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Sliders del simulador
  const [peakShavingKw, setPeakShavingKw] = useState<number>(45);
  const [nightReductionPct, setNightReductionPct] = useState<number>(80);
  const [reactiveFixPct, setReactiveFixPct] = useState<number>(100);
  const [numSites, setNumSites] = useState<number>(10);

  // Multi-Agente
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
        <h1 className="mt-3 text-lg font-semibold text-slate-900">
          Backend FastAPI no disponible
        </h1>
        <p className="mt-1 text-xs text-slate-600">{error}</p>
        <button
          type="button"
          onClick={() => loadAll(tc, selectedMonth)}
          className="mt-4 rounded-xl bg-emerald-600 px-4 py-2 text-xs font-semibold text-white hover:bg-emerald-700"
        >
          Reintentar conexión
        </button>
      </main>
    );
  }

  if (!dashboard) {
    return (
      <main className="flex min-h-screen items-center justify-center bg-slate-50 text-xs font-medium text-slate-500">
        Cargando Centro de Mando Ejecutivo Zeia Copilot...
      </main>
    );
  }

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      <HeaderBar
        site={dashboard.site}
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
        onOpenUnifilar={() => setUnifilarOpen(true)}
        onOpenUpload={() => setUploadOpen(true)}
        onResetDemo={handleResetDemo}
      />

      <main className="mx-auto max-w-[1440px] space-y-4 px-4 py-4 sm:px-6">
        {bannerInsight && (
          <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs text-emerald-950 shadow-2xs">
            <strong className="text-emerald-800">Agente Medallón en vivo:</strong>{" "}
            {bannerInsight}
          </div>
        )}

        {voiceScript && (
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-white px-4 py-2 text-xs text-slate-700 shadow-2xs">
            <div className="flex items-start gap-2">
              <Volume2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" />
              <p>{voiceScript}</p>
            </div>
            {voiceBadge && (
              <span className="rounded-full bg-emerald-100 px-2.5 py-0.5 text-[10px] font-semibold text-emerald-800">
                {voiceBadge}
              </span>
            )}
          </div>
        )}

        {/* Fila 1: 4 Hero KPIs con separación estricta Auditado vs Proyección */}
        <ExecutiveKpis
          kpis={dashboard.current_kpis}
          simulation={simulation}
          tc={tc}
        />

        {/* Fila 2: Dual Cockpit Above-the-Fold (Forense/Peak-Guard/Unifilar + Copiloto Agéntico) */}
        <div className="grid grid-cols-1 gap-4 xl:grid-cols-12">
          <div className="xl:col-span-7">
            <ForensicChart
              monthly={dashboard.monthly_forensic}
              current={dashboard.current_kpis}
              hourly={dashboard.hourly_profile}
              forecast={simulation?.forecast_30d ?? dashboard.forecast_30d}
              circuits={dashboard.pareto_circuits}
              tc={tc}
              onGenerateWorkOrder={handleGenerateWorkOrder}
              onOpenUnifilarModal={() => setUnifilarOpen(true)}
            />
          </div>
          <div className="xl:col-span-5">
            <DualAgentPanel
              activeTab={agentTab}
              onTabChange={setAgentTab}
              tc={tc}
              selectedMonth={dashboard.selected_month}
              workOrder={workOrder}
              onSelectWorkOrder={handleGenerateWorkOrder}
            />
          </div>
        </div>

        {/* Fila 3: Simulador Multi-Sede + Alertas Auditadas / Pareto */}
        <div className="grid grid-cols-1 gap-4 xl:grid-cols-12">
          <div className="xl:col-span-5">
            <PeakShavingSim
              peakShavingKw={peakShavingKw}
              nightReductionPct={nightReductionPct}
              reactiveFixPct={reactiveFixPct}
              numSites={numSites}
              onChange={(next) => {
                if (next.peakShavingKw !== undefined) setPeakShavingKw(next.peakShavingKw);
                if (next.nightReductionPct !== undefined)
                  setNightReductionPct(next.nightReductionPct);
                if (next.reactiveFixPct !== undefined)
                  setReactiveFixPct(next.reactiveFixPct);
                if (next.numSites !== undefined) setNumSites(next.numSites);
              }}
              simulation={simulation}
              onOpenBusinessCase={() => setBusinessCaseOpen(true)}
            />
          </div>
          <div className="xl:col-span-7">
            <CircuitParetoMap
              circuits={dashboard.pareto_circuits}
              anomalies={dashboard.anomalies}
              onGenerateWorkOrder={handleGenerateWorkOrder}
            />
          </div>
        </div>
      </main>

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
