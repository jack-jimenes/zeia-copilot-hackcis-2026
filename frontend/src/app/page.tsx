"use client";

import { useEffect, useRef, useState, useSyncExternalStore, type ReactNode } from "react";
import { AlertCircle, AudioLines, Building2, CalendarDays, ChevronDown, Square, Volume2 } from "lucide-react";
import {
  fetchDashboard,
  fetchIotStatus,
  fetchMe,
  fetchPortfolio,
  fetchProtectedAsset,
  formatPEN,
  formatReportMonth,
  getAuthSnapshot,
  parseAuthSession,
  postSimulate,
  postVoiceBriefing,
  saveAuthSession,
  subscribeToAuth,
} from "@/lib/api";
import type {
  AgentGuide,
  DashboardPayload,
  IotStatus,
  ManagerUser,
  PortfolioPayload,
  SimulationResult,
} from "@/lib/types";
import { AnnualEnergyReport, EnergyReport } from "@/components/EnergyReport";
import { BuildingExplorer } from "@/components/BuildingExplorer";
import { PortfolioView } from "@/components/PortfolioView";
import { PeakShavingSim } from "@/components/PeakShavingSim";
import { LinearAgentDrawer } from "@/components/LinearAgentDrawer";
import { PdfUploadModal, type UploadTab } from "@/components/PdfUploadModal";
import { UnifilarModal } from "@/components/UnifilarModal";
import { BusinessCaseModal } from "@/components/BusinessCaseModal";
import { DEMO_TOUR_PENDING_KEY, startAgentTour, startZeiaTour } from "@/components/GuidedTour";
import { ADMINISTRATION_URL, ManagerAuthGate } from "@/components/ManagerAuthGate";
import { ZeiaAvatar, ZeiaLoading } from "@/components/ZeiaLoading";
import type { InfrastructureTarget } from "@/lib/infrastructure";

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
    const source = status.source === "base_gateway" ? "Telemetría estimada del flujo base"
      : status.source === "historical_gateway" ? "Telemetría de fuente histórica"
      : status.source === "simulated_gateway" ? "Gateway simulado" : "Monitoreo en vivo";
    return `${source} · Corte ${corteTime.format(new Date(status.last_virtual_ts))}`;
  }
  return status?.last_virtual_ts ? "Gateway sin señal reciente" : "Esperando conexión de medidores";
}

export default function HomePage() {
  const snapshot = useSyncExternalStore(subscribeToAuth, getAuthSnapshot, () => undefined);
  const session = parseAuthSession(snapshot ?? null);
  const token = session?.token;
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
  return <ManagerConsole key={token} user={verification.user} />;
}

