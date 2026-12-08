import { apiRequest } from "./apiClient";
import type {
  WorkspaceFileCreateInput,
  WorkspaceFileListResponse,
  WorkspaceFileResponse,
  WorkspaceFileUpsertInput,
} from "../types/api";

export async function listWorkspaceFiles(
  projectId: string,
  signal?: AbortSignal,
): Promise<WorkspaceFileListResponse> {
  return apiRequest<WorkspaceFileListResponse>(
    `/projects/${encodeURIComponent(projectId)}/files`,
    { signal },
  );
}

export async function readWorkspaceFile(
  projectId: string,
  path: string,
  signal?: AbortSignal,
): Promise<WorkspaceFileResponse> {
  return apiRequest<WorkspaceFileResponse>(
    `/projects/${encodeURIComponent(projectId)}/files/content?path=${encodeURIComponent(path)}`,
    { signal },
  );
}

export async function createWorkspaceFile(
  projectId: string,
  payload: WorkspaceFileCreateInput,
): Promise<WorkspaceFileResponse> {
  return apiRequest<WorkspaceFileResponse>(
    `/projects/${encodeURIComponent(projectId)}/files`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
  );
}

export async function saveWorkspaceFile(
  projectId: string,
  payload: WorkspaceFileUpsertInput,
): Promise<WorkspaceFileResponse> {
  return apiRequest<WorkspaceFileResponse>(
    `/projects/${encodeURIComponent(projectId)}/files/content`,
    {
      method: "PUT",
      body: JSON.stringify(payload),
    },
  );
}

export async function deleteWorkspaceFile(
  projectId: string,
  path: string,
): Promise<void> {
  return apiRequest<void>(
    `/projects/${encodeURIComponent(projectId)}/files/content?path=${encodeURIComponent(path)}`,
    {
      method: "DELETE",
    },
  );
}
