import { useState } from "react";
import {
  isRunActive,
  type AgentRunDetail,
  type TaskStatus,
} from "../../types/api";
import {
  computeRunProgress,
  derivePipelineStages,
  type StageVisualState,
} from "../../utils/runUtils";
import { getRunStatusBadgeClass } from "./RunHistoryPanel";

interface AgentActivityPanelProps {
  run: AgentRunDetail | null;
  isLoading: boolean;
  error: string | null;
  cancellingRunId?: string | null;
  onCancelRun?: (runId: string) => Promise<void>;
}

function getTaskBadgeClass(status: TaskStatus): string {
  switch (status) {
    case "completed":
      return "border-emerald-500/30 bg-emerald-500/15 text-emerald-300";
    case "in_progress":
      return "border-indigo-500/30 bg-indigo-500/15 text-indigo-300";
    case "failed":
      return "border-rose-500/30 bg-rose-500/15 text-rose-300";
    default:
      return "border-[#2a3247] bg-[#161b29] text-slate-400";
  }
}

function StageNodeCircle({ state }: { state: StageVisualState }) {
  if (state === "completed") {
    return (
      <span className="relative z-10 flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-emerald-500 text-slate-950 shadow-sm shadow-emerald-950/50">
        <svg
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="3"
          className="h-3 w-3"
          aria-hidden="true"
        >
          <polyline points="20 6 9 17 4 12" />
        </svg>
      </span>
    );
  }
  if (state === "active") {
    return (
      <span className="relative z-10 flex h-5 w-5 shrink-0 items-center justify-center rounded-full border-2 border-indigo-400 bg-[#121620] shadow-[0_0_10px_rgba(99,102,241,0.45)]">
        <span className="h-2 w-2 animate-pulse rounded-full bg-indigo-400" />
      </span>
    );
  }
  if (state === "failed") {
    return (
      <span className="relative z-10 flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-rose-500 text-white">
        <span className="text-[11px] font-bold leading-none">!</span>
      </span>
    );
  }
  return (
    <span className="relative z-10 flex h-5 w-5 shrink-0 items-center justify-center rounded-full border-2 border-[#394563] bg-[#121620]" />
  );
}

