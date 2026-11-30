"use client";

import { useEffect, useRef, useState } from "react";
import { AlertCircle, AudioLines, Building2, CalendarDays, ChartNoAxesColumnIncreasing, Layers3, LoaderCircle, MessageCircle, Square, Volume2 } from "lucide-react";
import {
  fetchDashboard,
  fetchPortfolio,
  postSimulate,
  postVoiceBriefing,
  resetDemoSeed,
} from "@/lib/api";
import type {
  DashboardPayload,
  PortfolioPayload,
  SimulationResult,
} from "@/lib/types";
import { EnergyReport } from "@/components/EnergyReport";
import { BuildingExplorer } from "@/components/BuildingExplorer";
import { PortfolioView } from "@/components/PortfolioView";
import { PeakShavingSim } from "@/components/PeakShavingSim";
import { PeakGuardReplay } from "@/components/PeakGuardReplay";
import { LinearAgentDrawer } from "@/components/LinearAgentDrawer";
import { PdfUploadModal } from "@/components/PdfUploadModal";
import { UnifilarModal } from "@/components/UnifilarModal";
import { BusinessCaseModal } from "@/components/BusinessCaseModal";

const tc = 3.75;

export default function HomePage() {
  const [selectedMonth, setSelectedMonth] = useState<string | undefined>(undefined);
  const [siteId, setSiteId] = useState<string>("salaverry");
  const [dashboard, setDashboard] = useState<DashboardPayload | null>(null);
  const [portfolio, setPortfolio] = useState<PortfolioPayload | null>(null);
  const [simulation, setSimulation] = useState<SimulationResult | null>(null);
  const [simulationError, setSimulationError] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [retry, setRetry] = useState(0);

  // Navegación ejecutiva
  const [activeView, setActiveView] = useState<"overview" | "infrastructure">("overview");
  const [selectedAreaId, setSelectedAreaId] = useState("iluminacion");
  const [extra, setExtra] = useState<"portfolio" | "simulator" | "replay" | null>(null);

  // Simulador multi-sede
  const [peakShavingKw, setPeakShavingKw] = useState<number>(45);
  const [nightReductionPct, setNightReductionPct] = useState<number>(80);
  const [reactiveFixPct, setReactiveFixPct] = useState<number>(100);
  const [numSites, setNumSites] = useState<number>(10);

  // Copiloto Linear Drawer
  const [agentDrawerOpen, setAgentDrawerOpen] = useState(false);

  // Voz & Modales
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const voiceRequest = useRef(0);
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

  useEffect(() => {
    const controller = new AbortController();
    Promise.all([
      fetchDashboard(tc, selectedMonth, siteId),
      fetchPortfolio(tc, selectedMonth).catch(() => null),
    ]).then(([data, port]) => {
        if (controller.signal.aborted) return;
        setError(null);
        setDashboard(data);
        setPortfolio(port);
        if (selectedMonth && selectedMonth !== data.selected_month) setSelectedMonth(data.selected_month);
      }).catch((err: unknown) => {
        if (controller.signal.aborted) return;
        setError(
          err instanceof Error
            ? err.message
            : "No se pudo conectar con el servicio de análisis."
        );
      });
    return () => controller.abort();
  }, [selectedMonth, siteId, retry]);

  useEffect(() => {
    if (!dashboard || extra !== "simulator") return;
    let active = true;
    const timer = window.setTimeout(() => {
      setSimulationError(false);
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
        .catch(() => {
          if (active) {
            setSimulation(null);
            setSimulationError(true);
          }
        });
    }, 200);
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [dashboard, extra, siteId, peakShavingKw, nightReductionPct, reactiveFixPct, numSites]);

  function stopVoice() {
    voiceRequest.current++;
    audioRef.current?.pause();
    audioRef.current = null;
    window.speechSynthesis?.cancel();
    setVoiceLoading(false);
    setIsSpeaking(false);
    setVoiceScript(null);
    setVoiceBadge(null);
  }

  async function handleToggleVoice() {
    if (isSpeaking) {
      stopVoice();
      return;
    }
    if (!dashboard) return;
    const request = ++voiceRequest.current;
    setVoiceLoading(true);
    setVoiceBadge(null);
    try {
      const res = await postVoiceBriefing({
        tc,
        month: dashboard.selected_month,
        site_id: siteId,
      });
      if (request !== voiceRequest.current) return;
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
          if (request !== voiceRequest.current) return;
          audioRef.current = null;
          setIsSpeaking(false);
        };
        audio.onerror = () => {
          if (request !== voiceRequest.current) return;
          audioRef.current = null;
          setVoiceBadge("Audio no disponible");
          setIsSpeaking(false);
        };
        setIsSpeaking(true);
        await audio.play();
      } else if (typeof window !== "undefined" && "speechSynthesis" in window) {
        window.speechSynthesis.cancel();
        const utter = new SpeechSynthesisUtterance(res.script);
        utter.lang = res.lang || "es-PE";
        utter.rate = 1.03;
        utter.onend = () => { if (request === voiceRequest.current) setIsSpeaking(false); };
        utter.onerror = () => { if (request === voiceRequest.current) {setIsSpeaking(false); setVoiceBadge("Audio no disponible");} };
        setIsSpeaking(true);
        window.speechSynthesis.speak(utter);
      }
    } catch {
      if (request === voiceRequest.current) {
        setIsSpeaking(false);
        setVoiceBadge("No se pudo reproducir el resumen. Vuelve a intentarlo.");
      }
    } finally {
      if (request === voiceRequest.current) setVoiceLoading(false);
    }
  }

  async function handleResetDemo() {
    if (!window.confirm("¿Restablecer la demo y borrar las sedes y aprobaciones guardadas?")) return;
    const data = await resetDemoSeed(tc);
    setSiteId("salaverry");
    setDashboard(data);
    setSelectedMonth(data.selected_month);
    setBannerInsight(null);
    stopVoice();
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
          onClick={() => setRetry(value => value + 1)}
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

  function inspect(area: string) {
    setSelectedAreaId(area);
    setExtra(null);
    setActiveView("infrastructure");
    window.scrollTo({ top: 0 });
  }
  function changeContext(nextSite: string, month: string | undefined) {
    setSiteId(nextSite);
    setSelectedMonth(month);
    stopVoice();
    setBannerInsight(null);
  }
  const pending = siteId !== dashboard.site_id || (selectedMonth && selectedMonth !== dashboard.selected_month);
  const voiceLabel = voiceLoading ? "Preparando resumen" : isSpeaking ? "Detener lectura" : "Escuchar resumen";
  return (
    <div className="energy-app">
      <header className="report-header"><div className="header-inner">
        <div className="wordmark"><span><AudioLines size={25} /></span>zeia</div>
        <nav aria-label="Navegación principal">
          <button aria-current={activeView === "overview" ? "page" : undefined} onClick={() => {setActiveView("overview"); setExtra(null)}}><ChartNoAxesColumnIncreasing size={17}/>Gasto y oportunidades</button>
          <button aria-current={activeView === "infrastructure" ? "page" : undefined} onClick={() => {setActiveView("infrastructure"); setExtra(null)}}><Layers3 size={17}/>Infraestructura</button>
        </nav>
        <button className="ask-agent" onClick={() => setAgentDrawerOpen(true)} disabled={Boolean(pending)}><MessageCircle size={16}/>Preguntar a Zeia</button>
      </div></header>
      <main className="report-main">
        <div className="context-row">
          <label className="context-control"><Building2 size={16}/><span className="sr-only">Sede</span><select aria-label="Sede" value={extra === "portfolio" ? "portfolio" : siteId} onChange={e => {
            if (e.target.value === "portfolio") {setActiveView("overview"); setExtra("portfolio");}
            else {setExtra(null); changeContext(e.target.value, selectedMonth);}
          }}>
            <option value="portfolio">Comparar sedes</option>
            {dashboard.available_sites.map(site => <option key={site.site_id} value={site.site_id}>{site.name}{site.is_simulated ? " · Proyección" : ""}</option>)}
          </select></label>
          <label className="context-control"><CalendarDays size={16}/><span className="sr-only">Período</span><select aria-label="Período" value={selectedMonth ?? dashboard.selected_month} onChange={e => changeContext(siteId,e.target.value)}>
            {dashboard.active_months.map(m => <option key={m.ym} value={m.ym}>{m.label}</option>)}
          </select></label>
          <div className="context-actions">
          <button type="button" className="listen-button" title={voiceLabel} aria-label={voiceLabel}
            disabled={voiceLoading || Boolean(pending) || tc !== dashboard.exchange_rate} onClick={handleToggleVoice}>
            {voiceLoading ? <LoaderCircle className="animate-spin motion-reduce:animate-none" size={18}/> : isSpeaking ? <Square size={16}/> : <Volume2 size={19}/>}
            <span>{voiceLabel}</span>
          </button>
          <details className="tools-menu"><summary>Herramientas</summary><div onClick={e => {
            if (e.target instanceof HTMLButtonElement) e.currentTarget.closest("details")?.removeAttribute("open");
          }}>
            <button onClick={() => {setUploadTab("monthly"); setUploadOpen(true)}}>Cargar recibo</button>
            <button onClick={() => {setUploadTab("onboard"); setUploadOpen(true)}}>Incorporar sede</button>
            {dashboard.demo_tools_enabled && <button onClick={handleResetDemo}>Restablecer datos de demo</button>}
          </div></details>
          </div>
        </div>
        {bannerInsight && <p role="status" className="status-note">{bannerInsight}</p>}
        {(voiceScript || voiceBadge) && <p role="status" className="status-note">{voiceScript} {voiceBadge && <small>{voiceScript && " · "}{voiceBadge}</small>}</p>}
        {pending ? <p role="status">Cargando la sede y el período…</p> : <>
          <div className="report-title">
            <div>
              <h1>{extra === "simulator" ? "Simular ahorro" : extra === "portfolio" ? "Comparar sedes" : extra === "replay" ? "Revisar picos de demanda" : activeView === "overview" ? "Gasto y oportunidades" : "Infraestructura"}</h1>
              <p>{dashboard.site.branch} · {dashboard.current_kpis.label}</p>
            </div>
            {!extra && activeView === "overview" && <button className="simulate-action" onClick={() => setExtra("simulator")}>Simular ahorro</button>}
            {!extra && activeView === "infrastructure" && dashboard.site_id === "salaverry" &&
              <button className="simulate-action" onClick={() => setExtra("replay")}>Revisar picos de demanda</button>}
          </div>
          {dashboard.site_id !== "salaverry" && <p className="status-note">{dashboard.is_simulated ? "Sede simulada" : "Sede incorporada"} · Las estimaciones por área se basan en el perfil de referencia de Salaverry.</p>}
          {activeView === "overview" && !extra && <EnergyReport data={dashboard} onInspect={inspect} onMonth={m => changeContext(siteId,m)}/>}
          {activeView === "infrastructure" && !extra && <BuildingExplorer key={`${siteId}/${dashboard.selected_month}/${selectedAreaId}`} data={dashboard} areaId={selectedAreaId} onArea={setSelectedAreaId} onPlan={() => setUnifilarOpen(true)}/>}
          {extra && <button className="simple-link back-link" onClick={() => setExtra(null)}>{activeView === "infrastructure" ? "Volver a infraestructura" : "Volver al resumen"}</button>}
          {extra === "replay" && <PeakGuardReplay tc={tc} siteId={siteId} onNavigateSimulator={() => setExtra("simulator")} />}
          {extra === "portfolio" && <PortfolioView portfolio={portfolio} onSelectSite={id => {changeContext(id, selectedMonth); setExtra(null)}} onNavigateSimulator={() => setExtra("simulator")} onOpenOnboard={() => {setUploadTab("onboard"); setUploadOpen(true)}}/>}
          {extra === "simulator" && simulationError && <p role="alert" className="status-note">No se pudo calcular el escenario. Ajusta un control para volver a intentarlo.</p>}
          {extra === "simulator" && (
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
        </>}
      </main>

      <LinearAgentDrawer
        key={`${dashboard.site_id}/${dashboard.selected_month}`}
        open={agentDrawerOpen}
        onClose={() => setAgentDrawerOpen(false)}
        tc={tc}
        siteId={dashboard.site_id}
        siteName={dashboard.site.branch}
        selectedMonth={dashboard.selected_month}
        monthLabel={dashboard.current_kpis.label}
        onNavigateInfrastructure={() => {
          setAgentDrawerOpen(false);
          inspect("iluminacion");
        }}
        onNavigateSimulator={() => {
          setAgentDrawerOpen(false);
          setActiveView("overview");
          setExtra("simulator");
        }}
      />

      <PdfUploadModal
        open={uploadOpen}
        demoToolsEnabled={dashboard.demo_tools_enabled}
        defaultTab={uploadTab}
        tc={tc}
        onClose={() => setUploadOpen(false)}
        onSuccess={(nextDash, insight) => {
          setSiteId("salaverry");
          setDashboard(nextDash);
          setSelectedMonth(nextDash.selected_month);
          setBannerInsight(insight);
          stopVoice();
          fetchPortfolio(tc, nextDash.selected_month).then(setPortfolio).catch(() => {});
        }}
        onOnboardSuccess={(newSiteId, message) => {
          setSiteId(newSiteId);
          setBannerInsight(message);
          stopVoice();
        }}
      />

      <UnifilarModal
        open={unifilarOpen}
        siteName={dashboard.site.branch}
        supplyId={dashboard.site.supply_id}
        planAssetUrl={dashboard.plan_asset_url}
        areas={dashboard.business_areas}
        circuits={dashboard.site_id === "salaverry" ? dashboard.pareto_circuits : []}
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
