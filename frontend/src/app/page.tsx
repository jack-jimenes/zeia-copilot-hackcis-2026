"use client";

import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { AlertCircle, AudioLines, Building2, CalendarDays, ChartNoAxesColumnIncreasing, HelpCircle, Layers3, MessageCircle, Square, Volume2 } from "lucide-react";
import {
  deleteSite,
  fetchDashboard,
  fetchIotStatus,
  fetchMe,
  fetchPortfolio,
  fetchProtectedAsset,
  getAuthSnapshot,
  parseAuthSession,
  postSimulate,
  postVoiceBriefing,
  saveAuthSession,
  subscribeToAuth,
} from "@/lib/api";
import type {
  DashboardPayload,
  IotStatus,
  ManagerUser,
  PortfolioPayload,
  SimulationResult,
} from "@/lib/types";
import { EnergyReport } from "@/components/EnergyReport";
import { BuildingExplorer } from "@/components/BuildingExplorer";
import { PortfolioView } from "@/components/PortfolioView";
import { PeakShavingSim } from "@/components/PeakShavingSim";
import { LinearAgentDrawer } from "@/components/LinearAgentDrawer";
import { PdfUploadModal, type UploadTab } from "@/components/PdfUploadModal";
import { UnifilarModal } from "@/components/UnifilarModal";
import { BusinessCaseModal } from "@/components/BusinessCaseModal";
import { startZeiaTour } from "@/components/GuidedTour";
import { ManagerAuthGate } from "@/components/ManagerAuthGate";
import { ZeiaLoading } from "@/components/ZeiaLoading";

