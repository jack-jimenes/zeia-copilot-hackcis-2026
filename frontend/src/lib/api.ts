import type {
  ActionToggleResponse,
  ChatResponse,
  DashboardPayload,
  OnboardSiteResponse,
  PeakGuardReplay,
  PortfolioPayload,
  SimulationResult,
  ToolTraceStep,
  UploadInvoiceResponse,
  VoiceBriefingResponse,
} from "./types";

const API_URL =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/$/, "") || "";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_URL}${path}`, {
    ...init,
    cache: "no-store",
  });
  if (!res.ok) {
    const msg = await res.text();
    throw new Error(msg || `HTTP ${res.status}`);
  }
  return res.json() as Promise<T>;
}

export function fetchDashboard(
  tc: number,
  month?: string,
  siteId: string = "salaverry"
): Promise<DashboardPayload> {
  const params = new URLSearchParams({ tc: String(tc), site_id: siteId });
  if (month) params.set("month", month);
  return request<DashboardPayload>(`/api/dashboard?${params.toString()}`);
}

export function fetchPortfolio(tc: number, month?: string): Promise<PortfolioPayload> {
  const params = new URLSearchParams({ tc: String(tc) });
  if (month) params.set("month", month);
  return request<PortfolioPayload>(`/api/portfolio?${params.toString()}`);
}

export function fetchPeakGuardReplay(
  episode: string,
  tc: number,
  siteId: string = "salaverry"
): Promise<PeakGuardReplay> {
  const params = new URLSearchParams({ episode, tc: String(tc), site_id: siteId });
  return request<PeakGuardReplay>(`/api/peak-guard/replay?${params.toString()}`);
}

export function postSimulate(body: {
  tc: number;
  month: string;
  peak_shaving_kw: number;
  night_reduction_pct: number;
  reactive_fix_pct: number;
  num_sites: number;
  site_id?: string;
}): Promise<SimulationResult> {
  return request<SimulationResult>("/api/simulate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export function postAgentChat(body: {
  question: string;
  tc: number;
  month: string;
  site_id?: string;
}): Promise<ChatResponse> {
  return request<ChatResponse>("/api/agent/chat", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export async function streamAgentChat(
  body: { question: string; tc: number; month: string; site_id?: string },
  handlers: {
    onTrace: (step: ToolTraceStep) => void;
    onDelta: (text: string) => void;
    onDone: (meta: {
      mode: string;
      model: string;
      tool_trace: ToolTraceStep[];
      latency_ms: number;
    }) => void;
  }
): Promise<void> {
  const res = await fetch(`${API_URL}/api/agent/chat/stream`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    cache: "no-store",
  });
  if (!res.ok || !res.body) {
    const fallback = await postAgentChat(body);
    fallback.tool_trace.forEach(handlers.onTrace);
    handlers.onDelta(fallback.answer);
    handlers.onDone({
      mode: fallback.mode,
      model: fallback.model,
      tool_trace: fallback.tool_trace,
      latency_ms: fallback.latency_ms ?? 0,
    });
    return;
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const parts = buffer.split("\n\n");
    buffer = parts.pop() ?? "";
    for (const part of parts) {
      const line = part.trim();
      if (!line.startsWith("data:")) continue;
      const jsonStr = line.slice(5).trim();
      if (!jsonStr) continue;
      const ev = JSON.parse(jsonStr);
      if (ev.type === "trace") handlers.onTrace(ev.step);
      else if (ev.type === "delta") handlers.onDelta(ev.text);
      else if (ev.type === "done") handlers.onDone(ev);
    }
  }
}

export function postVoiceBriefing(body: {
  tc: number;
  month: string;
  site_id?: string;
}): Promise<VoiceBriefingResponse> {
  return request<VoiceBriefingResponse>("/api/voice/briefing", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export async function postOnboardSite(formData: FormData): Promise<OnboardSiteResponse> {
  const res = await fetch(`${API_URL}/api/sites/onboard`, {
    method: "POST",
    body: formData,
  });
  if (!res.ok) {
    const msg = await res.text();
    try {
      const parsed = JSON.parse(msg);
      throw new Error(parsed.detail || msg);
    } catch {
      throw new Error(msg || `Error HTTP ${res.status}`);
    }
  }
  return res.json() as Promise<OnboardSiteResponse>;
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

export async function uploadInvoicePdf(
  file: File,
  tc: number
): Promise<UploadInvoiceResponse> {
  const form = new FormData();
  form.append("file", file);
  form.append("tc", String(tc));
  const res = await fetch(`${API_URL}/api/invoices/upload`, {
    method: "POST",
    body: form,
  });
  if (!res.ok) {
    const msg = await res.text();
    throw new Error(msg || `Error HTTP ${res.status}`);
  }
  return res.json() as Promise<UploadInvoiceResponse>;
}

export function loadSeptemberDemo(tc: number): Promise<UploadInvoiceResponse> {
  return request<UploadInvoiceResponse>(
    `/api/invoices/load-september?tc=${encodeURIComponent(tc)}`,
    { method: "POST" }
  );
}

export function resetDemoSeed(tc: number): Promise<DashboardPayload> {
  return request<DashboardPayload>(
    `/api/invoices/reset-demo?tc=${encodeURIComponent(tc)}`,
    { method: "POST" }
  );
}

export function formatPEN(value: number): string {
  return `S/ ${Math.round(value).toLocaleString("es-PE")}`;
}
