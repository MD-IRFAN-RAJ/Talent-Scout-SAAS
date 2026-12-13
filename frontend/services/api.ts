import type {
  AnalysisReportResponse,
  AnalysisStatusResponse,
  HiringRequest,
  ProviderStatus,
  SearchPlan,
} from "./types";

export const API_BASE =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/$/, "") || "http://localhost:8000";

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers || {}),
    },
  });
  if (!res.ok) {
    const errText = await res.text().catch(() => "");
    throw new Error(errText || `HTTP ${res.status}`);
  }
  return res.json() as Promise<T>;
}

export async function createAnalysis(payload: HiringRequest): Promise<{
  id: string;
  thread_id: string;
  status: string;
  current_stage: string;
  pending_interrupt: AnalysisStatusResponse["pending_interrupt"];
}> {
  return requestJson("/api/analyses", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function getAnalysis(id: string): Promise<AnalysisStatusResponse> {
  return requestJson(`/api/analyses/${id}`);
}

export async function resumeAnalysis(
  id: string,
  payload:
    | { type: "clarification"; answers: Record<string, string> }
    | { type: "search_plan_approval"; approved: boolean; search_plan?: SearchPlan }
): Promise<AnalysisStatusResponse> {
  return requestJson(`/api/analyses/${id}/resume`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function getReport(id: string): Promise<AnalysisReportResponse> {
  return requestJson(`/api/analyses/${id}/report`);
}

export async function getHealth(): Promise<{
  status: string;
  llm_provider: string;
  adzuna_configured: boolean;
  mock_jobs_enabled: boolean;
}> {
  return requestJson("/health");
}

export async function getProviders(): Promise<{ providers: ProviderStatus[] }> {
  return requestJson("/api/providers");
}
