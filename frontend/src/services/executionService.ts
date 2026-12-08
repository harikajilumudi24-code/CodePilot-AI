import { apiRequest } from "./apiClient";
import type {
  ExecutionCreateInput,
  ExecutionListResponse,
  ExecutionLog,
  WebServerLogs,
  WebServerStartInput,
  WebServerStatus,
} from "../types/api";

export async function executeProjectCode(
  projectId: string,
  payload: ExecutionCreateInput,
): Promise<ExecutionLog> {
  return apiRequest<ExecutionLog>(
    `/projects/${encodeURIComponent(projectId)}/executions`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
  );
}

export async function listProjectExecutions(
  projectId: string,
  limit = 20,
  offset = 0,
  signal?: AbortSignal,
): Promise<ExecutionListResponse> {
  return apiRequest<ExecutionListResponse>(
    `/projects/${encodeURIComponent(projectId)}/executions?limit=${limit}&offset=${offset}`,
    { signal },
  );
}

export async function startWebServer(
  projectId: string,
  payload: WebServerStartInput = {},
): Promise<WebServerStatus> {
  return apiRequest<WebServerStatus>(
    `/projects/${encodeURIComponent(projectId)}/web/start`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
  );
}

export async function stopWebServer(projectId: string): Promise<WebServerStatus> {
  return apiRequest<WebServerStatus>(
    `/projects/${encodeURIComponent(projectId)}/web/stop`,
    {
      method: "POST",
    },
  );
}

export async function restartWebServer(
  projectId: string,
  payload?: WebServerStartInput,
): Promise<WebServerStatus> {
  return apiRequest<WebServerStatus>(
    `/projects/${encodeURIComponent(projectId)}/web/restart`,
    {
      method: "POST",
      body: payload ? JSON.stringify(payload) : undefined,
    },
  );
}

export async function getWebServerStatus(
  projectId: string,
  signal?: AbortSignal,
): Promise<WebServerStatus> {
  return apiRequest<WebServerStatus>(
    `/projects/${encodeURIComponent(projectId)}/web/status`,
    { signal },
  );
}

export async function getWebServerLogs(
  projectId: string,
  signal?: AbortSignal,
): Promise<WebServerLogs> {
  return apiRequest<WebServerLogs>(
    `/projects/${encodeURIComponent(projectId)}/web/logs`,
    { signal },
  );
}
