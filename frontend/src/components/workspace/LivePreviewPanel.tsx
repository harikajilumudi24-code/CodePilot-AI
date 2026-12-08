import { useState } from "react";
import type {
  ProjectFileSnapshot,
  WebServerStatus,
  WorkspaceFileSummary,
} from "../../types/api";

type PreviewRightTab = "preview" | "files";

interface LivePreviewPanelProps {
  htmlFiles: WorkspaceFileSummary[];
  selectedPreviewPath: string | null;
  previewSrcDoc: string | null;
  previewSourceLabel: string | null;
  isLoadingPreview: boolean;
  previewError: string | null;
  runFiles: ProjectFileSnapshot[];
  workspaceFiles: WorkspaceFileSummary[];
  webServerStatus?: WebServerStatus | null;
  webServerAction?: "starting" | "stopping" | "restarting" | null;
  webPreviewReloadKey?: number;
  canStartWebServer?: boolean;
  onStartWebServer?: () => Promise<void>;
  onStopWebServer?: () => Promise<void>;
  onRestartWebServer?: () => Promise<void>;
  onRefreshPreview: (explicitPath?: string | null) => Promise<void>;
  onSelectPreviewPath: (path: string) => Promise<void>;
  onOpenFileInEditor: (path: string) => void;
  onCollapse?: () => void;
}

