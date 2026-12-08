import { useState } from "react";
import {
  isRunActive,
  type AgentRun,
  type ExecutionLog,
  type RunStatus,
} from "../../types/api";
import { sortExecutionLogs } from "../../utils/runUtils";

interface RunHistoryPanelProps {
  runs: AgentRun[];
  executionLogs?: ExecutionLog[];
  selectedRunId: string | null;
  isLoading: boolean;
  error: string | null;
  cancellingRunId: string | null;
  onSelectRun: (runId: string) => void;
  onCancelRun: (runId: string) => void;
  onRefresh: () => void;
}

export function getRunStatusBadgeClass(status: RunStatus): string {
  switch (status) {
    case "completed":
      return "border-emerald-500/30 bg-emerald-500/15 text-emerald-300";
    case "completed_with_failures":
      return "border-amber-500/30 bg-amber-500/15 text-amber-300";
    case "failed":
      return "border-rose-500/30 bg-rose-500/15 text-rose-300";
    case "cancelled":
      return "border-slate-600 bg-slate-800 text-slate-400";
    default:
      return "border-indigo-500/30 bg-indigo-500/15 text-indigo-300";
  }
}

export function RunHistoryPanel({
  runs,
  executionLogs = [],
  selectedRunId,
  isLoading,
  error,
  cancellingRunId,
  onSelectRun,
  onCancelRun,
  onRefresh,
}: RunHistoryPanelProps) {
  const [viewMode, setViewMode] = useState<"executions" | "runs">(
    executionLogs.length > 0 ? "executions" : "runs",
  );

  const orderedLogs = sortExecutionLogs(executionLogs).slice().reverse();

  return (
    <div className="flex min-h-0 flex-1 flex-col bg-[#0d111a]">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#1e2433] bg-[#111521] px-3 py-1.5">
        <div className="flex items-center gap-1.5">
          <button
            type="button"
            onClick={() => setViewMode("executions")}
            className={`rounded-md px-2.5 py-1 text-[11px] font-medium transition ${
              viewMode === "executions"
                ? "bg-[#1e2538] text-white"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            Executions ({orderedLogs.length})
          </button>
          <button
            type="button"
            onClick={() => setViewMode("runs")}
            className={`rounded-md px-2.5 py-1 text-[11px] font-medium transition ${
              viewMode === "runs"
                ? "bg-[#1e2538] text-white"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            Agent Runs ({runs.length})
          </button>
        </div>

        <button
          type="button"
          onClick={onRefresh}
          disabled={isLoading}
          className="rounded px-2 py-0.5 text-[11px] text-slate-400 transition hover:bg-[#1e2538] hover:text-slate-200 disabled:opacity-50"
        >
          Sync
        </button>
      </div>

      {error && (
        <div className="m-2 rounded border border-rose-500/30 bg-rose-500/10 px-2.5 py-1.5 text-[11px] text-rose-300">
          {error}
        </div>
      )}

      <div className="flex-1 overflow-y-auto p-2">
        {viewMode === "executions" ? (
          orderedLogs.length === 0 ? (
            <div className="flex h-full items-center justify-center p-4 text-center text-xs text-slate-500">
              No sandbox execution logs recorded yet. Run a file or pytest to record execution telemetry.
            </div>
          ) : (
            <div className="space-y-1.5">
              {orderedLogs.map((log) => {
                const ok = log.exit_code === 0 && !log.timed_out;
                return (
                  <div
                    key={log.id}
                    className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[#1f2638] bg-[#121620] px-3 py-2 text-xs"
                  >
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-2">
                        <span className="rounded bg-[#1a2030] px-1.5 py-0.5 font-mono text-[10px] text-indigo-300">
                          {log.execution_type}
                        </span>
                        <span className="truncate font-mono text-[11px] text-slate-200">
                          $ {log.command}
                        </span>
                      </div>
                      <p className="mt-1 font-mono text-[10px] text-slate-500">
                        {new Date(log.created_at).toLocaleString()} · {log.duration_ms} ms
                        {log.run_id ? ` · iter ${log.iteration}` : " · manual"}
                      </p>
                    </div>

                    <span
                      className={`shrink-0 rounded border px-2 py-0.5 font-mono text-[10px] font-medium ${
                        log.timed_out
                          ? "border-amber-500/40 bg-amber-500/15 text-amber-300"
                          : ok
                            ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-300"
                            : "border-rose-500/40 bg-rose-500/15 text-rose-300"
                      }`}
                    >
                      {log.timed_out
                        ? "TIMEOUT"
                        : `exit ${log.exit_code ?? "null"}`}
                    </span>
                  </div>
                );
              })}
            </div>
          )
        ) : isLoading && runs.length === 0 ? (
          <div className="px-3 py-6 text-center text-xs text-slate-500">
            Loading runs...
          </div>
        ) : runs.length === 0 ? (
          <div className="rounded-lg border border-dashed border-[#262e45] p-4 text-center">
            <p className="text-xs font-medium text-slate-300">No agent runs yet</p>
            <p className="mt-1 text-[11px] text-slate-500">
              Click Build &amp; Run to start an autonomous agent pipeline run.
            </p>
          </div>
        ) : (
          <ul className="space-y-1.5">
            {runs.map((run) => {
              const isSelected = run.id === selectedRunId;
              const active = isRunActive(run.status);
              const isCancelling = cancellingRunId === run.id;

              return (
                <li
                  key={run.id}
                  className={`rounded-lg border p-2.5 transition ${
                    isSelected
                      ? "border-indigo-500/50 bg-[#182036]"
                      : "border-[#1f2638] bg-[#121620] hover:border-[#2e3852]"
                  }`}
                >
                  <button
                    type="button"
                    onClick={() => onSelectRun(run.id)}
                    className="w-full text-left"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span
                        className={`inline-flex items-center gap-1 rounded border px-1.5 py-0.5 text-[10px] font-medium ${getRunStatusBadgeClass(
                          run.status,
                        )}`}
                      >
                        {active && (
                          <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-indigo-400" />
                        )}
                        {run.status}
                      </span>
                      <span className="font-mono text-[10px] text-slate-500">
                        {new Date(run.created_at).toLocaleTimeString()}
                      </span>
                    </div>

                    <p className="mt-1.5 line-clamp-2 text-xs text-slate-200">
                      {run.prompt}
                    </p>

                    <div className="mt-1.5 flex items-center justify-between text-[10px] text-slate-400">
                      <span>stage: {run.current_stage ?? "queued"}</span>
                      <span>
                        debug: {run.debug_iterations}/{run.max_debug_iterations}
                      </span>
                    </div>
                  </button>

                  {active && (
                    <div className="mt-2 flex justify-end border-t border-[#1e2433] pt-1.5">
                      <button
                        type="button"
                        disabled={isCancelling}
                        onClick={() => onCancelRun(run.id)}
                        className="rounded border border-rose-500/40 bg-rose-500/15 px-2 py-0.5 text-[10px] font-medium text-rose-300 transition hover:bg-rose-500/25 disabled:opacity-50"
                      >
                        {isCancelling ? "Cancelling..." : "Cancel Run"}
                      </button>
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </div>
    </div>
  );
}
