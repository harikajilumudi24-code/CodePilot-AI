import type { AgentRun, ExecutionLog } from "../../types/api";
import { sortExecutionLogs } from "../../utils/runUtils";

interface RecentRunsModalProps {
  isOpen: boolean;
  projectName: string | null;
  runs: AgentRun[];
  executions: ExecutionLog[];
  selectedRunId: string | null;
  onClose: () => void;
  onSelectRun: (runId: string) => void;
  onOpenExecutionTab: () => void;
}

export function RecentRunsModal({
  isOpen,
  projectName,
  runs,
  executions,
  selectedRunId,
  onClose,
  onSelectRun,
  onOpenExecutionTab,
}: RecentRunsModalProps) {
  if (!isOpen) {
    return null;
  }

  const orderedExecs = sortExecutionLogs(executions).slice().reverse().slice(0, 12);

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm"
      role="dialog"
      aria-modal="true"
      aria-label="Recent Runs and Executions"
    >
      <div className="flex max-h-[82vh] w-full max-w-2xl flex-col rounded-xl border border-[#222736] bg-[#121620] shadow-2xl">
        <div className="flex items-center justify-between border-b border-[#222736] px-5 py-3.5">
          <div>
            <h2 className="text-sm font-semibold text-slate-100">
              Recent Activity{projectName ? ` — ${projectName}` : ""}
            </h2>
            <p className="mt-0.5 text-xs text-slate-400">
              Jump directly to recent agent builds or sandbox executions.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-[#262d40] bg-[#181e2c] px-2.5 py-1.5 text-xs text-slate-300 hover:text-white"
          >
            Close
          </button>
        </div>

        <div className="grid flex-1 grid-cols-1 gap-4 overflow-y-auto p-5 md:grid-cols-2">
          <div>
            <h3 className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
              Agent Runs ({runs.length})
            </h3>
            {runs.length === 0 ? (
              <div className="rounded-lg border border-dashed border-[#262d40] p-4 text-xs text-slate-500">
                No agent runs recorded for this project yet.
              </div>
            ) : (
              <div className="space-y-2">
                {runs.slice(0, 10).map((run) => (
                  <button
                    key={run.id}
                    type="button"
                    onClick={() => {
                      onSelectRun(run.id);
                      onClose();
                    }}
                    className={`w-full rounded-lg border p-2.5 text-left transition ${
                      selectedRunId === run.id
                        ? "border-indigo-500/50 bg-[#182036]"
                        : "border-[#222736] bg-[#0d111a]/80 hover:border-[#2f3852]"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="truncate text-xs font-medium text-slate-100">
                        {run.prompt}
                      </span>
                      <span className="shrink-0 rounded bg-[#181f30] px-1.5 py-0.5 font-mono text-[10px] text-slate-300">
                        {run.status}
                      </span>
                    </div>
                    <p className="mt-1 font-mono text-[10px] text-slate-500">
                      {new Date(run.created_at).toLocaleString()} · debug{" "}
                      {run.debug_iterations}/{run.max_debug_iterations}
                    </p>
                  </button>
                ))}
              </div>
            )}
          </div>

          <div>
            <div className="mb-2 flex items-center justify-between">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                Sandbox Executions ({executions.length})
              </h3>
              <button
                type="button"
                onClick={() => {
                  onOpenExecutionTab();
                  onClose();
                }}
                className="text-[11px] font-medium text-indigo-400 hover:text-indigo-300"
              >
                Open History Tab
              </button>
            </div>
            {orderedExecs.length === 0 ? (
              <div className="rounded-lg border border-dashed border-[#262d40] p-4 text-xs text-slate-500">
                No manual or automated sandbox executions recorded yet.
              </div>
            ) : (
              <div className="space-y-2">
                {orderedExecs.map((exec) => {
                  const ok = exec.exit_code === 0 && !exec.timed_out;
                  return (
                    <button
                      key={exec.id}
                      type="button"
                      onClick={() => {
                        onOpenExecutionTab();
                        onClose();
                      }}
                      className="w-full rounded-lg border border-[#222736] bg-[#0d111a]/80 p-2.5 text-left transition hover:border-[#2f3852]"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="truncate font-mono text-[11px] text-slate-200">
                          {exec.command}
                        </span>
                        <span
                          className={`shrink-0 rounded px-1.5 py-0.5 font-mono text-[10px] ${
                            exec.timed_out
                              ? "bg-amber-500/15 text-amber-300"
                              : ok
                                ? "bg-emerald-500/15 text-emerald-300"
                                : "bg-rose-500/15 text-rose-300"
                          }`}
                        >
                          {exec.timed_out ? "TIMEOUT" : `exit ${exec.exit_code ?? "?"}`}
                        </span>
                      </div>
                      <p className="mt-1 font-mono text-[10px] text-slate-500">
                        {exec.execution_type} · {exec.duration_ms} ms ·{" "}
                        {new Date(exec.created_at).toLocaleTimeString()}
                      </p>
                    </button>
                  );
                })}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
