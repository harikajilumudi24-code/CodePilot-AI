import { apiRequest } from "./apiClient";
import type {
  AgentRunCancelResponse,
  AgentRunCreateInput,
  AgentRunDetail,
  AgentRunListResponse,
  AgentRun,
} from "../types/api";

export async function startAgentRun(
  projectId: string,
  payload: AgentRunCreateInput,
): Promise<AgentRun> {
  return apiRequest<AgentRun>(
    `/projects/${encodeURIComponent(projectId)}/runs`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
  );
}

export async function listAgentRuns(
  projectId: string,
  limit = 20,
  offset = 0,
  signal?: AbortSignal,
): Promise<AgentRunListResponse> {
  return apiRequest<AgentRunListResponse>(
    `/projects/${encodeURIComponent(projectId)}/runs?limit=${limit}&offset=${offset}`,
    { signal },
  );
}

export async function getAgentRunDetail(
  projectId: string,
  runId: string,
  signal?: AbortSignal,
): Promise<AgentRunDetail> {
  return apiRequest<AgentRunDetail>(
    `/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}`,
    { signal },
  );
}

export async function cancelAgentRun(
  projectId: string,
  runId: string,
): Promise<AgentRunCancelResponse> {
  return apiRequest<AgentRunCancelResponse>(
    `/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}/cancel`,
    {
      method: "POST",
    },
  );
}
