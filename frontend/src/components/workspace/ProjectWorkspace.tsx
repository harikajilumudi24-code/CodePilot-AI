import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type MouseEvent as ReactMouseEvent,
} from "react";
import type {
  AgentRun,
  AgentRunDetail,
  ExecutionLog,
  Project,
  RunConfiguration,
  RuntimeInfo,
  WebServerStatus,
  WorkspaceFileSummary,
} from "../../types/api";
import { getLatestTestResult } from "../../utils/runUtils";
import { AgentActivityPanel } from "./AgentActivityPanel";
import { CodeEditorPanel } from "./CodeEditorPanel";
import { ExplorerTree } from "./ExplorerTree";
import { LivePreviewPanel } from "./LivePreviewPanel";
import { ProjectOverviewCard } from "./ProjectOverviewCard";
import { RunHistoryPanel } from "./RunHistoryPanel";
import { TerminalPanel } from "./TerminalPanel";
import { TestResultsPanel } from "./TestResultsPanel";

export type BottomTab = "terminal" | "tests" | "history";

interface ProjectWorkspaceProps {
  project: Project | null;
  supportedRuntimes?: RuntimeInfo[];
  onOpenCreateModal: () => void;
  onOpenSettingsModal: () => void;

  // Explorer & Editor
  files?: WorkspaceFileSummary[];
  isLoadingFiles?: boolean;
  filesError?: string | null;
  openTabs?: string[];
  selectedFilePath: string | null;
  selectedFileLanguage: string;
  editorContent: string;
  dirtyPathSet?: ReadonlySet<string>;
  isCurrentFileDirty: boolean;
  diskUpdatedWhileDirty: boolean;
  isLoadingFileContent: boolean;
  isSavingFile: boolean;
  saveMessage: string | null;
  editorError: string | null;
  onSelectFile?: (path: string) => void;
  onCloseTab?: (path: string) => void;
  onCreateFile?: (path: string) => Promise<void>;
  onDeleteFile?: (path: string) => Promise<void>;
  onChangeEditorContent: (value: string) => void;
  onSaveFile: () => Promise<void>;
  onDiscardChanges: () => void;
  onReloadFromServer: () => Promise<void>;

  // Sandbox Execution & Config
  runConfig?: RunConfiguration;
  onUpdateRunConfig?: (next: RunConfiguration) => void;
  onRunSelectedFile: (overrideConfig?: RunConfiguration) => Promise<void>;
  onRunPytest: () => Promise<void>;
  terminalLogs: ExecutionLog[];
  projectExecutions?: ExecutionLog[];
  isRunningSandbox: boolean;
  sandboxError: string | null;

  // Agent Runs
  runs?: AgentRun[];
  activeRun: AgentRun | null;
  selectedRunDetail: AgentRunDetail | null;
  isLoadingRuns?: boolean;
  runsError?: string | null;
  isLoadingRunDetail: boolean;
  runDetailError: string | null;
  isStartingRun: boolean;
  startRunError: string | null;
  cancellingRunId: string | null;
  onSelectRun?: (runId: string) => void;
  onStartRun: (prompt: string, maxDebugIterations: number) => Promise<void>;
  onCancelRun: (runId: string) => Promise<void>;
  onRefreshRuns?: () => void;

  // Live Preview & Managed Web Server
  webServerStatus?: WebServerStatus | null;
  webServerAction?: "starting" | "stopping" | "restarting" | null;
  webPreviewReloadKey?: number;
  canStartWebServer?: boolean;
  onStartWebServer?: () => Promise<void>;
  onStopWebServer?: () => Promise<void>;
  onRestartWebServer?: () => Promise<void>;
  onRefreshWebLogs?: () => Promise<void>;
  htmlFiles?: WorkspaceFileSummary[];
  selectedPreviewPath?: string | null;
  previewSrcDoc?: string | null;
  previewSourceLabel?: string | null;
  isLoadingPreview?: boolean;
  previewError?: string | null;
  onRefreshPreview?: (explicitPath?: string | null) => Promise<void>;
  onSelectPreviewPath?: (path: string) => Promise<void>;

  // Layout controls
  requestedBottomTab?: BottomTab | null;
  onConsumeRequestedBottomTab?: () => void;
  isMobileSidebarOpen?: boolean;
  onCloseMobileSidebar?: () => void;
}

