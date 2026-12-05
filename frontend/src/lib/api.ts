import type {
  ActionToggleResponse,
  AuthSession,
  CadAssignment,
  CadExecutive,
  ChatResponse,
  AgentScope,
  AgentTopic,
  AgentTurn,
  DashboardPayload,
  IotStatus,
  ManagerUser,
  OnboardProgress,
  OnboardSiteResponse,
  PortfolioPayload,
  SimulationResult,
  SiteCatalog,
  ToolTraceStep,
  UploadInvoiceResponse,
  VoiceBriefingResponse,
} from "./types";

const API_BASE = (process.env.NEXT_PUBLIC_API_URL || "").replace(/\/$/, "");
const SESSION_KEY = "zeia_auth_session";
const SESSION_EVENT = "zeia-auth-change";
const LEGACY_GEMINI_KEY = "zeia_gemini_api_key";
const GEMINI_REQUEST_PATHS = new Set([
  "/api/agent/suggestions",
  "/api/agent/chat",
  "/api/agent/chat/stream",
]);

let agentGeminiCredential: { token: string; key: string } | null = null;

export interface AgentMemoryContext {
  session_id?: string;
  site_id?: string;
  site_name?: string;
  active_periods?: string[];
  active_month?: string | null;
  active_equipment?: string[];
  active_boards?: string[];
  active_area?: string | null;
  last_topic?: string | null;
  last_domain?: string | null;
  last_metric?: string | null;
  last_targets?: string[];
  pending_clarification?: {
    missing_slot: string;
    intended_topic: string;
    original_question: string;
  } | null;
}

export type AgentRequest = {
  question: string;
  tc: number;
  month: string;
  site_id?: string;
  scope?: AgentScope;
  session_id?: string;
  previous_topic?: AgentTopic | string;
  previous_month?: string;
  previous_targets?: NonNullable<AgentTurn["guide"]>["targets"];
};

export type AgentSuggestionsRequest = Pick<
  AgentRequest,
  "tc" | "month" | "site_id"
>;

export type AgentDoneMeta = AgentTurn & {
  mode: string;
  model: string;
  tool_trace: ToolTraceStep[];
  latency_ms: number;
  session_id?: string;
  memory?: AgentMemoryContext;
};

export function getAuthSnapshot(): string | null {
  return typeof window === "undefined" ? null : window.localStorage.getItem(SESSION_KEY);
}

export function parseAuthSession(snapshot: string | null): AuthSession | null {
  if (!snapshot) return null;
  try {
    const session = JSON.parse(snapshot) as Partial<AuthSession> | null;
    if (typeof session?.token !== "string" || !session.token || typeof session.user?.id !== "string") return null;
    return { token: session.token, user: session.user };
  } catch {
    return null;
  }
}

export function subscribeToAuth(callback: () => void) {
  try {
    window.localStorage.removeItem(LEGACY_GEMINI_KEY);
  } catch {
    // El navegador puede bloquear el almacenamiento.
  }
  function onStorage(event: StorageEvent) {
    if (event.key !== SESSION_KEY && event.key !== null) return;
    if (agentGeminiCredential?.token !== parseAuthSession(getAuthSnapshot())?.token) {
      agentGeminiCredential = null;
    }
    callback();
  }
  window.addEventListener("storage", onStorage);
  window.addEventListener(SESSION_EVENT, callback);
  return () => {
    window.removeEventListener("storage", onStorage);
    window.removeEventListener(SESSION_EVENT, callback);
  };
}

export function saveAuthSession(session: AuthSession | null) {
  if (agentGeminiCredential?.token !== session?.token) agentGeminiCredential = null;
  if (session) window.localStorage.setItem(SESSION_KEY, JSON.stringify(session));
  else window.localStorage.removeItem(SESSION_KEY);
  window.dispatchEvent(new Event(SESSION_EVENT));
}

export function hasAgentGeminiKey(): boolean {
  return agentGeminiCredential !== null && agentGeminiCredential.token === parseAuthSession(getAuthSnapshot())?.token;
}

export function setAgentGeminiKey(value: string): boolean {
  const token = parseAuthSession(getAuthSnapshot())?.token;
  const key = value.trim();
  agentGeminiCredential = token && key ? { token, key } : null;
  return agentGeminiCredential !== null;
}

