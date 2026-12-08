import Editor, { type OnMount } from "@monaco-editor/react";
import { FormEvent, useEffect, useState } from "react";
import {
  isRunActive,
  type AgentRun,
  type RunConfiguration,
  type RuntimeInfo,
  type WebServerStatus,
} from "../../types/api";
import { AgentPromptPopover } from "./AgentPromptPopover";
import { RunConfigPopover } from "./RunConfigPopover";

interface CodeEditorPanelProps {
  openTabs: string[];
  filePath: string | null;
  language: string;
  content: string;
  dirtyPathSet: ReadonlySet<string>;
  isDirty: boolean;
  isLoadingFile: boolean;
  isSaving: boolean;
  isRunningSandbox: boolean;
  diskUpdatedWhileDirty: boolean;
  saveMessage: string | null;
  error: string | null;
  runtime: string;
  supportedRuntimes?: RuntimeInfo[];
  runConfig: RunConfiguration;
  activeRun: AgentRun | null;
  isStartingRun: boolean;
  startRunError: string | null;
  cancellingRunId: string | null;
  isRightPanelCollapsed?: boolean;
  webServerStatus?: WebServerStatus | null;
  webServerAction?: "starting" | "stopping" | "restarting" | null;
  canStartWebServer?: boolean;
  onStartWebServer?: () => Promise<void>;
  onStopWebServer?: () => Promise<void>;
  onRestartWebServer?: () => Promise<void>;
  onSelectTab: (path: string) => void;
  onCloseTab: (path: string) => void;
  onCreateFile: (path: string) => Promise<void>;
  onChangeContent: (value: string) => void;
  onSaveFile: () => Promise<void>;
  onDiscardChanges: () => void;
  onReloadFromServer: () => Promise<void>;
  onUpdateRunConfig: (next: RunConfiguration) => void;
  onRunSelectedFile: (overrideConfig?: RunConfiguration) => Promise<void>;
  onRunPytest: () => Promise<void>;
  onStartRun: (prompt: string, maxDebugIterations: number) => Promise<void>;
  onCancelRun: (runId: string) => Promise<void>;
  onToggleRightPanel?: () => void;
}

function mapMonacoLanguage(
  filePath: string | null,
  backendLanguage: string,
): string {
  if (filePath) {
    const lower = filePath.toLowerCase();
    if (lower.endsWith(".py") || lower.endsWith(".pyi")) {
      return "python";
    }
    if (lower.endsWith(".html") || lower.endsWith(".htm") || lower.endsWith(".svg")) {
      return "html";
    }
    if (lower.endsWith(".css")) {
      return "css";
    }
    if (lower.endsWith(".js") || lower.endsWith(".jsx")) {
      return "javascript";
    }
    if (lower.endsWith(".ts") || lower.endsWith(".tsx")) {
      return "typescript";
    }
    if (lower.endsWith(".json")) {
      return "json";
    }
    if (lower.endsWith(".md")) {
      return "markdown";
    }
    if (lower.endsWith(".yaml") || lower.endsWith(".yml")) {
      return "yaml";
    }
    if (lower.endsWith(".toml") || lower.endsWith(".ini") || lower.endsWith(".cfg")) {
      return "ini";
    }
    if (lower.endsWith(".sh")) {
      return "shell";
    }
  }
  return backendLanguage === "python" ? "python" : "plaintext";
}

function TabIcon({ name }: { name: string }) {
  const lower = name.toLowerCase();
  if (lower.endsWith(".py")) {
    return <span className="text-[10px] font-bold text-amber-300">Py</span>;
  }
  if (lower.endsWith(".html") || lower.endsWith(".htm")) {
    return <span className="text-[10px] font-bold text-orange-400">&lt;/&gt;</span>;
  }
  if (lower.endsWith(".css")) {
    return <span className="text-[10px] font-bold text-sky-400">#</span>;
  }
  if (lower.endsWith(".js") || lower.endsWith(".ts")) {
    return <span className="text-[10px] font-bold text-yellow-300">JS</span>;
  }
  return <span className="text-[10px] text-slate-400">≡</span>;
}

