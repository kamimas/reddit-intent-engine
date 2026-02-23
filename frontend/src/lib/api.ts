const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

function getToken(): string | null {
  if (typeof window === "undefined") return null;
  return localStorage.getItem("auth_token");
}

export function setToken(token: string) {
  localStorage.setItem("auth_token", token);
}

export function clearToken() {
  localStorage.removeItem("auth_token");
}

export function isAuthenticated(): boolean {
  return !!getToken();
}

async function fetchAPI<T>(path: string, options?: RequestInit): Promise<T> {
  const token = getToken();
  const res = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...options?.headers,
    },
  });
  if (res.status === 401) {
    clearToken();
    if (typeof window !== "undefined" && !window.location.pathname.startsWith("/login")) {
      window.location.href = "/login";
    }
    throw new Error("Not authenticated");
  }
  if (!res.ok) {
    const body = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(body.detail || `API error: ${res.status}`);
  }
  return res.json();
}

// Auth
export async function login(password: string) {
  const res = await fetch(`${API_BASE}/api/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ password }),
  });
  if (!res.ok) {
    const body = await res.json().catch(() => ({ detail: "Login failed" }));
    throw new Error(body.detail || "Login failed");
  }
  const data: { token: string } = await res.json();
  setToken(data.token);
  return data;
}

// Business
export async function postBusiness(data: {
  name: string;
  description: string;
  problems_solved: string[];
  competitors: string[];
  target_audience: string;
  tone: string;
  additional_context: string;
}) {
  return fetchAPI<{
    context_path: string;
    strategy_path: string;
    queries_count: number;
    subreddits_count: number;
    queries: string[];
    subreddits: string[];
  }>("/api/business", {
    method: "POST",
    body: JSON.stringify(data),
  });
}

export async function scrapeWebsite(url: string) {
  return fetchAPI<{
    name: string;
    description: string;
    problems_solved: string[];
    competitors: string[];
    target_audience: string;
    source_url: string;
  }>("/api/business/scrape", {
    method: "POST",
    body: JSON.stringify({ url }),
  });
}

export async function getBusiness() {
  return fetchAPI<{
    name: string;
    description: string;
    problems_solved: string[];
    competitors: string[];
    target_audience: string;
    tone: string;
  }>("/api/business");
}

// Leads
export async function getLeads(params?: {
  status?: string;
  subreddit?: string;
  min_score?: number;
  limit?: number;
  offset?: number;
}) {
  const query = new URLSearchParams();
  if (params?.status) query.set("status", params.status);
  if (params?.subreddit) query.set("subreddit", params.subreddit);
  if (params?.min_score) query.set("min_score", String(params.min_score));
  if (params?.limit) query.set("limit", String(params.limit));
  if (params?.offset) query.set("offset", String(params.offset));

  const qs = query.toString();
  return fetchAPI<{ leads: any[]; count: number }>(
    `/api/leads${qs ? `?${qs}` : ""}`
  );
}

export async function getLeadStats() {
  return fetchAPI<{
    total: number;
    new: number;
    approved: number;
    dismissed: number;
    avg_intent_score: number;
    top_subreddits: { name: string; count: number }[];
  }>("/api/leads/stats");
}

export async function updateLead(
  leadId: string,
  data: { status?: string; draft_comment?: string; warmup_comment?: string }
) {
  return fetchAPI<{ ok: boolean }>(`/api/leads/${leadId}`, {
    method: "PATCH",
    body: JSON.stringify(data),
  });
}

export async function updateLeadStatus(leadId: string, status: string) {
  return updateLead(leadId, { status });
}

export async function refineComment(leadId: string, feedback: string) {
  return fetchAPI<{ ok: boolean; draft_comment: string }>(
    `/api/leads/${leadId}/refine`,
    {
      method: "POST",
      body: JSON.stringify({ feedback }),
    }
  );
}

// Monitor
export async function triggerRun() {
  return fetchAPI<{ ok: boolean; message: string }>("/api/monitor/run", {
    method: "POST",
  });
}

export async function getMonitorRuns(limit = 10) {
  return fetchAPI<{ runs: any[]; count: number }>(
    `/api/monitor/runs?limit=${limit}`
  );
}

export async function getMonitorStatus() {
  return fetchAPI<{
    running: boolean;
    is_run_active: boolean;
    next_run_time: string | null;
  }>("/api/monitor/status");
}

export async function controlScheduler(action: "start" | "stop", intervalMinutes = 30) {
  return fetchAPI<{ ok: boolean; message: string }>("/api/monitor/scheduler", {
    method: "POST",
    body: JSON.stringify({ action, interval_minutes: intervalMinutes }),
  });
}

// Strategy
export async function getStrategy() {
  return fetchAPI<{
    total_runs: number;
    last_evolution_at: string | null;
    queries: {
      query: string;
      tier: string;
      score: number;
      source: string;
      times_run: number;
      total_leads_found: number;
      avg_intent_score: number;
      last_run_at: string | null;
    }[];
    subreddits: {
      name: string;
      tier: string;
      score: number;
      source: string;
      times_scanned: number;
      total_leads_found: number;
      avg_intent_score: number;
      lead_density: number;
      last_scanned_at: string | null;
    }[];
  }>("/api/strategy");
}

export async function getContext() {
  return fetchAPI<{ content: string }>("/api/strategy/context");
}

// Settings
export async function getSettings() {
  return fetchAPI<{ reddit_username: string }>("/api/settings");
}

export async function updateSettings(data: { reddit_username: string }) {
  return fetchAPI<{ ok: boolean }>("/api/settings", {
    method: "POST",
    body: JSON.stringify(data),
  });
}
