import { FormEvent, useState } from "react";
import { isRunActive, type AgentRun } from "../../types/api";
import { getRunStatusBadgeClass } from "./RunHistoryPanel";

interface AgentPromptPanelProps {
  projectName: string;
  activeRun: AgentRun | null;
  isStarting: boolean;
  isCancelling: boolean;
  error: string | null;
  onStartRun: (prompt: string, maxDebugIterations: number) => Promise<void>;
  onCancelRun: (runId: string) => Promise<void>;
  onOpenProjectSettings: () => void;
}

export function AgentPromptPanel({
  projectName,
  activeRun,
  isStarting,
  isCancelling,
  error,
  onStartRun,
  onCancelRun,
  onOpenProjectSettings,
}: AgentPromptPanelProps) {
  const [prompt, setPrompt] = useState("");
  const [maxDebugIterations, setMaxDebugIterations] = useState<number>(3);
  const [validationError, setValidationError] = useState<string | null>(null);

  const hasActiveRun = activeRun ? isRunActive(activeRun.status) : false;

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    const trimmed = prompt.trim();
    if (!trimmed) {
      setValidationError("Describe the Python application you want the agents to build.");
      return;
    }

    setValidationError(null);
    await onStartRun(trimmed, maxDebugIterations);
  };

  const displayError = validationError ?? error;

  return (
    <section className="border-b border-slate-800 bg-slate-900/70 px-4 py-3">
      <div className="flex flex-wrap items-center justify-between gap-2 pb-2">
        <div className="flex items-center gap-2">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
            AI Agent Prompt
          </h2>
          <span className="text-xs text-slate-500">for {projectName}</span>
          {activeRun && (
            <span
              className={`inline-flex items-center gap-1 rounded border px-2 py-0.5 text-[10px] font-medium ${getRunStatusBadgeClass(
                activeRun.status,
              )}`}
            >
              {hasActiveRun && (
                <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-indigo-400" />
              )}
              {activeRun.status}
              {activeRun.current_stage ? ` · ${activeRun.current_stage}` : ""}
            </span>
          )}
        </div>

        <div className="flex items-center gap-2">
          {hasActiveRun && activeRun && (
            <button
              type="button"
              onClick={() => void onCancelRun(activeRun.id)}
              disabled={isCancelling}
              className="rounded-md border border-rose-500/40 bg-rose-500/15 px-2.5 py-1 text-xs font-medium text-rose-300 transition hover:bg-rose-500/25 disabled:opacity-50"
            >
              {isCancelling ? "Cancelling..." : "Cancel Active Run"}
            </button>
          )}
          <button
            type="button"
            onClick={onOpenProjectSettings}
            className="rounded-md border border-slate-700 bg-slate-800 px-2.5 py-1 text-xs font-medium text-slate-300 transition hover:bg-slate-700"
          >
            Project Settings
          </button>
        </div>
      </div>

      <form onSubmit={handleSubmit} className="flex flex-col gap-2 sm:flex-row sm:items-end">
        <div className="min-w-0 flex-1">
          <textarea
            rows={2}
            value={prompt}
            onChange={(e) => {
              setPrompt(e.target.value);
              if (validationError) {
                setValidationError(null);
              }
            }}
            placeholder="Describe what to build (e.g., 'Build a Python CLI calculator supporting add, subtract, multiply, divide with argparse and comprehensive pytest tests')"
            className="w-full resize-y rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100 placeholder-slate-500 focus:border-indigo-500 focus:outline-none"
          />
        </div>

        <div className="flex shrink-0 items-center gap-2">
          <label className="flex items-center gap-1.5 text-[11px] text-slate-400">
            <span>Max Debug</span>
            <select
              value={maxDebugIterations}
              onChange={(e) => setMaxDebugIterations(Number(e.target.value))}
              className="rounded-md border border-slate-700 bg-slate-950 px-2 py-1.5 text-xs text-slate-200 focus:border-indigo-500 focus:outline-none"
            >
              <option value={1}>1</option>
              <option value={2}>2</option>
              <option value={3}>3</option>
            </select>
          </label>

          <button
            type="submit"
            disabled={isStarting || hasActiveRun}
            className="rounded-lg bg-indigo-600 px-4 py-2 text-xs font-medium text-white transition hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {isStarting
              ? "Starting..."
              : hasActiveRun
                ? "Run Active..."
                : "Build with Agents"}
          </button>
        </div>
      </form>

      {displayError && (
        <div className="mt-2 rounded-md border border-rose-500/30 bg-rose-500/10 px-3 py-1.5 text-xs text-rose-300">
          {displayError}
        </div>
      )}
    </section>
  );
}