export function AgentActivityPanel({
  run,
  isLoading,
  error,
  cancellingRunId,
  onCancelRun,
}: AgentActivityPanelProps) {
  const [showAllTasks, setShowAllTasks] = useState(false);

  if (error) {
    return (
      <aside className="flex h-full min-h-0 flex-col rounded-xl border border-[#222736] bg-[#121620] p-4">
        <div className="flex items-center justify-between">
          <h3 className="text-sm font-semibold text-slate-100">Agent Activity</h3>
        </div>
        <div className="mt-3 rounded-lg border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-300">
          {error}
        </div>
      </aside>
    );
  }

  if (isLoading && !run) {
    return (
      <aside className="flex h-full min-h-0 flex-col items-center justify-center rounded-xl border border-[#222736] bg-[#121620] p-4 text-xs text-slate-400">
        Loading agent activity...
      </aside>
    );
  }

  if (!run) {
    return (
      <aside className="flex h-full min-h-0 flex-col rounded-xl border border-[#222736] bg-[#121620] p-4">
        <div className="flex items-center justify-between">
          <h3 className="text-sm font-semibold text-slate-100">Agent Activity</h3>
          <span
            data-testid="run-status-badge"
            className="inline-flex items-center gap-1.5 text-[11px] font-medium text-slate-400"
          >
            <span className="h-1.5 w-1.5 rounded-full bg-slate-500" />
            Idle
          </span>
        </div>

        <div className="mt-4 flex flex-1 flex-col items-center justify-center rounded-lg border border-dashed border-[#242c40] bg-[#0d111a]/60 p-5 text-center">
          <p className="text-xs font-medium text-slate-300">
            No agent run selected
          </p>
          <p className="mt-1.5 text-[11px] leading-relaxed text-slate-500">
            Click <strong className="text-slate-300">Build &amp; Run</strong> in the toolbar to plan, generate, run in Docker, debug, and test with pytest.
          </p>
        </div>
      </aside>
    );
  }

  const stages = derivePipelineStages(run);
  const progress = computeRunProgress(run);
  const sortedTasks = [...run.tasks].sort(
    (a, b) => a.sequence_order - b.sequence_order,
  );
  const active = isRunActive(run.status);
  const totalTokens = run.token_usage_json?.total?.total_tokens;
  const execCfg = run.plan_json?.execution;

  const currentTask =
    sortedTasks.find((t) => t.status === "in_progress") ??
    sortedTasks.find((t) => t.status === "failed") ??
    sortedTasks[sortedTasks.length - 1] ??
    null;

  return (
    <aside className="flex h-full min-h-0 flex-col overflow-y-auto rounded-xl border border-[#222736] bg-[#121620] p-3.5">
      {/* Header */}
      <div className="flex items-center justify-between gap-2">
        <h3 className="text-sm font-semibold tracking-tight text-slate-100">
          Agent Activity
        </h3>
        <div className="flex items-center gap-1.5">
          <span
            data-testid="run-status-badge"
            className={`inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-[10px] font-medium ${getRunStatusBadgeClass(
              run.status,
            )}`}
          >
            <span
              className={`h-1.5 w-1.5 rounded-full ${
                active
                  ? "animate-pulse bg-emerald-400"
                  : run.status === "completed"
                    ? "bg-emerald-400"
                    : run.status === "cancelled"
                      ? "bg-slate-400"
                      : "bg-rose-400"
              }`}
            />
            {run.status}
          </span>
        </div>
      </div>

      {/* Vertical Connected Stage Timeline */}
      <div className="mt-4 space-y-0">
        {stages.map((stage, idx) => {
          const isLast = idx === stages.length - 1;
          const lineClass =
            stage.state === "completed" ? "bg-emerald-500/70" : "bg-[#262e45]";

          return (
            <div key={stage.key} className="relative flex gap-3 pb-3.5 last:pb-1">
              {/* Vertical connector line */}
              {!isLast && (
                <span
                  aria-hidden="true"
                  className={`absolute top-5 left-[9px] h-[calc(100%-12px)] w-0.5 ${lineClass}`}
                />
              )}

              <StageNodeCircle state={stage.state} />

              <div className="min-w-0 flex-1 pt-0.5">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-semibold text-slate-100">
                    {stage.label}
                  </span>
                  <span
                    className={`rounded px-1.5 py-0.5 text-[10px] font-medium ${
                      stage.state === "completed"
                        ? "bg-emerald-500/10 text-emerald-300"
                        : stage.state === "active"
                          ? "bg-indigo-500/15 text-indigo-300"
                          : stage.state === "failed"
                            ? "bg-rose-500/15 text-rose-300"
                            : "bg-[#192032] text-slate-400"
                    }`}
                  >
                    {stage.statusLabel}
                  </span>
                </div>
                <p className="mt-0.5 truncate text-[11px] text-slate-400">
                  {stage.detail}
                </p>
              </div>
            </div>
          );
        })}
      </div>

      {/* Progress Bar */}
      <div className="mt-3 rounded-lg border border-[#1f2638] bg-[#0d111a]/70 p-2.5">
        <div className="flex items-center justify-between text-xs">
          <span className="font-medium text-slate-300">Progress</span>
          <span className="font-mono text-xs font-semibold text-slate-200">
            {progress}%
          </span>
        </div>
        <div className="mt-2 h-2 w-full overflow-hidden rounded-full bg-[#1e2438]">
          <div
            className="h-full rounded-full bg-gradient-to-r from-indigo-500 to-violet-500 transition-all duration-300"
            style={{ width: `${progress}%` }}
          />
        </div>
      </div>

      {/* Current Task Highlight */}
      <div className="mt-3 border-t border-[#1e2433] pt-3">
        <div className="flex items-center justify-between">
          <span className="flex items-center gap-1.5 text-xs font-medium text-slate-300">
            <span className="text-slate-400">+</span> Current Task
          </span>
          {active && onCancelRun && (
            <button
              type="button"
              disabled={cancellingRunId === run.id}
              onClick={() => void onCancelRun(run.id)}
              className="rounded border border-rose-500/40 bg-rose-500/15 px-2 py-0.5 text-[10px] font-medium text-rose-300 hover:bg-rose-500/25 disabled:opacity-50"
            >
              {cancellingRunId === run.id ? "Stopping..." : "Cancel"}
            </button>
          )}
        </div>

        <p className="mt-1.5 flex items-start gap-1.5 text-xs text-slate-200">
          <span className="mt-0.5 text-indigo-400">✦</span>
          <span className="line-clamp-2 leading-relaxed">
            {currentTask?.title ?? run.prompt}
          </span>
        </p>
      </div>

      {/* Error Summary */}
      {run.error_summary && (
        <div className="mt-2.5 rounded-lg border border-rose-500/30 bg-rose-500/10 p-2.5 text-[11px] text-rose-200">
          {run.error_summary}
        </div>
      )}

      {/* Collapsible Task Queue & Metadata */}
      <div className="mt-3 border-t border-[#1e2433] pt-2.5">
        <button
          type="button"
          onClick={() => setShowAllTasks((v) => !v)}
          className="flex w-full items-center justify-between text-[11px] font-medium text-slate-400 hover:text-slate-200"
        >
          <span>
            Tasks ({sortedTasks.length})
            {typeof totalTokens === "number"
              ? ` · ${totalTokens.toLocaleString()} tok`
              : ""}
          </span>
          <span>{showAllTasks ? "Hide" : "Details"}</span>
        </button>

        {showAllTasks && (
          <div className="mt-2 space-y-2">
            {execCfg && (
              <div className="rounded-md border border-[#22293d] bg-[#0d111a] p-2 font-mono text-[10px] text-slate-300">
                <div>mode: {execCfg.mode}</div>
                <div className="truncate">
                  cmd: {execCfg.entrypoint ?? ""}{" "}
                  {execCfg.args && execCfg.args.length > 0 ? execCfg.args.join(" ") : ""}
                </div>
              </div>
            )}

            {sortedTasks.length === 0 ? (
              <p className="text-[11px] text-slate-500">
                No structured task items recorded yet.
              </p>
            ) : (
              <ul className="space-y-1.5">
                {sortedTasks.map((task) => (
                  <li
                    key={task.id}
                    className="rounded-md border border-[#22293d] bg-[#0d111a]/80 p-2"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <span className="text-[11px] font-medium text-slate-200">
                        {task.sequence_order}. {task.title}
                      </span>
                      <span
                        className={`shrink-0 rounded border px-1.5 py-0.5 text-[9px] font-medium ${getTaskBadgeClass(
                          task.status,
                        )}`}
                      >
                        {task.status}
                      </span>
                    </div>
                    {task.description && (
                      <p className="mt-1 text-[10px] text-slate-400">
                        {task.description}
                      </p>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
      </div>
    </aside>
  );
}
