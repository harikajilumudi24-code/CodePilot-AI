import { apiRequest } from "./apiClient";
import type {
  Project,
  ProjectCreateInput,
  ProjectListResponse,
  ProjectUpdateInput,
} from "../types/api";

export async function listProjects(limit = 50, offset = 0): Promise<ProjectListResponse> {
  return apiRequest<ProjectListResponse>(`/projects?limit=${limit}&offset=${offset}`);
}

export async function createProject(payload: ProjectCreateInput): Promise<Project> {
  return apiRequest<Project>("/projects", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function updateProject(projectId: string, payload: ProjectUpdateInput): Promise<Project> {
  return apiRequest<Project>(`/projects/${encodeURIComponent(projectId)}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export async function deleteProject(projectId: string): Promise<void> {
  return apiRequest<void>(`/projects/${encodeURIComponent(projectId)}`, {
    method: "DELETE",
  });
}