function ProfileMenu({ label, children }: { label: ReactNode; children: ReactNode }) {
  const trigger = useRef<HTMLElement>(null);
  return <details
    className="header-menu profile-menu"
    onBlur={event => {
      if (!event.currentTarget.contains(event.relatedTarget)) event.currentTarget.open = false;
    }}
    onKeyDown={event => {
      if (event.key !== "Escape" || !event.currentTarget.open) return;
      event.preventDefault();
      event.currentTarget.open = false;
      trigger.current?.focus();
    }}
  >
    <summary ref={trigger}>{label}<ChevronDown size={15} aria-hidden="true"/></summary>
    <div className="header-menu-options" onClickCapture={event => {
      if (!(event.target instanceof Element) || !event.target.closest("button, a[href]")) return;
      const menu = event.currentTarget.parentElement;
      if (menu instanceof HTMLDetailsElement) menu.open = false;
      trigger.current?.focus();
    }}>
      {children}
    </div>
  </details>;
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

function ManagerConsole({ user }: { user: ManagerUser }) {
  const [selectedMonth, setSelectedMonth] = useState<string | undefined>(undefined);
  const [annualYear, setAnnualYear] = useState<string>();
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
  const [inspection, setInspection] = useState<InfrastructureTarget>();
  const [extra, setExtra] = useState<"portfolio" | "simulator" | null>(null);

  // Simulador multi-sede
  const [peakShavingKw, setPeakShavingKw] = useState<number>(45);
  const [nightReductionPct, setNightReductionPct] = useState<number>(80);
  const [reactiveFixPct, setReactiveFixPct] = useState<number>(100);
  const [numSites, setNumSites] = useState<number>(10);

  // Copiloto Linear Drawer
  const [agentDrawerOpen, setAgentDrawerOpen] = useState(false);
  const [agentGuide, setAgentGuide] = useState<AgentGuide | null>(null);
  const [focusedEquipment, setFocusedEquipment] = useState<string>();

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
  const dashboardRequest = JSON.stringify([siteId, selectedMonth, retry, contextRevision]);
  const currentDashboard = dashboardResult?.request === dashboardRequest ? dashboardResult : undefined;
  const pending = !currentDashboard;
  const activeReportSite = dashboard?.site_id;
  const activeReportMonth = dashboard?.selected_month;
  const years = [...new Set(dashboard?.active_months.map(period => period.ym.slice(0, 4)))].sort().reverse();
  const annualReport = activeView === "overview" && !extra && annualYear && years.includes(annualYear) ? annualYear : undefined;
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
    if (!agentGuide || !dashboardReady || (agentGuide.change_period !== false && activeReportMonth !== agentGuide.month)) return;
    const [next, ...following] = agentGuide.targets ?? [];
    return startAgentTour(agentGuide, () => setAgentGuide(current => current === agentGuide ? null : current), next ? () => {
      setAgentGuide({ ...agentGuide, kind: next, targets: following });
      setActiveView(next === "equipment" || next === "infrastructure" ? "infrastructure" : "overview");
      setFocusedEquipment(next === "equipment" ? agentGuide.circuit : undefined);
    } : undefined);
  }, [agentGuide, dashboardReady, activeReportMonth]);

  useEffect(() => {
    if (!dashboardReady || window.sessionStorage.getItem(DEMO_TOUR_PENDING_KEY) !== user.id) return;
    const timer = window.setTimeout(() => {
      if (window.sessionStorage.getItem(DEMO_TOUR_PENDING_KEY) !== user.id) return;
      window.sessionStorage.removeItem(DEMO_TOUR_PENDING_KEY);
      startZeiaTour();
    }, 450);
    return () => window.clearTimeout(timer);
  }, [dashboardReady, user.id]);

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
    // Sin mes elegido, el servidor abre el período más reciente: el mes en curso.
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

  function inspect(areaId: string, location?: Omit<InfrastructureTarget, "areaId">) {
    setInspection({ areaId, ...location });
    setFocusedEquipment(undefined);
    setAgentGuide(null);
    setExtra(null);
    setActiveView("infrastructure");
    window.scrollTo({ top: 0 });
  }

  function showAgentGuide(guide: AgentGuide) {
    setAnnualYear(undefined);
    setExtra(null);
    setInspection(undefined);
    const destinations = [...new Set(guide.targets?.length ? guide.targets : [guide.kind])];
    if (guide.change_period !== false && guide.month !== dashboard?.selected_month) {
      setSelectedMonth(guide.month);
      if (destinations[0] !== "period") destinations.unshift("period");
    }
    const [kind, ...targets] = destinations;
    if (kind !== "period") setActiveView(kind === "equipment" || kind === "infrastructure" ? "infrastructure" : "overview");
    setFocusedEquipment(kind === "equipment" ? guide.circuit : undefined);
    setAgentGuide({ ...guide, kind, targets });
  }
  function changeContext(nextSite: string, month: string | undefined) {
    setAnnualYear(undefined);
    if (nextSite === dashboard?.site_id && (month === undefined || month === dashboard.selected_month)) return;
    setSiteId(nextSite);
    setSelectedMonth(month);
    setContextRevision(value => value + 1);
    setAgentGuide(null);
    setFocusedEquipment(undefined);
    setInspection(undefined);
    setAgentDrawerOpen(false);
    setUnifilarOpen(false);
    setBusinessCaseOpen(false);
    stopVoice();
    setBannerInsight(null);
  }

  function updateApproval(site: string, actionId: string, approved: boolean) {
    setDashboard(current => current?.site_id === site ? {
      ...current,
      savings_ledger: current.savings_ledger.map(item => item.action_id === actionId ? { ...item, approved } : item),
      proactive_decision: current.proactive_decision?.action_id === actionId ? { ...current.proactive_decision, approved } : current.proactive_decision,
    } : current);
  }

  function openSimulator() {
    setAnnualYear(undefined);
    setActiveView("overview");
    setExtra("simulator");
  }

  const status = dashboard.iot_status;
  const liveCost = status?.is_live ? status.estimated_hourly_pen : undefined;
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
        <div className="wordmark"><span><AudioLines size={25} aria-hidden="true"/></span>zeia</div>
        {!dashboard.empty_state && <div className="header-navigation">
          <nav aria-label="Navegación principal">
            <button type="button" aria-current={activeView === "overview" ? "page" : undefined} onClick={() => {setActiveView("overview"); setExtra(null)}}>Gasto y oportunidades</button>
            <button type="button" data-tour="nav-infrastructure" aria-current={activeView === "infrastructure" ? "page" : undefined} onClick={() => {
              setInspection(undefined); setFocusedEquipment(undefined); setAgentGuide(null); setActiveView("infrastructure"); setExtra(null);
            }}>Infraestructura</button>
          </nav>
        </div>}
        <div className="manager-actions">
          {dashboardReady && <button type="button" className="quick-guide-button" data-tour="quick-guide"
            onClick={() => startZeiaTour()}>Guía rápida</button>}
          <ProfileMenu label={<span className="manager-identity"><strong>{user.name}</strong><small>{user.company}</small></span>}>
            <a href={ADMINISTRATION_URL} target="_blank" rel="noopener"
              aria-label="Ir a Administración ZEIA (abre en otra pestaña)">Ir a Administración ZEIA</a>
            <button type="button" onClick={() => saveAuthSession(null)}>Cerrar sesión</button>
          </ProfileMenu>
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
        <div className="section-header">
          <div className="section-heading">
            <h1>{activeView === "overview" ? "Gasto y oportunidades" : "Infraestructura"}</h1>
            <span className="connection-badge" data-live={Boolean(status?.is_live)} role="status" title={monitorLabel(status)}>
              <span aria-hidden="true"/>{status?.source === "historical_replay" ? "Reproducción histórica" : status?.is_live ? "En vivo" : "Esperando medidores"}
            </span>
          </div>
          <div className="context-actions" role="group" aria-label="Filtros y simulación">
            <label className="context-control">
              <Building2 size={16} aria-hidden="true"/><span className="sr-only">Sede</span>
              <select value={extra === "portfolio" ? "portfolio" : activeSiteId} onChange={event => {
                const next = event.target.value;
                if (next === "portfolio") {setActiveView("overview"); setExtra("portfolio");}
                else {setExtra(null); changeContext(next, selectedMonth);}
              }}>
                <option value="portfolio">Comparar sedes</option>
                {dashboard.available_sites.map(site => <option key={site.site_id} value={site.site_id}>{site.name}{site.is_simulated ? " · Proyección" : ""}</option>)}
              </select>
              <ChevronDown className="context-chevron" size={14} aria-hidden="true"/>
            </label>
            <label className="context-control" data-tour="report-period">
              <CalendarDays size={16} aria-hidden="true"/><span className="sr-only">Mes</span>
              <select aria-label="Período" value={annualReport ? `year-${annualReport}` : dashboard.selected_month} onChange={event => {
                const period = event.target.value;
                if (period.startsWith("year-")) {
                  setAnnualYear(period.slice(5));
                  setAgentGuide(null);
                  stopVoice();
                  setBannerInsight(null);
                } else changeContext(dashboard.site_id, period);
              }}>
                {activeView === "overview" && !extra && years.map(year => <option key={year} value={`year-${year}`}>Consolidado {year}</option>)}
                {dashboard.active_months.map(month => <option key={month.ym} value={month.ym}>{formatReportMonth(month.ym, month.label)}</option>)}
              </select>
              <ChevronDown className="context-chevron" size={14} aria-hidden="true"/>
            </label>
            <button type="button" className="simulate-button" data-tour="simulate-savings" onClick={openSimulator}>Simular ahorro</button>
          </div>
        </div>
        {bannerInsight && <p role="status" className="status-note">{bannerInsight}</p>}
        {!annualReport && <div className="section-support">
          {liveCost != null
            ? <p><strong>{formatPEN(liveCost)}/h estimados</strong> · {status?.source === "base_gateway" ? "Flujo base" : "Último corte"}</p>
            : !status?.is_live && <p>{dashboard.data_status}</p>}
          <button type="button" className="listen-button" disabled={voiceLoading || tc !== dashboard.exchange_rate} onClick={handleToggleVoice}>
            {isSpeaking ? <Square size={14} aria-hidden="true"/> : <Volume2 size={17} aria-hidden="true"/>}
            {voiceLabel}
          </button>
        </div>}
        {Boolean(status?.active_alerts.length) && (activeView !== "overview" || !dashboard.anomaly_report) && <ul className="mb-4 space-y-2" aria-label="Alertas de consumo">
          {status?.active_alerts.map(alert => <li key={alert.event_id ?? alert.kind} className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm">
            <strong>{alert.title}</strong>
            <p className="mt-1">{alert.message}</p>
          </li>)}
        </ul>}
        {voiceLoading ? <ZeiaLoading layout="inline" title="Preparando el resumen de voz…"/> :
          (voiceScript || voiceBadge) && <p role="status" className="status-note">{voiceScript} {voiceBadge && <small>{voiceScript && " · "}{voiceBadge}</small>}</p>}
          {activeView === "overview" && !extra && (annualReport
            ? <AnnualEnergyReport year={annualReport} data={dashboard} onMonth={m => changeContext(dashboard.site_id, m)}/>
            : <EnergyReport key={dashboard.site_id + dashboard.selected_month} data={dashboard} onInspect={inspect} onMonth={m => changeContext(dashboard.site_id,m)} onApproval={updateApproval}/>)}
          {activeView === "infrastructure" && <BuildingExplorer data={dashboard} areaId={inspection?.areaId}
            onArea={areaId => setInspection(areaId ? { areaId } : undefined)} focusFloorLabel={inspection?.floorLabel}
            onPlan={() => setUnifilarOpen(true)} catalogRevision={retry} focusCircuit={focusedEquipment ?? inspection?.circuitId}/>}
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
      {!dashboard.empty_state && !agentDrawerOpen && <button
        type="button"
        data-tour="ask-agent"
        className="ask-agent fixed z-50"
        aria-haspopup="dialog"
        aria-expanded={agentDrawerOpen}
        disabled={pending}
        onClick={() => setAgentDrawerOpen(true)}
      >
        <span className="ask-agent-avatar"><ZeiaAvatar decorative/></span>
        <span className="ask-agent-label">Preguntar a Zeia</span>
      </button>}
      {agentDrawerOpen && <LinearAgentDrawer
        key={dashboard.site_id}
        onClose={() => { setAgentDrawerOpen(false); setAgentGuide(null); }}
        tc={tc}
        siteId={dashboard.site_id}
        siteName={dashboard.site.branch}
        selectedMonth={dashboard.selected_month}
        monthLabel={formatReportMonth(dashboard.selected_month, dashboard.current_kpis.label)}
        onGuide={showAgentGuide}
        guiding={Boolean(agentGuide)}
      />}
      {uploadModal}
    </div>
  );
}