const DEFAULT_RUN_CONFIG: RunConfiguration = {
  argsText: "",
  stdinData: "",
  envVars: [],
  mode: "script",
};

const EMPTY_DIRTY_SET = new Set<string>();
const NOOP = () => {};
const ASYNC_NOOP = async () => {};

function clamp(value: number, min: number, max: number): number {
  return Math.max(min, Math.min(max, value));
}

export function ProjectWorkspace({
  project,
  supportedRuntimes = [],
  onOpenCreateModal,
  onOpenSettingsModal,
  files = [],
  isLoadingFiles = false,
  filesError = null,
  openTabs,
  selectedFilePath,
  selectedFileLanguage,
  editorContent,
  dirtyPathSet = EMPTY_DIRTY_SET,
  isCurrentFileDirty,
  diskUpdatedWhileDirty,
  isLoadingFileContent,
  isSavingFile,
  saveMessage,
  editorError,
  onSelectFile = NOOP,
  onCloseTab = NOOP,
  onCreateFile = ASYNC_NOOP,
  onDeleteFile = ASYNC_NOOP,
  onChangeEditorContent,
  onSaveFile,
  onDiscardChanges,
  onReloadFromServer,
  runConfig = DEFAULT_RUN_CONFIG,
  onUpdateRunConfig = NOOP,
  onRunSelectedFile,
  onRunPytest,
  terminalLogs,
  projectExecutions,
  isRunningSandbox,
  sandboxError,
  runs = [],
  activeRun,
  selectedRunDetail,
  isLoadingRuns = false,
  runsError = null,
  isLoadingRunDetail,
  runDetailError,
  isStartingRun,
  startRunError,
  cancellingRunId,
  onSelectRun = NOOP,
  onStartRun,
  onCancelRun,
  onRefreshRuns = NOOP,
  webServerStatus = null,
  webServerAction = null,
  webPreviewReloadKey = 0,
  canStartWebServer = false,
  onStartWebServer = ASYNC_NOOP,
  onStopWebServer = ASYNC_NOOP,
  onRestartWebServer = ASYNC_NOOP,
  onRefreshWebLogs = ASYNC_NOOP,
  htmlFiles = [],
  selectedPreviewPath = null,
  previewSrcDoc = null,
  previewSourceLabel = null,
  isLoadingPreview = false,
  previewError = null,
  onRefreshPreview = ASYNC_NOOP,
  onSelectPreviewPath = ASYNC_NOOP,
  requestedBottomTab = null,
  onConsumeRequestedBottomTab,
  isMobileSidebarOpen = false,
  onCloseMobileSidebar = NOOP,
}: ProjectWorkspaceProps) {
  const [bottomTab, setBottomTab] = useState<BottomTab>("terminal");

  // Resizable & Collapsible panel state
  const [leftWidth, setLeftWidth] = useState(250);
  const [rightWidth, setRightWidth] = useState(296);
  const [bottomHeight, setBottomHeight] = useState(248);
  const [previewWidth, setPreviewWidth] = useState(380);

  const [isLeftCollapsed, setIsLeftCollapsed] = useState(false);
  const [isRightCollapsed, setIsRightCollapsed] = useState(false);
  const [isBottomCollapsed, setIsBottomCollapsed] = useState(false);
  const [isPreviewCollapsed, setIsPreviewCollapsed] = useState(false);

  const dragCleanupRef = useRef<(() => void) | null>(null);

  useEffect(() => {
    if (requestedBottomTab) {
      setBottomTab(requestedBottomTab);
      setIsBottomCollapsed(false);
      onConsumeRequestedBottomTab?.();
    }
  }, [requestedBottomTab, onConsumeRequestedBottomTab]);

  useEffect(() => {
    return () => {
      dragCleanupRef.current?.();
    };
  }, []);

  const startResize = useCallback(
    (
      axis: "x" | "y",
      initialCoord: number,
      initialSize: number,
      min: number,
      max: number,
      invertDelta: boolean,
      setter: (next: number) => void,
    ) => {
      dragCleanupRef.current?.();
      document.body.style.userSelect = "none";

      const handleMouseMove = (moveEvent: MouseEvent) => {
        const current = axis === "x" ? moveEvent.clientX : moveEvent.clientY;
        const rawDelta = current - initialCoord;
        const signedDelta = invertDelta ? -rawDelta : rawDelta;
        setter(clamp(initialSize + signedDelta, min, max));
      };

      const cleanup = () => {
        document.body.style.userSelect = "";
        window.removeEventListener("mousemove", handleMouseMove);
        window.removeEventListener("mouseup", cleanup);
        dragCleanupRef.current = null;
      };

      window.addEventListener("mousemove", handleMouseMove);
      window.addEventListener("mouseup", cleanup);
      dragCleanupRef.current = cleanup;
    },
    [],
  );

  const handleDragLeft = (e: ReactMouseEvent<HTMLDivElement>) => {
    e.preventDefault();
    startResize("x", e.clientX, leftWidth, 190, 380, false, setLeftWidth);
  };

  const handleDragRight = (e: ReactMouseEvent<HTMLDivElement>) => {
    e.preventDefault();
    startResize("x", e.clientX, rightWidth, 240, 430, true, setRightWidth);
  };

  const handleDragBottom = (e: ReactMouseEvent<HTMLDivElement>) => {
    e.preventDefault();
    startResize("y", e.clientY, bottomHeight, 160, 480, true, setBottomHeight);
  };

  const handleDragPreview = (e: ReactMouseEvent<HTMLDivElement>) => {
    e.preventDefault();
    startResize("x", e.clientX, previewWidth, 260, 640, true, setPreviewWidth);
  };

  if (!project) {
    return (
      <main className="flex flex-1 flex-col items-center justify-center bg-[#0b0e14] p-6 text-center">
        <div className="max-w-md rounded-2xl border border-[#222736] bg-[#121620] p-8 shadow-xl">
          <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-xl bg-indigo-500/15 text-base font-bold text-indigo-300">
            CP
          </div>
          <h2 className="mt-4 text-lg font-semibold text-slate-100">
            Welcome to CodePilot AI
          </h2>
          <p className="mt-2 text-sm text-slate-400">
            Create or select a project to generate code with Gemini &amp; LangGraph and execute safely inside isolated Python 3.11 Docker containers.
          </p>
          <button
            type="button"
            onClick={onOpenCreateModal}
            className="mt-6 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white transition hover:bg-indigo-500"
          >
            Create First Project
          </button>
        </div>
      </main>
    );
  }

  const effectiveTabs =
    openTabs && openTabs.length > 0
      ? openTabs
      : selectedFilePath
        ? [selectedFilePath]
        : [];
  const effectiveExecutions = projectExecutions ?? terminalLogs;
  const testResults = selectedRunDetail?.test_results ?? [];
  const latestTestResult = getLatestTestResult(
    testResults,
    selectedRunDetail?.execution_logs ?? terminalLogs,
  );
  const effectiveAgentActivityRun = selectedRunDetail;

  return (
    <main className="relative flex min-h-0 flex-1 overflow-hidden bg-[#0b0e14] p-2.5">
      {/* Mobile Explorer backdrop */}
      {isMobileSidebarOpen && (
        <div
          className="fixed inset-0 z-30 bg-black/60 lg:hidden"
          onClick={onCloseMobileSidebar}
        />
      )}

      {/* LEFT COLUMN: Explorer + Project Overview */}
      {!isLeftCollapsed ? (
        <>
          <div
            style={{ width: `${leftWidth}px` }}
            className={`${
              isMobileSidebarOpen
                ? "fixed inset-y-12 left-0 z-40 flex bg-[#0b0e14] p-2.5 shadow-2xl"
                : "hidden lg:flex"
            } h-full min-h-0 shrink-0 flex-col gap-2.5`}
          >
            <ExplorerTree
              projectName={project.name}
              files={files}
              selectedFilePath={selectedFilePath}
              dirtyPathSet={dirtyPathSet}
              isLoading={isLoadingFiles}
              error={filesError}
              onSelectFile={(path) => {
                onSelectFile(path);
                onCloseMobileSidebar();
              }}
              onCreateFile={onCreateFile}
              onDeleteFile={onDeleteFile}
              onCollapsePanel={() => {
                setIsLeftCollapsed(true);
                onCloseMobileSidebar();
              }}
            />

            <ProjectOverviewCard
              project={project}
              activeRun={activeRun}
              latestRun={runs[0] ?? selectedRunDetail}
              isRunningSandbox={isRunningSandbox}
              webServerStatus={webServerStatus}
              onOpenSettings={onOpenSettingsModal}
            />
          </div>

          {/* Left Horizontal Resize Handle */}
          <div
            role="separator"
            aria-orientation="vertical"
            aria-label="Resize Explorer panel"
            onMouseDown={handleDragLeft}
            className="hidden w-2.5 shrink-0 cursor-col-resize items-center justify-center group lg:flex"
          >
            <span className="h-10 w-0.5 rounded-full bg-transparent transition group-hover:bg-indigo-500/70" />
          </div>
        </>
      ) : (
        <div className="mr-2 hidden flex-col items-center gap-2 lg:flex">
          <button
            type="button"
            onClick={() => setIsLeftCollapsed(false)}
            title="Expand Explorer & Project Overview"
            aria-label="Expand Explorer panel"
            className="flex h-9 w-8 items-center justify-center rounded-xl border border-[#222736] bg-[#121620] text-xs font-semibold text-slate-300 transition hover:border-[#343d59] hover:text-white"
          >
            ›
          </button>
        </div>
      )}

      {/* RIGHT MAIN WORKSPACE (Top Row: Editor + Agent Activity | Bottom Row: Terminal/Tests/History + Preview) */}
      <div className="flex min-h-0 min-w-0 flex-1 flex-col">
        {/* TOP ROW */}
        <div className="flex min-h-0 flex-1">
          <CodeEditorPanel
            openTabs={effectiveTabs}
            filePath={selectedFilePath}
            language={selectedFileLanguage}
            content={editorContent}
            dirtyPathSet={dirtyPathSet}
            isDirty={isCurrentFileDirty}
            isLoadingFile={isLoadingFileContent}
            isSaving={isSavingFile}
            isRunningSandbox={isRunningSandbox}
            diskUpdatedWhileDirty={diskUpdatedWhileDirty}
            saveMessage={saveMessage}
            error={editorError}
            runtime={project.runtime}
            supportedRuntimes={supportedRuntimes}
            runConfig={runConfig}
            activeRun={activeRun}
            isStartingRun={isStartingRun}
            startRunError={startRunError}
            cancellingRunId={cancellingRunId}
            isRightPanelCollapsed={isRightCollapsed}
            webServerStatus={webServerStatus}
            webServerAction={webServerAction}
            canStartWebServer={canStartWebServer}
            onStartWebServer={onStartWebServer}
            onStopWebServer={onStopWebServer}
            onRestartWebServer={onRestartWebServer}
            onSelectTab={onSelectFile}
            onCloseTab={onCloseTab}
            onCreateFile={onCreateFile}
            onChangeContent={onChangeEditorContent}
            onSaveFile={onSaveFile}
            onDiscardChanges={onDiscardChanges}
            onReloadFromServer={onReloadFromServer}
            onUpdateRunConfig={onUpdateRunConfig}
            onRunSelectedFile={onRunSelectedFile}
            onRunPytest={onRunPytest}
            onStartRun={onStartRun}
            onCancelRun={onCancelRun}
            onToggleRightPanel={() => setIsRightCollapsed((prev) => !prev)}
          />

          {/* Right Resize Handle + Agent Activity Panel */}
          {!isRightCollapsed && (
            <>
              <div
                role="separator"
                aria-orientation="vertical"
                aria-label="Resize Agent Activity panel"
                onMouseDown={handleDragRight}
                className="hidden w-2.5 shrink-0 cursor-col-resize items-center justify-center group lg:flex"
              >
                <span className="h-10 w-0.5 rounded-full bg-transparent transition group-hover:bg-indigo-500/70" />
              </div>

              <div
                style={{ width: `${rightWidth}px` }}
                className="hidden min-h-0 shrink-0 lg:block"
              >
                <AgentActivityPanel
                  run={effectiveAgentActivityRun}
                  isLoading={isLoadingRunDetail}
                  error={runDetailError}
                  cancellingRunId={cancellingRunId}
                  onCancelRun={onCancelRun}
                />
              </div>
            </>
          )}
        </div>

        {/* VERTICAL RESIZE HANDLE BETWEEN TOP & BOTTOM ROWS */}
        {!isBottomCollapsed && (
          <div
            role="separator"
            aria-orientation="horizontal"
            aria-label="Resize bottom panel height"
            onMouseDown={handleDragBottom}
            className="flex h-2.5 shrink-0 cursor-row-resize items-center justify-center group"
          >
            <span className="h-0.5 w-14 rounded-full bg-transparent transition group-hover:bg-indigo-500/70" />
          </div>
        )}

        {/* BOTTOM ROW */}
        {!isBottomCollapsed ? (
          <div
            style={{ height: `${bottomHeight}px` }}
            className="flex min-h-0 shrink-0"
          >
            {/* Bottom-Left/Center Card: Terminal | Test Results | Execution History */}
            <section className="flex min-h-0 min-w-0 flex-1 flex-col rounded-xl border border-[#222736] bg-[#121620]">
              <div className="flex items-center justify-between border-b border-[#222736] bg-[#141926] px-2 rounded-t-xl">
                <div className="flex items-center">
                  <button
                    type="button"
                    onClick={() => setBottomTab("terminal")}
                    className={`flex items-center gap-1.5 border-b-2 px-3 py-2 text-xs font-medium transition ${
                      bottomTab === "terminal"
                        ? "border-indigo-500 text-white"
                        : "border-transparent text-slate-400 hover:text-slate-200"
                    }`}
                  >
                    <span className="font-mono text-[11px] text-slate-400">&gt;_</span>
                    <span>Terminal</span>
                  </button>

                  <button
                    type="button"
                    onClick={() => setBottomTab("tests")}
                    className={`flex items-center gap-1.5 border-b-2 px-3 py-2 text-xs font-medium transition ${
                      bottomTab === "tests"
                        ? "border-indigo-500 text-white"
                        : "border-transparent text-slate-400 hover:text-slate-200"
                    }`}
                  >
                    <svg
                      viewBox="0 0 24 24"
                      fill="none"
                      stroke="currentColor"
                      strokeWidth="2"
                      className="h-3.5 w-3.5 text-slate-400"
                      aria-hidden="true"
                    >
                      <path d="M9 3h6" />
                      <path d="M10 3v5l-5.2 9.1A2 2 0 0 0 6.5 20h11a2 2 0 0 0 1.7-2.9L14 8V3" />
                    </svg>
                    <span>Test Results</span>
                    {latestTestResult && (
                      <span
                        className={`rounded px-1.5 py-0.5 font-mono text-[10px] ${
                          latestTestResult.total_tests > 0 &&
                          latestTestResult.failed_tests === 0 &&
                          latestTestResult.error_tests === 0
                            ? "bg-emerald-500/15 text-emerald-300"
                            : "bg-rose-500/15 text-rose-300"
                        }`}
                      >
                        {latestTestResult.passed_tests}/
                        {latestTestResult.total_tests}
                      </span>
                    )}
                  </button>

                  <button
                    type="button"
                    onClick={() => setBottomTab("history")}
                    className={`flex items-center gap-1.5 border-b-2 px-3 py-2 text-xs font-medium transition ${
                      bottomTab === "history"
                        ? "border-indigo-500 text-white"
                        : "border-transparent text-slate-400 hover:text-slate-200"
                    }`}
                  >
                    <svg
                      viewBox="0 0 24 24"
                      fill="none"
                      stroke="currentColor"
                      strokeWidth="2"
                      className="h-3.5 w-3.5 text-slate-400"
                      aria-hidden="true"
                    >
                      <circle cx="12" cy="12" r="10" />
                      <polyline points="12 6 12 12 16 14" />
                    </svg>
                    <span>Execution History</span>
                  </button>
                </div>

                <div className="flex items-center gap-1.5 pr-1">
                  {sandboxError && (
                    <span className="hidden max-w-xs truncate text-[11px] text-rose-300 sm:inline">
                      {sandboxError}
                    </span>
                  )}
                  {isPreviewCollapsed && (
                    <button
                      type="button"
                      onClick={() => setIsPreviewCollapsed(false)}
                      className="hidden rounded border border-[#2a334d] bg-[#1a2133] px-2 py-0.5 text-[10px] text-slate-300 hover:text-white md:inline-block"
                    >
                      Show Preview
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() => setIsBottomCollapsed(true)}
                    title="Collapse bottom drawer"
                    aria-label="Collapse bottom drawer"
                    className="rounded px-1.5 py-0.5 text-xs text-slate-400 hover:bg-[#1e2538] hover:text-white"
                  >
                    ×
                  </button>
                </div>
              </div>

              <div className="min-h-0 flex-1 overflow-hidden rounded-b-xl">
                {bottomTab === "terminal" && (
                  <TerminalPanel
                    logs={terminalLogs}
                    isLoading={isLoadingRunDetail}
                    error={sandboxError}
                    webServerStatus={webServerStatus}
                    onRefreshWebLogs={onRefreshWebLogs}
                  />
                )}
                {bottomTab === "tests" && (
                  <TestResultsPanel
                    testResults={testResults}
                    executionLogs={
                      selectedRunDetail?.execution_logs ?? terminalLogs
                    }
                  />
                )}
                {bottomTab === "history" && (
                  <RunHistoryPanel
                    runs={runs}
                    executionLogs={effectiveExecutions}
                    selectedRunId={selectedRunDetail?.id ?? null}
                    isLoading={isLoadingRuns}
                    error={runsError}
                    cancellingRunId={cancellingRunId}
                    onSelectRun={onSelectRun}
                    onCancelRun={(runId) => void onCancelRun(runId)}
                    onRefresh={onRefreshRuns}
                  />
                )}
              </div>
            </section>

            {/* Bottom-Right Live Preview & Files Panel */}
            {!isPreviewCollapsed && (
              <>
                <div
                  role="separator"
                  aria-orientation="vertical"
                  aria-label="Resize Preview panel"
                  onMouseDown={handleDragPreview}
                  className="hidden w-2.5 shrink-0 cursor-col-resize items-center justify-center group md:flex"
                >
                  <span className="h-10 w-0.5 rounded-full bg-transparent transition group-hover:bg-indigo-500/70" />
                </div>

                <div
                  style={{ width: `${previewWidth}px` }}
                  className="hidden min-h-0 shrink-0 md:block"
                >
                  <LivePreviewPanel
                    htmlFiles={htmlFiles}
                    selectedPreviewPath={selectedPreviewPath}
                    previewSrcDoc={previewSrcDoc}
                    previewSourceLabel={previewSourceLabel}
                    isLoadingPreview={isLoadingPreview}
                    previewError={previewError}
                    runFiles={selectedRunDetail?.files ?? []}
                    workspaceFiles={files}
                    webServerStatus={webServerStatus}
                    webServerAction={webServerAction}
                    webPreviewReloadKey={webPreviewReloadKey}
                    canStartWebServer={canStartWebServer}
                    onStartWebServer={onStartWebServer}
                    onStopWebServer={onStopWebServer}
                    onRestartWebServer={onRestartWebServer}
                    onRefreshPreview={onRefreshPreview}
                    onSelectPreviewPath={onSelectPreviewPath}
                    onOpenFileInEditor={onSelectFile}
                    onCollapse={() => setIsPreviewCollapsed(true)}
                  />
                </div>
              </>
            )}
          </div>
        ) : (
          <div className="mt-2 flex shrink-0 items-center justify-between rounded-xl border border-[#222736] bg-[#121620] px-3 py-1.5 text-xs">
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => {
                  setBottomTab("terminal");
                  setIsBottomCollapsed(false);
                }}
                className="rounded px-2 py-0.5 text-slate-300 hover:bg-[#1c2336] hover:text-white"
              >
                &gt;_ Terminal
              </button>
              <button
                type="button"
                onClick={() => {
                  setBottomTab("tests");
                  setIsBottomCollapsed(false);
                }}
                className="rounded px-2 py-0.5 text-slate-300 hover:bg-[#1c2336] hover:text-white"
              >
                Test Results
              </button>
              <button
                type="button"
                onClick={() => {
                  setBottomTab("history");
                  setIsBottomCollapsed(false);
                }}
                className="rounded px-2 py-0.5 text-slate-300 hover:bg-[#1c2336] hover:text-white"
              >
                Execution History
              </button>
            </div>
            <button
              type="button"
              onClick={() => {
                setIsBottomCollapsed(false);
                setIsPreviewCollapsed(false);
              }}
              className="rounded border border-[#2a334d] bg-[#1b2235] px-2.5 py-0.5 text-[11px] text-slate-200 hover:text-white"
            >
              Restore Bottom Drawer
            </button>
          </div>
        )}
      </div>
    </main>
  );
}