const tc = 3.75;
const corteTime = new Intl.DateTimeFormat("es-PE", { timeZone: "America/Lima", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
const replayTime = new Intl.DateTimeFormat("es-PE", { timeZone: "America/Lima", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });

function liveVersion(status?: IotStatus): string {
  return status ? [status.last_virtual_ts, status.received_at, status.blocks_received, status.is_live, status.source, status.replay_finished, status.replay_paused].join("|") : "";
}

function monitorLabel(status?: IotStatus) {
  if (status?.replay_finished) {
    return status.last_virtual_ts
      ? `Reproducción finalizada · Último corte ${replayTime.format(new Date(status.last_virtual_ts))}`
      : "Reproducción finalizada · Septiembre cerrado";
  }
  if (status?.source === "historical_replay" && status.replay_as_of) {
    return `${status.replay_paused ? "Reproducción en pausa" : "Reproducción histórica"} · Datos hasta ${replayTime.format(new Date(status.replay_as_of))}`;
  }
  if (status?.is_live && status.last_virtual_ts) {
    const source = status.source === "historical_gateway" ? "Telemetría de fuente histórica"
      : status.source === "simulated_gateway" ? "Gateway simulado" : "Monitoreo en vivo";
    return `${source} · Corte ${corteTime.format(new Date(status.last_virtual_ts))}`;
  }
  return status?.last_virtual_ts ? "Gateway sin señal reciente" : "Esperando conexión de medidores";
}

export default function HomePage() {
  const snapshot = useSyncExternalStore(subscribeToAuth, getAuthSnapshot, () => undefined);
  const session = parseAuthSession(snapshot ?? null);
  const token = session?.token;
  const isDemo = Boolean(session?.is_demo);
  const [verification, setVerification] = useState<{ token: string; attempt: number; user?: ManagerUser; error?: string }>();
  const [authRetry, setAuthRetry] = useState(0);
  useEffect(() => {
    if (!token) return;
    const controller = new AbortController();
    fetchMe(controller.signal).then(({ user }) => {
      if (!controller.signal.aborted) setVerification({ token, attempt: authRetry, user });
    }).catch(() => {
      if (!controller.signal.aborted) setVerification({ token, attempt: authRetry, error: "No pudimos verificar la sesión." });
    });
    return () => controller.abort();
  }, [token, authRetry]);

  if (snapshot === undefined) return <main><ZeiaLoading title="Abriendo Zeia…" layout="screen"/></main>;
  if (!token) return <ManagerAuthGate/>;
  if (verification?.token !== token || verification.attempt !== authRetry) {
    return <main><ZeiaLoading title="Verificando tu sesión…" layout="screen"/></main>;
  }
  if (!verification.user) {
    return <main className="grid min-h-screen place-content-center gap-4 px-5 text-center">
      <p role="alert">{verification.error}</p>
      <button className="primary-action justify-center" onClick={() => setAuthRetry(value => value + 1)}>Volver a intentar</button>
      <button onClick={() => saveAuthSession(null)}>Cerrar sesión</button>
    </main>;
  }
  return <ManagerConsole key={token} user={verification.user} isDemo={isDemo} />;
}

function releaseAudio(audio: HTMLAudioElement | null, objectUrl: string | null) {
  if (audio) {
    audio.onended = null;
    audio.onerror = null;
    audio.pause();
    audio.removeAttribute("src");
  }
  if (objectUrl) URL.revokeObjectURL(objectUrl);
}

function ManagerConsole({ user, isDemo = false }: { user: ManagerUser; isDemo?: boolean }) {
  const [selectedMonth, setSelectedMonth] = useState<string | undefined>(undefined);
  const [siteId, setSiteId] = useState<string>();
  const [dashboard, setDashboard] = useState<DashboardPayload | null>(null);
  const [portfolioState, setPortfolioState] = useState<{ request: string; data?: PortfolioPayload; error?: string }>();
  const [simulationState, setSimulationState] = useState<{ request: string; data?: SimulationResult; error?: string }>();
  const [portfolioAttempt, setPortfolioAttempt] = useState(0);
  const [simulationAttempt, setSimulationAttempt] = useState(0);
  const [dashboardResult, setDashboardResult] = useState<{ request: string; error?: string }>();
  const [retry, setRetry] = useState(0);
  const [contextRevision, setContextRevision] = useState(0);

  // Navegación ejecutiva
  const [activeView, setActiveView] = useState<"overview" | "infrastructure">("overview");
  const [selectedAreaId, setSelectedAreaId] = useState("iluminacion");
  const [extra, setExtra] = useState<"portfolio" | "simulator" | null>(null);

  // Simulador multi-sede
  const [peakShavingKw, setPeakShavingKw] = useState<number>(45);
  const [nightReductionPct, setNightReductionPct] = useState<number>(80);
  const [reactiveFixPct, setReactiveFixPct] = useState<number>(100);
  const [numSites, setNumSites] = useState<number>(10);

  // Copiloto Linear Drawer
  const [agentDrawerOpen, setAgentDrawerOpen] = useState(false);

  // Voz & Modales
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const audioUrlRef = useRef<string | null>(null);
  const audioDownload = useRef<AbortController | null>(null);
  const voiceRequest = useRef(0);
  const [isSpeaking, setIsSpeaking] = useState(false);
  const [voiceLoading, setVoiceLoading] = useState(false);
  const [voiceScript, setVoiceScript] = useState<string | null>(null);
  const [voiceBadge, setVoiceBadge] = useState<string | null>(null);
  const [uploadOpen, setUploadOpen] = useState(false);
  const [uploadTab, setUploadTab] = useState<UploadTab>("monthly");
  const [unifilarOpen, setUnifilarOpen] = useState(false);
  const [businessCaseOpen, setBusinessCaseOpen] = useState(false);
  const [bannerInsight, setBannerInsight] = useState<string | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [operationError, setOperationError] = useState<string | null>(null);
  const dashboardRequest = JSON.stringify([siteId, selectedMonth, retry, contextRevision]);
  const currentDashboard = dashboardResult?.request === dashboardRequest ? dashboardResult : undefined;
  const pending = !currentDashboard;
  const activeReportSite = dashboard?.site_id;
  const activeReportMonth = dashboard?.selected_month;
  const activeSiteId = activeReportSite;
  const dashboardReady = Boolean(currentDashboard && !currentDashboard.error && dashboard && !dashboard.empty_state);
  const portfolioRequest = JSON.stringify([activeReportMonth, retry, portfolioAttempt]);
  const simulationRequest = JSON.stringify([activeReportSite, activeReportMonth, retry, peakShavingKw, nightReductionPct, reactiveFixPct, numSites, simulationAttempt]);
  const portfolio = portfolioState?.request === portfolioRequest ? portfolioState : undefined;
  const currentSimulation = simulationState?.request === simulationRequest ? simulationState : undefined;
  const simulation = currentSimulation?.data ?? null;
  const version = useRef("");

  useEffect(() => { version.current = liveVersion(dashboard?.iot_status); }, [dashboard?.iot_status]);

  useEffect(() => {
    if (!dashboardReady) return;
    if (window.sessionStorage.getItem("zeia_demo_tour_pending") !== "1") return;
    window.sessionStorage.removeItem("zeia_demo_tour_pending");
    const timer = window.setTimeout(() => startZeiaTour(), 450);
    return () => window.clearTimeout(timer);
  }, [dashboardReady]);

  useEffect(() => {
    if (!activeSiteId || !dashboardReady) return;
    let request: AbortController | undefined;

    async function poll() {
      if (!activeSiteId || request || document.visibilityState !== "visible") return;
      const controller = new AbortController();
      request = controller;
      try {
        const status = await fetchIotStatus(activeSiteId, controller.signal);
        if (controller.signal.aborted || liveVersion(status) === version.current) return;
        const updated = await fetchDashboard(tc, activeReportMonth, activeSiteId, controller.signal);
        if (controller.signal.aborted) return;
        version.current = liveVersion(updated.iot_status);
        setDashboard(current => current?.site_id === updated.site_id && current.selected_month === updated.selected_month
          ? updated : current);
      } catch {
        // Una caída transitoria se recupera en la siguiente consulta.
      } finally {
        request = undefined;
      }
    }

    function visibilityChanged() {
      if (document.visibilityState === "visible") void poll();
      else request?.abort();
    }

    void poll();
    const timer = window.setInterval(() => void poll(), 3000);
    document.addEventListener("visibilitychange", visibilityChanged);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", visibilityChanged);
      request?.abort();
    };
  }, [activeSiteId, activeReportMonth, dashboardReady]);

  useEffect(() => () => {
    voiceRequest.current++;
    audioDownload.current?.abort();
    releaseAudio(audioRef.current, audioUrlRef.current);
    window.speechSynthesis?.cancel();
  }, []);

  useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      if (activeSiteId && dashboardReady && (e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setAgentDrawerOpen((v) => !v);
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [activeSiteId, dashboardReady]);

  useEffect(() => {
    const controller = new AbortController();
    fetchDashboard(tc, selectedMonth, siteId, controller.signal).then(data => {
        if (controller.signal.aborted) return;
        setDashboard(data);
        setDashboardResult({ request: dashboardRequest });
      }).catch((err: unknown) => {
        if (controller.signal.aborted) return;
        setDashboardResult({ request: dashboardRequest, error: err instanceof Error
            ? err.message
            : "No se pudo conectar con el servicio de análisis." });
      });
    return () => controller.abort();
  }, [dashboardRequest, selectedMonth, siteId]);

  useEffect(() => {
    if (extra !== "portfolio" || !dashboardReady || portfolio) return;
    const controller = new AbortController();
    fetchPortfolio(tc, activeReportMonth, controller.signal).then(data => {
      if (!controller.signal.aborted) setPortfolioState({ request: portfolioRequest, data });
    }).catch(() => {
      if (!controller.signal.aborted) setPortfolioState({ request: portfolioRequest, error: "No pudimos cargar la comparación de sedes." });
    });
    return () => controller.abort();
  }, [extra, portfolio, portfolioRequest, activeReportMonth, dashboardReady]);

  useEffect(() => {
    if (!dashboardReady || !activeReportMonth || extra !== "simulator" || currentSimulation) return;
    const controller = new AbortController();
    postSimulate({
      tc,
      month: activeReportMonth,
      peak_shaving_kw: peakShavingKw,
      night_reduction_pct: nightReductionPct,
      reactive_fix_pct: reactiveFixPct,
      num_sites: numSites,
      site_id: activeSiteId,
    }, controller.signal)
      .then((res) => {
        if (!controller.signal.aborted) setSimulationState({ request: simulationRequest, data: res });
      })
      .catch(() => {
        if (!controller.signal.aborted) setSimulationState({ request: simulationRequest, error: "No pudimos calcular esta simulación." });
      });
    return () => controller.abort();
  }, [currentSimulation, dashboardReady, simulationRequest, activeReportMonth, extra, activeSiteId, peakShavingKw, nightReductionPct, reactiveFixPct, numSites]);

  function stopVoice() {
    voiceRequest.current++;
    audioDownload.current?.abort();
    audioDownload.current = null;
    releaseAudio(audioRef.current, audioUrlRef.current);
    audioRef.current = null;
    audioUrlRef.current = null;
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
    if (!dashboard || !activeSiteId) return;
    const request = ++voiceRequest.current;
    setVoiceLoading(true);
    setVoiceBadge(null);
    try {
      const res = await postVoiceBriefing({
        tc,
        month: dashboard.selected_month,
        site_id: activeSiteId,
      });
      if (request !== voiceRequest.current) return;
      setVoiceScript(res.script);
      let src = res.audio_base64
        ? `data:${res.mime_type || "audio/mpeg"};base64,${res.audio_base64}`
        : null;
      if (!src && res.audio_url) {
        const controller = new AbortController();
        audioDownload.current = controller;
        const blob = await fetchProtectedAsset(res.audio_url, controller.signal);
        if (controller.signal.aborted || request !== voiceRequest.current) return;
        audioUrlRef.current = URL.createObjectURL(blob);
        src = audioUrlRef.current;
      }
      if (src) {
        const audio = new Audio(src);
        audioRef.current = audio;
        audio.onended = () => {
          if (request !== voiceRequest.current) return;
          releaseAudio(audio, audioUrlRef.current);
          audioRef.current = null;
          audioUrlRef.current = null;
          setIsSpeaking(false);
        };
        audio.onerror = () => {
          if (request !== voiceRequest.current) return;
          releaseAudio(audio, audioUrlRef.current);
          audioRef.current = null;
          audioUrlRef.current = null;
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
        releaseAudio(audioRef.current, audioUrlRef.current);
        audioRef.current = null;
        audioUrlRef.current = null;
        setIsSpeaking(false);
        setVoiceBadge("No se pudo reproducir el resumen. Vuelve a intentarlo.");
      }
    } finally {
      if (request === voiceRequest.current) {
        audioDownload.current = null;
        setVoiceLoading(false);
      }
    }
  }

  if (currentDashboard?.error) {
    return (
      <main className="mx-auto flex min-h-screen max-w-2xl flex-col items-center justify-center p-6 text-center">
        <AlertCircle className="h-10 w-10 text-rose-600" />
        <h1 className="mt-3 text-lg font-semibold text-zinc-950">
          No pudimos cargar la consola
        </h1>
        <p role="alert" className="mt-1 text-xs text-zinc-500">{currentDashboard.error}</p>
        <button
          type="button"
          onClick={() => setRetry(value => value + 1)}
          className="mt-4 rounded-md bg-zinc-950 px-4 py-2 text-xs font-medium text-white hover:bg-zinc-800"
        >
          Reintentar conexión
        </button>
        <button className="mt-3 text-sm" onClick={() => saveAuthSession(null)}>Cerrar sesión</button>
      </main>
    );
  }

  if (!dashboard) {
    return <main><ZeiaLoading title="Cargando la consola ejecutiva…" layout="screen"/></main>;
  }

  function inspect(area: string) {
    setSelectedAreaId(area);
    setExtra(null);
    setActiveView("infrastructure");
    window.scrollTo({ top: 0 });
  }
  function changeContext(nextSite: string, month: string | undefined) {
    if (nextSite === dashboard?.site_id && (month === undefined || month === dashboard.selected_month)) return;
    setSiteId(nextSite);
    setSelectedMonth(month);
    setContextRevision(value => value + 1);
    setAgentDrawerOpen(false);
    setUnifilarOpen(false);
    setBusinessCaseOpen(false);
    stopVoice();
    setBannerInsight(null);
    setOperationError(null);
  }

  function updateApproval(site: string, actionId: string, approved: boolean) {
    setDashboard(current => current?.site_id === site ? {
      ...current,
      savings_ledger: current.savings_ledger.map(item => item.action_id === actionId ? { ...item, approved } : item),
      proactive_decision: current.proactive_decision?.action_id === actionId ? { ...current.proactive_decision, approved } : current.proactive_decision,
    } : current);
  }

  async function removeSite() {
    if (!activeSiteId || deleting || !window.confirm("¿Eliminar esta sede, sus recibos, el plano y sus aprobaciones?")) return;
    setDeleting(true);
    setOperationError(null);
    try {
      await deleteSite(activeSiteId);
      stopVoice();
      setUnifilarOpen(false);
      setAgentDrawerOpen(false);
      setDashboard(null);
      setSiteId(undefined);
      setSelectedMonth(undefined);
      setActiveView("overview");
      setExtra(null);
      setBannerInsight(null);
      setRetry(value => value + 1);
    } catch (cause) {
      setOperationError(cause instanceof Error ? cause.message : "No se pudo eliminar la sede.");
    } finally {
      setDeleting(false);
    }
  }

  const voiceLabel = voiceLoading ? "Preparando resumen" : isSpeaking ? "Detener lectura" : "Escuchar resumen";
  const uploadModal = <PdfUploadModal
    open={uploadOpen}
    managedOnboarding={dashboard.managed_onboarding}
    defaultTab={uploadTab}
    tc={tc}
    siteId={dashboard.empty_state || pending ? undefined : dashboard.site_id}
    onClose={() => setUploadOpen(false)}
    onSuccess={(nextDash, insight) => {
      setSiteId(nextDash.site_id);
      setDashboard(nextDash);
      setSelectedMonth(nextDash.selected_month);
      setBannerInsight(insight);
      setUploadOpen(false);
      stopVoice();
      setRetry(value => value + 1);
    }}
    onOnboardSuccess={(newSiteId, message, hasUnifilar) => {
      setSiteId(newSiteId);
      setSelectedMonth(undefined);
      setContextRevision(value => value + 1);
      if (hasUnifilar) setUploadOpen(false);
      setActiveView(hasUnifilar ? "infrastructure" : "overview");
      setExtra(null);
      setBannerInsight(message);
      stopVoice();
    }}
  />;
  return (
    <div className="energy-app">
      <header className="report-header"><div className="header-inner">
        <div className="wordmark"><span><AudioLines size={25} /></span>zeia</div>
        {!dashboard.empty_state && <nav aria-label="Navegación principal">
          <button aria-current={activeView === "overview" ? "page" : undefined} onClick={() => {setActiveView("overview"); setExtra(null)}}><ChartNoAxesColumnIncreasing size={17}/>Gasto y oportunidades</button>
          <button data-tour="nav-infrastructure" aria-current={activeView === "infrastructure" ? "page" : undefined} onClick={() => {setActiveView("infrastructure"); setExtra(null)}}><Layers3 size={17}/>Infraestructura</button>
        </nav>}
        {!dashboard.empty_state && <button data-tour="ask-agent" className="ask-agent" onClick={() => setAgentDrawerOpen(true)} disabled={Boolean(pending)}><MessageCircle size={16}/>Preguntar a Zeia</button>}
        <div className="manager-account">
          <div><strong>{user.name}</strong><small>{user.company}</small></div>
          <button type="button" onClick={() => saveAuthSession(null)}>Cerrar sesión</button>
        </div>
      </div></header>
      {pending ? <main className="report-main">
        <ZeiaLoading title="Cargando la sede y el período…"/>
      </main> : dashboard.empty_state ? <main className="report-main">
        <section className="empty-dashboard">
          <span className="area-icon"><Building2 size={22}/></span>
          <h1>Aún no tienes sedes registradas</h1>
          <p>{dashboard.managed_onboarding ? "Acá aparecerán los locales que te asigne el administrador de ZEIA."
            : "Incorpora una sede con su recibo eléctrico para ver cuánto gasta y qué ahorros vale la pena revisar."}</p>
          {!dashboard.managed_onboarding && <button className="primary-action" onClick={() => { setUploadTab("onboard"); setUploadOpen(true); }}>
            + Incorporar mi primera sede
          </button>}
        </section>
      </main> : <>
      <main className="report-main">
        <div className="context-row">
          <label className="context-control"><Building2 size={16}/><span className="sr-only">Sede</span><select aria-label="Sede" value={extra === "portfolio" ? "portfolio" : activeSiteId} onChange={e => {
            if (e.target.value === "portfolio") {setActiveView("overview"); setExtra("portfolio");}
            else {setExtra(null); changeContext(e.target.value, selectedMonth);}
          }}>
            <option value="portfolio">Comparar sedes</option>
            {dashboard.available_sites.map(site => <option key={site.site_id} value={site.site_id}>{site.name}{site.is_simulated ? " · Proyección" : ""}</option>)}
          </select></label>
          <label className="context-control"><CalendarDays size={16}/><span className="sr-only">Período</span><select aria-label="Período" value={dashboard.selected_month} onChange={e => changeContext(dashboard.site_id,e.target.value)}>
            {dashboard.active_months.map(m => <option key={m.ym} value={m.ym}>{m.label}</option>)}
          </select></label>
          <div className="context-actions">
          <button type="button" className="tour-button" onClick={() => startZeiaTour()} title="Ver guía rápida">
            <HelpCircle size={16} aria-hidden="true"/>Guía rápida
          </button>
          <button type="button" className="listen-button" title={voiceLabel} aria-label={voiceLabel}
            disabled={voiceLoading || Boolean(pending) || tc !== dashboard.exchange_rate} onClick={handleToggleVoice}>
            {isSpeaking ? <Square size={16}/> : <Volume2 size={19}/>}
          </button>
          <details className="tools-menu" data-tour="tools-menu"><summary>Herramientas</summary><div onClick={e => {
            if (e.target instanceof HTMLButtonElement) e.currentTarget.closest("details")?.removeAttribute("open");
          }}>
            <button disabled={Boolean(pending)} onClick={() => {setUploadTab("monthly"); setUploadOpen(true)}}>Cargar recibo</button>
            <button disabled={Boolean(pending)} onClick={() => {setUploadTab("history"); setUploadOpen(true)}}>Cargar histórico</button>
            {!dashboard.managed_onboarding && <button onClick={() => {setUploadTab("onboard"); setUploadOpen(true)}}>Incorporar sede</button>}
            <button onClick={() => {setActiveView("overview"); setExtra("simulator")}}>Simular ahorro</button>
            <button
              className={isDemo ? "text-zinc-400 cursor-not-allowed" : "text-rose-700"}
              onClick={removeSite}
              disabled={isDemo || deleting || Boolean(pending)}
            >
              {isDemo ? "Sede demo protegida" : "Eliminar sede actual"}
            </button>
          </div></details>
          </div>
        </div>
        {bannerInsight && <p role="status" className="status-note">{bannerInsight}</p>}
        {operationError && <p role="alert" className="status-note">{operationError}</p>}
        <section className="mt-4" aria-label="Monitoreo de la sede">
          <p className="flex items-center gap-2 text-sm text-[#315846]" aria-live="polite">
            <span aria-hidden="true" className={`size-2 rounded-full ${dashboard.iot_status?.is_live ? "bg-emerald-600" : "bg-zinc-400"}`}/>
            {monitorLabel(dashboard.iot_status)}
            {(dashboard.iot_status?.is_live || dashboard.iot_status?.replay_finished) && dashboard.iot_status.demand_kw != null && <>
              <span aria-hidden="true">·</span>
              <strong>{dashboard.iot_status.demand_kw.toLocaleString("es-PE", { maximumFractionDigits: 1 })} kW</strong>
            </>}
          </p>
          {Boolean(dashboard.iot_status?.active_alerts.length) && <ul className="mt-3 space-y-2">
            {dashboard.iot_status?.active_alerts.map(alert => <li key={alert.kind} className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm">
              <strong>{alert.title}</strong>
              <p className="mt-1">{alert.message}</p>
            </li>)}
          </ul>}
        </section>
        {voiceLoading ? <ZeiaLoading layout="inline" title="Preparando el resumen de voz…"/> :
          (voiceScript || voiceBadge) && <p role="status" className="status-note">{voiceScript} {voiceBadge && <small>{voiceScript && " · "}{voiceBadge}</small>}</p>}
          <div className="report-title"><h1>{activeView === "overview" ? "Gasto y oportunidades" : "Infraestructura"}</h1>
            <p>{extra === "portfolio" ? "Comparación de locales" : dashboard.site.branch} · {dashboard.current_kpis.label}</p>
          </div>
          {!extra && <p className="status-note">{dashboard.data_status} · {dashboard.iot_status?.is_live
            ? "La demanda en vivo corresponde al último corte. Las oportunidades de ahorro son estimaciones."
            : dashboard.historical_metrics
            ? "Las lecturas del período aparecen en Infraestructura. Las oportunidades de ahorro siguen siendo estimaciones."
            : "Las estimaciones por área usan un perfil de referencia."}</p>}
          {activeView === "overview" && !extra && <EnergyReport key={dashboard.site_id} data={dashboard} onInspect={inspect} onMonth={m => changeContext(dashboard.site_id,m)} onApproval={updateApproval}/>}
          {activeView === "infrastructure" && <BuildingExplorer data={dashboard} areaId={selectedAreaId} onArea={setSelectedAreaId}
            onPlan={() => setUnifilarOpen(true)} catalogRevision={retry}
            onUploadHistory={() => { setUploadTab("history"); setUploadOpen(true); }}/>}
          {extra && <button className="simple-link back-link" onClick={() => setExtra(null)}>Volver al resumen</button>}
          {extra === "portfolio" && <PortfolioView portfolio={portfolio?.data ?? null} error={portfolio?.error}
            onRetry={() => setPortfolioAttempt(value => value + 1)}
            onSelectSite={id => {changeContext(id, selectedMonth); setExtra(null)}} onNavigateSimulator={() => setExtra("simulator")}
            onOpenOnboard={dashboard.managed_onboarding ? undefined : () => {setUploadTab("onboard"); setUploadOpen(true)}}/>}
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
              error={currentSimulation?.error}
              onRetry={() => setSimulationAttempt(value => value + 1)}
              onOpenBusinessCase={() => setBusinessCaseOpen(true)}
            />
          )}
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

      <UnifilarModal
        key={dashboard.site_id}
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
      </>}
      {uploadModal}
    </div>
  );
}