export function LivePreviewPanel({
  htmlFiles,
  selectedPreviewPath,
  previewSrcDoc,
  previewSourceLabel,
  isLoadingPreview,
  previewError,
  runFiles,
  workspaceFiles,
  webServerStatus = null,
  webServerAction = null,
  webPreviewReloadKey = 0,
  canStartWebServer = false,
  onStartWebServer,
  onStopWebServer,
  onRestartWebServer,
  onRefreshPreview,
  onSelectPreviewPath,
  onOpenFileInEditor,
  onCollapse,
}: LivePreviewPanelProps) {
  const [activeTab, setActiveTab] = useState<PreviewRightTab>("preview");
  const [isExpandedModal, setIsExpandedModal] = useState(false);

  const isWebStarting =
    webServerStatus?.status === "starting" ||
    webServerAction === "starting" ||
    webServerAction === "restarting";
  const isWebRunning =
    webServerStatus?.status === "running" && Boolean(webServerStatus.preview_url);
  const isWebError = webServerStatus?.status === "error" && !isWebStarting;
  const isWebBusy = webServerAction !== null;
  const hasAnyPreviewContent = Boolean(isWebRunning || previewSrcDoc);
  const showWebControls = Boolean(
    onStartWebServer && onStopWebServer && onRestartWebServer,
  );

  const tabClass = (tab: PreviewRightTab) =>
    `flex items-center gap-1.5 border-b-2 px-3 py-2 text-xs font-medium transition ${
      activeTab === tab
        ? "border-indigo-500 text-white"
        : "border-transparent text-slate-400 hover:text-slate-200"
    }`;

  const renderServerBadge = () => {
    if (!webServerStatus && !webServerAction) {
      return null;
    }
    if (isWebStarting) {
      return (
        <span className="inline-flex items-center gap-1 rounded-full border border-indigo-500/40 bg-indigo-500/15 px-2 py-0.5 text-[10px] font-medium text-indigo-300">
          <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-indigo-400" />
          Starting
        </span>
      );
    }
    if (isWebRunning) {
      return (
        <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/40 bg-emerald-500/15 px-2 py-0.5 text-[10px] font-medium text-emerald-300">
          <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-emerald-400" />
          Running
        </span>
      );
    }
    if (isWebError) {
      return (
        <span className="inline-flex items-center gap-1 rounded-full border border-rose-500/40 bg-rose-500/15 px-2 py-0.5 text-[10px] font-medium text-rose-300">
          <span className="h-1.5 w-1.5 rounded-full bg-rose-400" />
          Error
        </span>
      );
    }
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-slate-700 bg-slate-800/70 px-2 py-0.5 text-[10px] font-medium text-slate-400">
        Stopped
      </span>
    );
  };

  const renderPreviewBody = (heightClass: string) => {
    if (isWebStarting) {
      return (
        <div className="flex h-full flex-col items-center justify-center p-6 text-center">
          <div className="h-5 w-5 animate-spin rounded-full border-2 border-indigo-400 border-t-transparent" />
          <p className="mt-3 text-xs font-medium text-slate-200">
            {webServerAction === "restarting"
              ? "Restarting web server..."
              : "Starting web server..."}
          </p>
          <p className="mt-1 max-w-xs text-[11px] text-slate-500">
            Waiting for the Docker container to pass HTTP readiness checks.
          </p>
        </div>
      );
    }

    if (isWebRunning && webServerStatus?.preview_url) {
      return (
        <iframe
          key={webPreviewReloadKey}
          title="Live Application Preview"
          sandbox="allow-scripts allow-forms allow-same-origin allow-popups allow-modals"
          src={webServerStatus.preview_url}
          className={`${heightClass} w-full rounded-b-xl border-0 bg-white`}
        />
      );
    }

    if (isWebError) {
      return (
        <div className="flex h-full flex-col items-center justify-center p-6 text-center">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl border border-rose-500/40 bg-rose-500/15 text-rose-300">
            !
          </div>
          <p className="mt-2.5 text-xs font-medium text-rose-200">
            Web server failed to start
          </p>
          {webServerStatus?.error_message && (
            <p className="mt-1.5 max-w-sm break-words font-mono text-[11px] text-rose-300/90">
              {webServerStatus.error_message}
            </p>
          )}
          <p className="mt-2 text-[11px] text-slate-400">
            Inspect the Terminal tab for full container stdout/stderr logs.
          </p>
          {onStartWebServer && canStartWebServer && (
            <button
              type="button"
              onClick={() => void onStartWebServer()}
              disabled={isWebBusy}
              className="mt-3 rounded-lg border border-indigo-500/40 bg-indigo-600/25 px-3 py-1 text-xs font-medium text-indigo-200 transition hover:bg-indigo-600/40 disabled:opacity-50"
            >
              Retry Start
            </button>
          )}
        </div>
      );
    }

    if (previewError) {
      return (
        <div className="p-4 text-xs text-rose-300">
          Preview error: {previewError}
        </div>
      );
    }

    if (isLoadingPreview) {
      return (
        <div className="flex h-full items-center justify-center text-xs text-slate-400">
          Loading preview assets...
        </div>
      );
    }

    if (!previewSrcDoc) {
      return (
        <div className="flex h-full flex-col items-center justify-center p-6 text-center">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl border border-[#2a334d] bg-[#181f30] text-indigo-300">
            <svg
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.9"
              className="h-4 w-4"
              aria-hidden="true"
            >
              <rect x="3" y="4" width="18" height="16" rx="2" />
              <line x1="3" y1="9" x2="21" y2="9" />
            </svg>
          </div>
          <p className="mt-2.5 text-xs font-medium text-slate-200">
            No HTML preview detected
          </p>
          <p className="mt-1 max-w-xs text-[11px] leading-relaxed text-slate-500">
            CLI output appears in the Terminal tab. Add an{" "}
            <code className="text-slate-300">.html</code> file, output HTML, or
            click Start to launch a web server preview here.
          </p>
        </div>
      );
    }

    return (
      <iframe
        title="Live Application Preview"
        sandbox="allow-scripts"
        srcDoc={previewSrcDoc}
        className={`${heightClass} w-full rounded-b-xl border-0 bg-white`}
      />
    );
  };

  return (
    <>
      <section className="flex h-full min-h-0 flex-col rounded-xl border border-[#222736] bg-[#121620]">
        {/* Header Tabs + Controls */}
        <div className="flex flex-wrap items-center justify-between gap-1 border-b border-[#222736] bg-[#141926] px-2 rounded-t-xl">
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={() => setActiveTab("preview")}
              className={tabClass("preview")}
            >
              <svg
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                className="h-3.5 w-3.5 text-indigo-400"
                aria-hidden="true"
              >
                <rect x="2" y="3" width="20" height="14" rx="2" />
                <line x1="8" y1="21" x2="16" y2="21" />
                <line x1="12" y1="17" x2="12" y2="21" />
              </svg>
              <span>Preview</span>
            </button>

            <button
              type="button"
              onClick={() => setActiveTab("files")}
              className={tabClass("files")}
            >
              <span>Files</span>
              {(runFiles.length > 0 || workspaceFiles.length > 0) && (
                <span className="rounded bg-[#1e2538] px-1.5 py-0.5 font-mono text-[10px] text-slate-300">
                  {runFiles.length > 0 ? runFiles.length : workspaceFiles.length}
                </span>
              )}
            </button>

            {activeTab === "preview" && renderServerBadge()}
          </div>

          <div className="flex flex-wrap items-center gap-1 pr-1">
            {activeTab === "preview" && showWebControls && (
              <div className="flex items-center gap-0.5 rounded-md border border-[#262f47] bg-[#0f1420] p-0.5">
                <button
                  type="button"
                  onClick={() => void onStartWebServer?.()}
                  disabled={
                    isWebBusy || isWebRunning || isWebStarting || !canStartWebServer
                  }
                  title="Start web server"
                  aria-label="Start web server"
                  className="rounded px-1.5 py-0.5 text-[10px] font-medium text-emerald-300 transition hover:bg-emerald-500/15 disabled:cursor-not-allowed disabled:opacity-40"
                >
                  Start
                </button>
                <button
                  type="button"
                  onClick={() => void onStopWebServer?.()}
                  disabled={isWebBusy || (!isWebRunning && !isWebStarting)}
                  title="Stop web server"
                  aria-label="Stop web server"
                  className="rounded px-1.5 py-0.5 text-[10px] font-medium text-rose-300 transition hover:bg-rose-500/15 disabled:cursor-not-allowed disabled:opacity-40"
                >
                  Stop
                </button>
                <button
                  type="button"
                  onClick={() => void onRestartWebServer?.()}
                  disabled={isWebBusy || (!isWebRunning && !canStartWebServer)}
                  title="Restart web server"
                  aria-label="Restart web server"
                  className="rounded px-1.5 py-0.5 text-[10px] font-medium text-amber-300 transition hover:bg-amber-500/15 disabled:cursor-not-allowed disabled:opacity-40"
                >
                  Restart
                </button>
              </div>
            )}

            {activeTab === "preview" && !isWebRunning && htmlFiles.length > 0 && (
              <select
                value={selectedPreviewPath ?? htmlFiles[0]?.path ?? ""}
                onChange={(e) => void onSelectPreviewPath(e.target.value)}
                aria-label="Select HTML preview entrypoint"
                className="max-w-28 rounded border border-[#283047] bg-[#0d111a] px-1.5 py-0.5 font-mono text-[10px] text-slate-300 focus:border-indigo-500 focus:outline-none"
              >
                {htmlFiles.map((file) => (
                  <option key={file.path} value={file.path}>
                    {file.path}
                  </option>
                ))}
              </select>
            )}

            {activeTab === "preview" && (
              <>
                <button
                  type="button"
                  onClick={() => void onRefreshPreview()}
                  title="Refresh live preview"
                  aria-label="Refresh live preview"
                  className="rounded p-1 text-slate-400 transition hover:bg-[#1e2538] hover:text-white"
                >
                  <svg
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="2"
                    className="h-3.5 w-3.5"
                    aria-hidden="true"
                  >
                    <polyline points="23 4 23 10 17 10" />
                    <path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10" />
                  </svg>
                </button>
                {hasAnyPreviewContent && (
                  <button
                    type="button"
                    onClick={() => setIsExpandedModal(true)}
                    title="Expand preview"
                    aria-label="Expand preview"
                    className="rounded p-1 text-slate-400 transition hover:bg-[#1e2538] hover:text-white"
                  >
                    <svg
                      viewBox="0 0 24 24"
                      fill="none"
                      stroke="currentColor"
                      strokeWidth="2"
                      className="h-3.5 w-3.5"
                      aria-hidden="true"
                    >
                      <polyline points="15 3 21 3 21 9" />
                      <polyline points="9 21 3 21 3 15" />
                      <line x1="21" y1="3" x2="14" y2="10" />
                      <line x1="3" y1="21" x2="10" y2="14" />
                    </svg>
                  </button>
                )}
              </>
            )}

            {onCollapse && (
              <button
                type="button"
                onClick={onCollapse}
                title="Collapse Preview panel"
                aria-label="Collapse Preview panel"
                className="rounded px-1.5 py-0.5 text-xs text-slate-400 hover:bg-[#1e2538] hover:text-white"
              >
                ×
              </button>
            )}
          </div>
        </div>

        {/* Body */}
        <div className="min-h-0 flex-1 overflow-hidden bg-[#0d111a] rounded-b-xl">
          {activeTab === "preview" ? (
            <div className="flex h-full flex-col">
              {isWebRunning && webServerStatus?.preview_url ? (
                <div className="flex items-center justify-between gap-2 border-b border-[#1c2233] bg-[#0f1420] px-3 py-1 font-mono text-[10px] text-slate-300">
                  <span className="truncate">{webServerStatus.preview_url}</span>
                  <a
                    href={webServerStatus.preview_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="shrink-0 text-indigo-300 hover:text-indigo-200 hover:underline"
                  >
                    Open ↗
                  </a>
                </div>
              ) : (
                previewSourceLabel &&
                !isWebError &&
                !isWebStarting && (
                  <div className="flex items-center justify-between border-b border-[#1c2233] bg-[#0f1420] px-3 py-1 font-mono text-[10px] text-slate-400">
                    <span className="truncate">{previewSourceLabel}</span>
                    <span className="text-emerald-400">Sandboxed</span>
                  </div>
                )
              )}
              <div className="min-h-0 flex-1">{renderPreviewBody("h-full")}</div>
            </div>
          ) : (
            <div className="h-full overflow-y-auto p-2.5">
              {runFiles.length > 0 ? (
                <div className="space-y-1.5">
                  <p className="px-1 text-[10px] font-semibold uppercase tracking-wider text-slate-500">
                    Run Snapshots ({runFiles.length})
                  </p>
                  {runFiles.map((snap) => (
                    <button
                      key={snap.id}
                      type="button"
                      onClick={() => onOpenFileInEditor(snap.file_path)}
                      className="flex w-full items-center justify-between gap-2 rounded-lg border border-[#22283a] bg-[#121620] px-2.5 py-1.5 text-left transition hover:border-indigo-500/40"
                    >
                      <span className="truncate font-mono text-[11px] text-slate-200">
                        {snap.file_path}
                      </span>
                      <span className="shrink-0 font-mono text-[10px] text-slate-400">
                        v{snap.version} · {snap.created_by}
                      </span>
                    </button>
                  ))}
                </div>
              ) : workspaceFiles.length > 0 ? (
                <div className="space-y-1.5">
                  <p className="px-1 text-[10px] font-semibold uppercase tracking-wider text-slate-500">
                    Workspace Files ({workspaceFiles.length})
                  </p>
                  {workspaceFiles.map((file) => (
                    <button
                      key={file.path}
                      type="button"
                      onClick={() => onOpenFileInEditor(file.path)}
                      className="flex w-full items-center justify-between gap-2 rounded-lg border border-[#22283a] bg-[#121620] px-2.5 py-1.5 text-left transition hover:border-indigo-500/40"
                    >
                      <span className="truncate font-mono text-[11px] text-slate-200">
                        {file.path}
                      </span>
                      <span className="shrink-0 font-mono text-[10px] text-slate-400">
                        {file.size_bytes} B
                      </span>
                    </button>
                  ))}
                </div>
              ) : (
                <div className="flex h-full items-center justify-center text-xs text-slate-500">
                  No files generated or saved yet.
                </div>
              )}
            </div>
          )}
        </div>
      </section>

      {/* Expanded Preview Modal */}
      {isExpandedModal && hasAnyPreviewContent && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm"
          role="dialog"
          aria-modal="true"
          aria-label="Expanded Live Preview"
        >
          <div className="flex h-[85vh] w-full max-w-5xl flex-col rounded-xl border border-[#2c344d] bg-[#121620] shadow-2xl">
            <div className="flex items-center justify-between border-b border-[#222736] px-4 py-2.5">
              <div className="flex items-center gap-2">
                <span className="text-xs font-semibold text-slate-100">
                  Live Application Preview
                </span>
                {isWebRunning && webServerStatus?.preview_url ? (
                  <a
                    href={webServerStatus.preview_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="rounded bg-[#1b2235] px-2 py-0.5 font-mono text-[11px] text-indigo-300 hover:underline"
                  >
                    {webServerStatus.preview_url} ↗
                  </a>
                ) : (
                  previewSourceLabel && (
                    <span className="rounded bg-[#1b2235] px-2 py-0.5 font-mono text-[11px] text-slate-300">
                      {previewSourceLabel}
                    </span>
                  )
                )}
              </div>
              <button
                type="button"
                onClick={() => setIsExpandedModal(false)}
                className="rounded-lg border border-[#2a324a] bg-[#1a2030] px-3 py-1 text-xs text-slate-200 hover:text-white"
              >
                Close
              </button>
            </div>
            <div className="min-h-0 flex-1 overflow-hidden">
              {renderPreviewBody("h-full")}
            </div>
          </div>
        </div>
      )}
    </>
  );
}