async function apiFetch(path: string, init?: RequestInit, authenticated = true): Promise<Response> {
  // El JWT solo viaja a rutas relativas de nuestra API.
  if (!path.startsWith("/api/")) throw new Error("Ruta de archivo inválida.");
  const token = authenticated ? parseAuthSession(getAuthSnapshot())?.token : undefined;
  const headers = new Headers(init?.headers);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (agentGeminiCredential && agentGeminiCredential.token === token && GEMINI_REQUEST_PATHS.has(path)) {
    headers.set("X-Gemini-Api-Key", agentGeminiCredential.key);
  }
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers,
    cache: "no-store",
  });
  if (res.status === 401 && token && parseAuthSession(getAuthSnapshot())?.token === token) {
    saveAuthSession(null);
  }
  return res;
}

async function responseError(res: Response): Promise<Error> {
  let message = `Error HTTP ${res.status}`;
  const body: { detail?: string | { msg: string }[] } | null = await res.json().catch(() => null);
  if (typeof body?.detail === "string") message = body.detail;
  if (Array.isArray(body?.detail)) message = body.detail.map(item => item.msg).join(". ");
  return new Error(message);
}

async function request<T>(path: string, init?: RequestInit, authenticated = true): Promise<T> {
  const res = await apiFetch(path, init, authenticated);
  if (!res.ok) {
    throw await responseError(res);
  }
  return res.json() as Promise<T>;
}

function jsonBody(body: object, signal?: AbortSignal): RequestInit {
  return {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    signal,
  };
}

export function postRegister(body: { name: string; company: string; email: string; password: string }) {
  return request<AuthSession>("/api/auth/register", jsonBody(body), false);
}

export function postLogin(body: { email: string; password: string }) {
  return request<AuthSession>("/api/auth/login", jsonBody(body), false);
}

export function fetchDemoStatus(signal?: AbortSignal) {
  return request<{ enabled: boolean; managed_onboarding?: boolean }>("/api/auth/demo-status", { signal }, false);
}

export function postDemoLogin() {
  return request<AuthSession>("/api/auth/demo", { method: "POST" }, false);
}

export function fetchMe(signal?: AbortSignal) {
  return request<{ user: ManagerUser }>("/api/auth/me", { signal });
}

export async function fetchProtectedAsset(path: string, signal?: AbortSignal): Promise<Blob> {
  const res = await apiFetch(path, { signal });
  if (!res.ok) throw await responseError(res);
  return res.blob();
}

export function fetchDashboard(
  tc: number,
  month?: string,
  siteId?: string,
  signal?: AbortSignal,
): Promise<DashboardPayload> {
  const params = new URLSearchParams({ tc: String(tc) });
  if (siteId) params.set("site_id", siteId);
  if (month) params.set("month", month);
  return request<DashboardPayload>(`/api/dashboard?${params.toString()}`, { signal });
}

export function fetchPortfolio(tc: number, month?: string, signal?: AbortSignal): Promise<PortfolioPayload> {
  const params = new URLSearchParams({ tc: String(tc) });
  if (month) params.set("month", month);
  return request<PortfolioPayload>(`/api/portfolio?${params.toString()}`, { signal });
}

export function postSimulate(body: {
  tc: number;
  month: string;
  peak_shaving_kw: number;
  night_reduction_pct: number;
  reactive_fix_pct: number;
  num_sites: number;
  site_id?: string;
}, signal?: AbortSignal): Promise<SimulationResult> {
  return request<SimulationResult>("/api/simulate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    signal,
  });
}

export function fetchAgentSuggestions(body: AgentSuggestionsRequest, signal: AbortSignal) {
  return request<{ questions: string[]; status?: "ready" | "budget" | "unavailable" }>(
    "/api/agent/suggestions",
    jsonBody(body, signal),
  );
}

export function postAgentChat(
  body: AgentRequest,
  signal?: AbortSignal,
): Promise<ChatResponse & { session_id?: string; memory?: AgentMemoryContext }> {
  return request<ChatResponse & { session_id?: string; memory?: AgentMemoryContext }>(
    "/api/agent/chat",
    jsonBody(body, signal),
  );
}

export async function streamAgentChat(
  body: AgentRequest,
  handlers: {
    onTrace: (step: ToolTraceStep) => void;
    onDelta: (text: string) => void;
    onDone: (meta: AgentDoneMeta) => void;
  },
  signal?: AbortSignal,
): Promise<void> {
  const res = await apiFetch("/api/agent/chat/stream", jsonBody(body, signal));
  if (res.status === 401) throw await responseError(res);
  if (!res.ok || !res.body) {
    const fallback = await postAgentChat(body, signal);
    fallback.tool_trace.forEach(handlers.onTrace);
    handlers.onDelta(fallback.answer);
    handlers.onDone({
      ...fallback,
      mode: fallback.mode,
      model: fallback.model,
      tool_trace: fallback.tool_trace,
      latency_ms: fallback.latency_ms ?? 0,
    });
    return;
  }

  for await (const part of eventFrames(res.body)) {
    const ev = JSON.parse(part);
    if (ev.type === "trace") handlers.onTrace(ev.step);
    else if (ev.type === "delta") handlers.onDelta(ev.text);
    else if (ev.type === "done") {
      handlers.onDone(ev as AgentDoneMeta);
      return;
    }
  }
}

