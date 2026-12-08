export interface RuntimeInfo {
  id: string;
  display_name: string;
  language: string;
  test_runner: string;
}

export interface HealthResponse {
  status: "ok" | "degraded";
  app_name: string;
  version: string;
  environment: string;
  database: "connected" | "unreachable";
  database_error: string | null;
  supported_runtimes: RuntimeInfo[];
}

export interface Project {
  id: string;
  name: string;
  description: string | null;
  runtime: string;
  created_at: string;
  updated_at: string;
}

export interface ProjectCreateInput {
  name: string;
  description?: string | null;
  runtime: string;
}

export interface ProjectUpdateInput {
  name?: string;
  description?: string | null;
  runtime?: string;
}

export interface ProjectListResponse {
  items: Project[];
  total: number;
  limit: number;
  offset: number;
}

// Workspace Files (Phase 2)
export interface WorkspaceFileSummary {
  path: string;
  size_bytes: number;
  sha256: string;
  language: string;
  is_test: boolean;
  updated_at: string;
}

export interface WorkspaceFileResponse extends WorkspaceFileSummary {
  content: string;
}

export interface WorkspaceFileListResponse {
  project_id: string;
  files: WorkspaceFileSummary[];
  total: number;
}

export interface WorkspaceFileCreateInput {
  path: string;
  content: string;
  overwrite?: boolean;
}

export interface WorkspaceFileUpsertInput {
  path: string;
  content: string;
}

// Executions (Phase 2)
export type ExecutionType = "app_run" | "pytest";
export type ExecutionMode = "script" | "cli" | "module" | "web";
export type WebServerState = "stopped" | "starting" | "running" | "error";

export interface ExecutionCreateInput {
  execution_type: ExecutionType;
  entrypoint?: string | null;
  args?: string[];
  stdin_data?: string | null;
  env_vars?: Record<string, string>;
  execution_mode?: ExecutionMode;
  timeout_seconds?: number | null;
}

export interface EnvVarEntry {
  key: string;
  value: string;
}

export interface RunConfiguration {
  argsText: string;
  stdinData: string;
  envVars: EnvVarEntry[];
  mode: ExecutionMode;
}

export interface ExecutionLog {
  id: string;
  project_id: string;
  run_id: string | null;
  iteration: number;
  execution_type: ExecutionType;
  runtime: string;
  command: string;
  exit_code: number | null;
  stdout: string;
  stderr: string;
  timed_out: boolean;
  duration_ms: number;
  created_at: string;
  preview_url?: string | null;
  server_status?: WebServerState | null;
}

export interface WebServerStartInput {
  entrypoint?: string | null;
  args?: string[];
  env_vars?: Record<string, string>;
  timeout_seconds?: number | null;
}

export interface WebServerStatus {
  project_id: string;
  status: WebServerState;
  entrypoint: string | null;
  command: string | null;
  runtime: string;
  container_name: string | null;
  container_id: string | null;
  container_port: number | null;
  host_port: number | null;
  preview_url: string | null;
  exit_code: number | null;
  timed_out: boolean;
  stdout: string;
  stderr: string;
  error_message: string | null;
  started_at: string | null;
  execution_log_id: string | null;
}

export interface WebServerLogs {
  project_id: string;
  status: WebServerState;
  container_name: string | null;
  preview_url: string | null;
  stdout: string;
  stderr: string;
  error_message: string | null;
}

export interface ExecutionListResponse {
  project_id: string;
  items: ExecutionLog[];
  total: number;
  limit: number;
  offset: number;
}

// Agent Runs (Phase 3)
export type RunStatus =
  | "queued"
  | "planning"
  | "coding"
  | "executing"
  | "debugging"
  | "testing"
  | "completed"
  | "completed_with_failures"
  | "failed"
  | "cancelled";

export type TaskStatus = "pending" | "in_progress" | "completed" | "failed";
export type FileCreator = "developer" | "debugger" | "tester" | "user";

export interface RunTask {
  id: string;
  run_id: string;
  sequence_order: number;
  title: string;
  description: string;
  target_files: string[];
  status: TaskStatus;
  created_at: string;
  updated_at: string;
}

export interface ProjectFileSnapshot {
  id: string;
  project_id: string;
  run_id: string;
  file_path: string;
  language: string;
  content: string;
  sha256: string;
  version: number;
  is_test: boolean;
  created_by: FileCreator;
  created_at: string;
}

export interface TestCaseResult {
  classname?: string;
  name: string;
  status: "passed" | "failed" | "skipped" | "error";
  duration?: string;
  message?: string;
}

export interface TestResult {
  id: string;
  run_id: string;
  execution_log_id: string;
  total_tests: number;
  passed_tests: number;
  failed_tests: number;
  skipped_tests: number;
  error_tests: number;
  cases_json: TestCaseResult[];
  created_at: string;
}

export interface PlanExecutionConfig {
  entrypoint?: string;
  runtime?: string;
  args?: string[];
  mode?: ExecutionMode;
}

export interface PlanJson {
  summary?: string;
  entrypoint?: string;
  architecture_notes?: string;
  execution?: PlanExecutionConfig;
  tasks?: Array<{
    sequence_order: number;
    title: string;
    description: string;
    target_files: string[];
  }>;
}

export interface TokenUsageTotals {
  prompt_tokens?: number;
  completion_tokens?: number;
  total_tokens?: number;
  calls?: number;
}

export interface TokenUsageJson {
  by_agent?: Record<string, TokenUsageTotals & { model?: string }>;
  total?: TokenUsageTotals;
}

export interface AgentRun {
  id: string;
  project_id: string;
  prompt: string;
  status: RunStatus;
  current_stage: string | null;
  debug_iterations: number;
  max_debug_iterations: number;
  plan_json: PlanJson | null;
  error_summary: string | null;
  token_usage_json: TokenUsageJson | null;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
}

export interface AgentRunDetail extends AgentRun {
  tasks: RunTask[];
  files: ProjectFileSnapshot[];
  execution_logs: ExecutionLog[];
  test_results: TestResult[];
}

export interface AgentRunListResponse {
  project_id: string;
  items: AgentRun[];
  total: number;
  limit: number;
  offset: number;
}

export interface AgentRunCreateInput {
  prompt: string;
  max_debug_iterations?: number | null;
}

export interface AgentRunCancelResponse extends AgentRun {
  cancellation_completed: boolean;
  message: string;
}

export const ACTIVE_RUN_STATUSES: ReadonlySet<RunStatus> = new Set<RunStatus>([
  "queued",
  "planning",
  "coding",
  "executing",
  "debugging",
  "testing",
]);

export function isRunActive(status: RunStatus): boolean {
  return ACTIVE_RUN_STATUSES.has(status);
}
