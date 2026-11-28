import type {
  ChatResponse,
  DashboardPayload,
  SimulationResult,
  UploadInvoiceResponse,
  VoiceBriefingResponse,
  WorkOrderResponse,
} from "./types";

const API_URL =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/$/, "") || "http://localhost:8000";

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

export function fetchDashboard(tc: number, month?: string): Promise<DashboardPayload> {
  const params = new URLSearchParams({ tc: String(tc) });
  if (month) params.set("month", month);
  return request<DashboardPayload>(`/api/dashboard?${params.toString()}`);
}

export function postSimulate(body: {
  tc: number;
  month: string;
  peak_shaving_kw: number;
  night_reduction_pct: number;
  reactive_fix_pct: number;
  num_sites: number;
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
}): Promise<ChatResponse> {
  return request<ChatResponse>("/api/agent/chat", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export function postWorkOrder(body: {
  target_id: string;
  tc: number;
  month: string;
}): Promise<WorkOrderResponse> {
  return request<WorkOrderResponse>("/api/agent/work-order", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export function postVoiceBriefing(body: {
  tc: number;
  month: string;
}): Promise<VoiceBriefingResponse> {
  return request<VoiceBriefingResponse>("/api/voice/briefing", {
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