async function* eventFrames(body: ReadableStream<Uint8Array>): AsyncGenerator<string> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const parts = buffer.split(/\r?\n\r?\n/);
      buffer = parts.pop() ?? "";
      for (const part of parts) {
        const data = part.split(/\r?\n/).filter(line => line.startsWith("data:")).map(line => line.slice(5).trimStart()).join("\n");
        if (data) yield data;
      }
    }
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}

export function postVoiceBriefing(body: {
  tc: number;
  month: string;
  site_id?: string;
}): Promise<VoiceBriefingResponse> {
  return request<VoiceBriefingResponse>("/api/voice/briefing", jsonBody(body));
}

export function postOnboardSite(formData: FormData): Promise<OnboardSiteResponse> {
  return request<OnboardSiteResponse>("/api/sites/onboard", {
    method: "POST",
    body: formData,
  });
}

export async function onboardSiteStream(formData: FormData, onProgress: (event: OnboardProgress) => void,
                                        signal?: AbortSignal): Promise<OnboardSiteResponse> {
  const res = await apiFetch("/api/sites/onboard/stream", { method: "POST", body: formData, signal });
  if (!res.ok) throw await responseError(res);
  if (!res.body) throw new Error("No se pudo consultar el avance del alta.");
  for await (const part of eventFrames(res.body)) {
    const event = JSON.parse(part) as
      | (OnboardProgress & { type: "progress" })
      | (OnboardProgress & { type: "done"; result: OnboardSiteResponse })
      | { type: "error"; message: string };
    if (event.type === "error") throw new Error(event.message);
    onProgress(event);
    if (event.type === "done") return event.result;
  }
  throw new Error("Se interrumpió la conexión durante el alta. Revisa tus sedes antes de volver a intentarlo.");
}

export function fetchSiteCircuits(siteId: string, signal?: AbortSignal): Promise<SiteCatalog> {
  return request<SiteCatalog>(`/api/sites/${encodeURIComponent(siteId)}/circuits`, { signal });
}

export function assignCadElement(siteId: string, elementId: string, assignment: CadAssignment) {
  return request<CadExecutive>(`/api/sites/${encodeURIComponent(siteId)}/cad/review/${encodeURIComponent(elementId)}`,
    jsonBody(assignment));
}

export function fetchIotStatus(siteId: string, signal?: AbortSignal): Promise<IotStatus> {
  const query = new URLSearchParams({ site_id: siteId });
  return request<IotStatus>(`/api/iot/status?${query}`, { signal });
}

export async function fetchFloorPlanBlobUrl(siteId: string, floorNumber: number, revision: number, signal?: AbortSignal): Promise<string> {
  const blob = await fetchProtectedAsset(`/api/sites/${encodeURIComponent(siteId)}/floors/${floorNumber}/image?rev=${revision}`, signal);
  return previewImageBlobUrl(blob, signal);
}

export async function previewImageBlobUrl(blob: Blob, signal?: AbortSignal): Promise<string> {
  signal?.throwIfAborted();
  const source = URL.createObjectURL(blob);
  try {
    const image = new Image();
    image.src = source;
    await image.decode();
    signal?.throwIfAborted();
    return source;
  } catch (error) {
    URL.revokeObjectURL(source);
    throw error;
  }
}

export function postToggleAction(body: {
  site_id: string;
  action_id: string;
  approved: boolean;
}): Promise<ActionToggleResponse> {
  return request<ActionToggleResponse>("/api/actions/toggle", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export function uploadInvoicePdf(
  file: File,
  tc: number,
  siteId: string,
  signal?: AbortSignal,
): Promise<UploadInvoiceResponse> {
  const form = new FormData();
  form.append("file", file);
  form.append("tc", String(tc));
  form.append("site_id", siteId);
  return request<UploadInvoiceResponse>("/api/invoices/upload", {
    method: "POST",
    body: form,
    signal,
  });
}

export function formatPEN(value: number): string {
  return `S/ ${Math.round(value).toLocaleString("es-PE")}`;
}

const reportMonths = ["Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul", "Ago", "Sep", "Oct", "Nov", "Dic"];

export function formatReportMonth(ym: string, fallback = ym): string {
  const period = /^(\d{4})-(0[1-9]|1[0-2])$/.exec(ym);
  return period ? `${reportMonths[Number(period[2]) - 1]} ${period[1]}` : fallback;
}