export function CodeEditorPanel({
  openTabs,
  filePath,
  language,
  content,
  dirtyPathSet,
  isDirty,
  isLoadingFile,
  isSaving,
  isRunningSandbox,
  diskUpdatedWhileDirty,
  saveMessage,
  error,
  runtime,
  supportedRuntimes,
  runConfig,
  activeRun,
  isStartingRun,
  startRunError,
  cancellingRunId,
  isRightPanelCollapsed = false,
  webServerStatus = null,
  webServerAction = null,
  canStartWebServer = false,
  onStartWebServer,
  onStopWebServer,
  onRestartWebServer,
  onSelectTab,
  onCloseTab,
  onCreateFile,
  onChangeContent,
  onSaveFile,
  onDiscardChanges,
  onReloadFromServer,
  onUpdateRunConfig,
  onRunSelectedFile,
  onRunPytest,
  onStartRun,
  onCancelRun,
  onToggleRightPanel,
}: CodeEditorPanelProps) {
  const [isRunConfigOpen, setIsRunConfigOpen] = useState(false);
  const [isPromptOpen, setIsPromptOpen] = useState(false);
  const [isNewTabInputOpen, setIsNewTabInputOpen] = useState(false);
  const [newTabPath, setNewTabPath] = useState("");
  const [newTabError, setNewTabError] = useState<string | null>(null);

  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") {
        if (filePath) {
          event.preventDefault();
          void onSaveFile();
        }
      } else if (event.key === "Escape") {
        setIsRunConfigOpen(false);
        setIsPromptOpen(false);
        setIsNewTabInputOpen(false);
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [filePath, onSaveFile]);

  const handleEditorMount: OnMount = (editor, monaco) => {
    editor.addCommand(monaco.KeyMod.CtrlCmd | monaco.KeyCode.KeyS, () => {
      if (filePath) {
        void onSaveFile();
      }
    });
  };

  const handleCreateTabSubmit = async (event: FormEvent) => {
    event.preventDefault();
    const trimmed = newTabPath.trim();
    if (!trimmed) {
      setNewTabError("Enter a file name.");
      return;
    }
    setNewTabError(null);
    try {
      await onCreateFile(trimmed);
      setNewTabPath("");
      setIsNewTabInputOpen(false);
    } catch (err) {
      setNewTabError(err instanceof Error ? err.message : "Failed to create file");
    }
  };

  const monacoLanguage = mapMonacoLanguage(filePath, language);
  const canRunFile = Boolean(filePath && filePath.endsWith(".py"));
  const hasCustomRunConfig =
    Boolean(runConfig.argsText.trim()) ||
    Boolean(runConfig.stdinData) ||
    runConfig.envVars.some((entry) => entry.key.trim().length > 0);
  const hasActiveAgentRun = Boolean(activeRun && isRunActive(activeRun.status));
  const isWebModeActive =
    runConfig.mode === "web" ||
    webServerStatus?.status === "running" ||
    webServerStatus?.status === "starting" ||
    webServerStatus?.status === "error";
  const isWebRunning = webServerStatus?.status === "running";
  const isWebBusy = webServerAction !== null;

  return (
    <section className="flex min-h-0 flex-1 flex-col rounded-xl border border-[#222736] bg-[#121620]">
      {/* Multi-tab Bar + Execution Action Toolbar */}
      <div className="relative flex flex-wrap items-center justify-between gap-2 border-b border-[#222736] bg-[#141926] px-2.5 py-1.5 rounded-t-xl">
        {/* Left: Multi-file Tabs */}
        <div className="flex min-w-0 flex-1 items-center gap-1 overflow-x-auto pr-2">
          {openTabs.map((tabPath) => {
            const tabName = tabPath.split("/").pop() ?? tabPath;
            const isActive = tabPath === filePath;
            const isTabDirty = dirtyPathSet.has(tabPath);

            return (
              <div
                key={tabPath}
                className={`group flex shrink-0 items-center gap-1.5 rounded-lg border px-2.5 py-1 text-xs transition ${
                  isActive
                    ? "border-[#2f3959] bg-[#1d2336] text-white"
                    : "border-transparent bg-transparent text-slate-400 hover:bg-[#191f2f] hover:text-slate-200"
                }`}
              >
                <button
                  type="button"
                  onClick={() => onSelectTab(tabPath)}
                  title={tabPath}
                  className="flex items-center gap-1.5 text-left"
                >
                  <TabIcon name={tabName} />
                  <span className="max-w-32 truncate font-medium">{tabName}</span>
                  {isTabDirty && (
                    <span
                      className="h-1.5 w-1.5 rounded-full bg-amber-400"
                      title="Unsaved edits"
                    />
                  )}
                </button>
                <button
                  type="button"
                  onClick={(e) => {
                    e.stopPropagation();
                    onCloseTab(tabPath);
                  }}
                  aria-label={`Close ${tabName}`}
                  className={`rounded px-0.5 text-xs leading-none transition ${
                    isActive
                      ? "text-slate-400 hover:text-white"
                      : "text-slate-500 opacity-70 hover:text-white group-hover:opacity-100"
                  }`}
                >
                  ×
                </button>
              </div>
            );
          })}

          {isNewTabInputOpen ? (
            <form onSubmit={handleCreateTabSubmit} className="flex items-center gap-1">
              <input
                type="text"
                value={newTabPath}
                onChange={(e) => setNewTabPath(e.target.value)}
                placeholder="new_file.py"
                aria-label="New file path"
                className="w-28 rounded border border-indigo-500/60 bg-[#0d111a] px-2 py-0.5 font-mono text-[11px] text-slate-100 focus:outline-none"
                autoFocus
              />
              <button
                type="submit"
                className="rounded bg-indigo-600 px-1.5 py-0.5 text-[10px] font-medium text-white"
              >
                Add
              </button>
              <button
                type="button"
                onClick={() => {
                  setIsNewTabInputOpen(false);
                  setNewTabError(null);
                }}
                className="text-xs text-slate-400 hover:text-white"
              >
                ×
              </button>
            </form>
          ) : (
            <button
              type="button"
              onClick={() => {
                setIsNewTabInputOpen(true);
                setNewTabError(null);
              }}
              title="Create new file tab"
              aria-label="Create new file tab"
              className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md text-slate-400 transition hover:bg-[#1d2336] hover:text-white"
            >
              +
            </button>
          )}
        </div>

        {/* Right: Save Status + Run File / Config + Run Tests + Build & Run + Panel Toggle */}
        <div className="relative flex shrink-0 flex-wrap items-center gap-2">
          {/* Save indicator */}
          {filePath && (
            <div className="hidden items-center gap-1.5 text-[11px] xl:flex">
              {isDirty ? (
                <>
                  <span className="h-1.5 w-1.5 rounded-full bg-amber-400" />
                  <button
                    type="button"
                    onClick={() => void onSaveFile()}
                    disabled={isSaving}
                    className="font-medium text-amber-300 hover:text-amber-200"
                  >
                    {isSaving ? "Saving..." : "Save changes"}
                  </button>
                  <button
                    type="button"
                    onClick={onDiscardChanges}
                    className="text-slate-500 hover:text-slate-300"
                  >
                    Discard
                  </button>
                </>
              ) : (
                <>
                  <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" />
                  <span className="text-emerald-300/90">
                    {saveMessage ? "Saved" : "All changes saved"}
                  </span>
                </>
              )}
            </div>
          )}

          {/* Compact save button for narrower viewports when dirty */}
          {filePath && isDirty && (
            <button
              type="button"
              onClick={() => void onSaveFile()}
              disabled={isSaving}
              className="rounded-md bg-emerald-600/90 px-2 py-1 text-[11px] font-medium text-white hover:bg-emerald-500 xl:hidden"
            >
              {isSaving ? "Saving..." : "Save"}
            </button>
          )}

          {/* Split Run File + Run Configuration Trigger */}
          <div className="relative flex items-center">
            <div className="inline-flex items-stretch overflow-hidden rounded-lg border border-[#2d364f] bg-[#1c2233]">
              <button
                type="button"
                onClick={() => void onRunSelectedFile()}
                disabled={!canRunFile || isRunningSandbox}
                title={
                  canRunFile
                    ? `Execute ${filePath} inside isolated Docker sandbox`
                    : "Select a Python (.py) file to run"
                }
                className="flex items-center gap-1.5 px-2.5 py-1 text-xs font-medium text-slate-100 transition hover:bg-[#252d44] disabled:cursor-not-allowed disabled:opacity-45"
              >
                <span className="font-mono text-[11px] text-slate-300">&gt;_</span>
                <span>{isRunningSandbox ? "Running..." : "Run File"}</span>
                {hasCustomRunConfig && (
                  <span
                    className="h-1.5 w-1.5 rounded-full bg-indigo-400"
                    title="Custom arguments, stdin, or env vars active"
                  />
                )}
              </button>
              <button
                type="button"
                onClick={() => {
                  setIsPromptOpen(false);
                  setIsRunConfigOpen((prev) => !prev);
                }}
                aria-label="Run Configuration"
                aria-expanded={isRunConfigOpen}
                title="Configure arguments, stdin, and environment variables"
                className="border-l border-[#2d364f] px-1.5 py-1 text-[10px] text-slate-300 transition hover:bg-[#252d44] hover:text-white"
              >
                ▾
              </button>
            </div>

            <RunConfigPopover
              isOpen={isRunConfigOpen}
              config={runConfig}
              runtime={runtime}
              supportedRuntimes={supportedRuntimes}
              filePath={filePath}
              isRunningSandbox={isRunningSandbox}
              onClose={() => setIsRunConfigOpen(false)}
              onUpdateConfig={onUpdateRunConfig}
              onRunWithConfig={onRunSelectedFile}
            />
          </div>

          {/* Web Server Controls (when in web mode or server active) */}
          {isWebModeActive && onStartWebServer && onStopWebServer && onRestartWebServer && (
            <div className="inline-flex items-center gap-1 rounded-lg border border-[#2d364f] bg-[#161b29] p-0.5">
              <button
                type="button"
                onClick={() => void onStartWebServer()}
                disabled={isWebBusy || isWebRunning || !canStartWebServer}
                title="Start web server container"
                className="rounded-md px-2 py-0.5 text-[11px] font-medium text-emerald-300 transition hover:bg-emerald-500/15 disabled:cursor-not-allowed disabled:opacity-40"
              >
                {webServerAction === "starting" ? "Starting..." : "Start"}
              </button>
              <button
                type="button"
                onClick={() => void onStopWebServer()}
                disabled={isWebBusy || (!isWebRunning && webServerStatus?.status !== "starting")}
                title="Stop web server container"
                className="rounded-md px-2 py-0.5 text-[11px] font-medium text-rose-300 transition hover:bg-rose-500/15 disabled:cursor-not-allowed disabled:opacity-40"
              >
                {webServerAction === "stopping" ? "Stopping..." : "Stop"}
              </button>
              <button
                type="button"
                onClick={() => void onRestartWebServer()}
                disabled={isWebBusy || (!isWebRunning && !canStartWebServer)}
                title="Restart web server container"
                className="rounded-md px-2 py-0.5 text-[11px] font-medium text-amber-300 transition hover:bg-amber-500/15 disabled:cursor-not-allowed disabled:opacity-40"
              >
                {webServerAction === "restarting" ? "Restarting..." : "Restart"}
              </button>
            </div>
          )}

          {/* Run Tests */}
          <button
            type="button"
            onClick={() => void onRunPytest()}
            disabled={isRunningSandbox}
            title="Run pytest test suite inside isolated Docker container"
            className="flex items-center gap-1.5 rounded-lg border border-[#2d364f] bg-[#1c2233] px-2.5 py-1 text-xs font-medium text-slate-100 transition hover:bg-[#252d44] disabled:cursor-not-allowed disabled:opacity-45"
          >
            <svg
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              className="h-3.5 w-3.5 text-slate-300"
              aria-hidden="true"
            >
              <path d="M9 3h6" />
              <path d="M10 3v5l-5.2 9.1A2 2 0 0 0 6.5 20h11a2 2 0 0 0 1.7-2.9L14 8V3" />
            </svg>
            <span>Run Tests</span>
          </button>

          {/* Build & Run ▶ (Opens Agent Prompt Popover) */}
          <div className="relative">
            <button
              type="button"
              onClick={() => {
                setIsRunConfigOpen(false);
                setIsPromptOpen((prev) => !prev);
              }}
              aria-expanded={isPromptOpen}
              className={`flex items-center gap-1.5 rounded-lg px-3 py-1 text-xs font-medium text-white shadow-sm transition ${
                hasActiveAgentRun
                  ? "bg-emerald-600 hover:bg-emerald-500"
                  : "bg-indigo-600 hover:bg-indigo-500"
              }`}
            >
              <span>{hasActiveAgentRun ? "Agent Active" : "Build & Run"}</span>
              <span className="text-[10px]">{hasActiveAgentRun ? "●" : "▶"}</span>
            </button>

            <AgentPromptPopover
              isOpen={isPromptOpen}
              activeRun={activeRun}
              isStarting={isStartingRun}
              startError={startRunError}
              cancellingRunId={cancellingRunId}
              onClose={() => setIsPromptOpen(false)}
              onStartRun={onStartRun}
              onCancelRun={onCancelRun}
            />
          </div>

          {/* Toggle Agent Activity Panel */}
          {onToggleRightPanel && (
            <button
              type="button"
              onClick={onToggleRightPanel}
              title={
                isRightPanelCollapsed
                  ? "Show Agent Activity panel"
                  : "Hide Agent Activity panel"
              }
              aria-label="Toggle Agent Activity panel"
              className="flex h-7 w-7 items-center justify-center rounded-lg border border-[#262d40] bg-[#161b29] text-slate-300 transition hover:bg-[#1e2538] hover:text-white"
            >
              <svg
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                className="h-3.5 w-3.5"
                aria-hidden="true"
              >
                <rect x="3" y="3" width="18" height="18" rx="2" />
                <line x1="15" y1="3" x2="15" y2="21" />
              </svg>
            </button>
          )}
        </div>
      </div>

      {/* Inline Warnings */}
      {newTabError && (
        <div className="border-b border-rose-500/30 bg-rose-500/10 px-3 py-1 text-xs text-rose-300">
          {newTabError}
        </div>
      )}

      {diskUpdatedWhileDirty && filePath && (
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-amber-500/30 bg-amber-500/10 px-3 py-1.5 text-xs text-amber-200">
          <span>
            <strong className="font-semibold">{filePath}</strong> was updated on disk while you have unsaved edits.
          </span>
          <button
            type="button"
            onClick={() => void onReloadFromServer()}
            className="rounded border border-amber-400/40 bg-amber-500/20 px-2 py-0.5 text-[11px] font-medium text-amber-100 hover:bg-amber-500/30"
          >
            Reload from Server
          </button>
        </div>
      )}

      {error && (
        <div className="border-b border-rose-500/30 bg-rose-500/10 px-3 py-1.5 text-xs text-rose-300">
          {error}
        </div>
      )}

      {/* Monaco Editor Canvas */}
      <div className="relative min-h-0 flex-1 overflow-hidden rounded-b-xl bg-[#0d111a]">
        {!filePath ? (
          <div className="flex h-full items-center justify-center p-6 text-center">
            <div className="max-w-sm">
              <p className="text-sm font-medium text-slate-300">
                No file selected
              </p>
              <p className="mt-1.5 text-xs text-slate-500">
                Choose a file from Explorer, click + to create a tab, or click Build &amp; Run to generate a project with AI.
              </p>
            </div>
          </div>
        ) : isLoadingFile ? (
          <div className="flex h-full items-center justify-center text-xs text-slate-400">
            Loading {filePath}...
          </div>
        ) : (
          <Editor
            height="100%"
            path={filePath}
            language={monacoLanguage}
            value={content}
            theme="vs-dark"
            onMount={handleEditorMount}
            onChange={(value) => onChangeContent(value ?? "")}
            options={{
              minimap: { enabled: false },
              fontSize: 13,
              lineHeight: 20,
              tabSize: 4,
              insertSpaces: true,
              automaticLayout: true,
              scrollBeyondLastLine: false,
              wordWrap: "on",
              padding: { top: 12, bottom: 12 },
            }}
          />
        )}
      </div>
    </section>
  );
}
