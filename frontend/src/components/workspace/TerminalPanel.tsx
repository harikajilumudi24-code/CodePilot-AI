import { useEffect, useMemo, useState } from "react";
import type { ExecutionLog, WebServerStatus } from "../../types/api";
import { sortExecutionLogs } from "../../utils/runUtils";

interface TerminalPanelProps {
  logs: ExecutionLog[];
  isLoading: boolean;
  error: string | null;
  webServerStatus?: WebServerStatus | null;
  onRefreshWebLogs?: () => Promise<void>;
}

export function TerminalPanel({
  logs,
  isLoading,
  error,
  webServerStatus = null,
  onRefreshWebLogs,
}: TerminalPanelProps) {
  const orderedLogs = useMemo(() => sortExecutionLogs(logs), [logs]);

  const [selectedLogId, setSelectedLogId] = useState<string | null>(null);
  const latestLogId = orderedLogs.length > 0 ? orderedLogs[orderedLogs.length - 1].id : null;

  useEffect(() => {
    setSelectedLogId(latestLogId);
  }, [latestLogId]);

  if (error) {
    return (
      <div className="p-3 text-xs text-rose-300">
        Terminal load error: {error}
      </div>
    );
  }

  if (isLoading && orderedLogs.length === 0) {
    return (
      <div className="p-4 text-xs text-slate-400">
        Loading sandbox execution logs...
      </div>
    );
  }

  if (orderedLogs.length === 0) {
    return (
      <div className="flex h-full items-center justify-center p-4 text-center text-xs text-slate-500">
        No execution output yet. Start an agent run or click Run File / Run Pytest to execute inside Docker.
      </div>
    );
  }

  const activeLog =
    orderedLogs.find((item) => item.id === selectedLogId) ??
    orderedLogs[orderedLogs.length - 1];

  const isSuccess = activeLog.exit_code === 0 && !activeLog.timed_out;

  return (
    <div className="flex h-full min-h-0 flex-col">
      {/* Execution selector & status metadata */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 bg-slate-950/60 px-3 py-1.5 text-xs">
        <div className="flex flex-wrap items-center gap-2">
          <select
            value={activeLog.id}
            onChange={(e) => setSelectedLogId(e.target.value)}
            className="max-w-xs rounded border border-slate-700 bg-slate-900 px-2 py-0.5 font-mono text-[11px] text-slate-200 focus:border-indigo-500 focus:outline-none"
          >
            {orderedLogs.map((log, index) => (
              <option key={log.id} value={log.id}>
                #{index + 1} [{log.execution_type}] {log.command}
              </option>
            ))}
          </select>

          <span
            className={`rounded border px-1.5 py-0.5 font-mono text-[10px] font-medium ${
              activeLog.timed_out
                ? "border-amber-500/40 bg-amber-500/15 text-amber-300"
                : isSuccess
                  ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-300"
                  : "border-rose-500/40 bg-rose-500/15 text-rose-300"
            }`}
          >
            {activeLog.timed_out
              ? "TIMED OUT"
              : `exit code: ${activeLog.exit_code ?? "null"}`}
          </span>

          <span className="font-mono text-[11px] text-slate-400">
            {activeLog.duration_ms} ms
          </span>
        </div>

        <span className="font-mono text-[10px] text-slate-500">
          {new Date(activeLog.created_at).toLocaleTimeString()} · iter {activeLog.iteration}
        </span>
      </div>

      {/* Live web server banner when running */}
      {webServerStatus?.status === "running" && webServerStatus.preview_url && (
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-emerald-500/30 bg-emerald-500/10 px-3 py-1.5 text-xs text-emerald-200">
          <span>
            Web server running at{" "}
            <a
              href={webServerStatus.preview_url}
              target="_blank"
              rel="noopener noreferrer"
              className="font-mono underline hover:text-white"
            >
              {webServerStatus.preview_url}
            </a>
          </span>
          {onRefreshWebLogs && (
            <button
              type="button"
              onClick={() => void onRefreshWebLogs()}
              className="rounded border border-emerald-500/40 bg-emerald-500/15 px-2 py-0.5 text-[10px] font-medium text-emerald-100 hover:bg-emerald-500/25"
            >
              Refresh Server Logs
            </button>
          )}
        </div>
      )}

      {/* Timeout / failure alert banner */}
      {activeLog.timed_out ? (
        <div className="border-b border-amber-500/30 bg-amber-500/10 px-3 py-1.5 text-xs text-amber-200">
          {activeLog.command.startsWith("pip install")
            ? "Dependency installation timed out inside the Docker sandbox and was terminated."
            : "Sandbox execution exceeded its timeout limit and the container was terminated."}
        </div>
      ) : !isSuccess ? (
        <div className="border-b border-rose-500/30 bg-rose-500/10 px-3 py-1.5 text-xs text-rose-200">
          {activeLog.command.startsWith("pip install")
            ? `Dependency installation failed with exit code ${activeLog.exit_code ?? "unknown"}. Check requirements.txt below.`
            : `Execution failed with exit code ${activeLog.exit_code ?? "unknown"}.`}
        </div>
      ) : null}

      {/* Stdout & Stderr */}
      <div className="flex-1 overflow-y-auto bg-[#0d111a] p-3 font-mono text-xs leading-relaxed">
        <div className="mb-2 flex items-center gap-2 text-xs text-slate-300">
          <span className="text-slate-500">$</span>
          <span>{activeLog.command}</span>
        </div>

        {activeLog.stdout && (
          <div className="mb-3">
            <pre className="whitespace-pre-wrap break-words text-emerald-300">
              {activeLog.stdout}
            </pre>
          </div>
        )}

        {activeLog.stderr && (
          <div className="mb-3">
            <div className="mb-1 text-[10px] font-semibold uppercase tracking-wider text-rose-400">
              stderr
            </div>
            <pre className="whitespace-pre-wrap break-words text-rose-300">
              {activeLog.stderr}
            </pre>
          </div>
        )}

        {!activeLog.stdout && !activeLog.stderr && (
          <div className="mb-2 text-[11px] text-slate-500">(No output emitted)</div>
        )}

        <div className="flex items-center gap-1.5 text-xs text-slate-500">
          <span>$</span>
          <span className="inline-block h-3.5 w-2 border border-slate-500/70 bg-slate-400/20" />
        </div>
      </div>
    </div>
  );
}
