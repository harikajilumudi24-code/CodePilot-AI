import { FormEvent, useState } from "react";
import { isRunActive, type AgentRun } from "../../types/api";

interface AgentPromptPopoverProps {
  isOpen: boolean;
  activeRun: AgentRun | null;
  isStarting: boolean;
  startError: string | null;
  cancellingRunId: string | null;
  onClose: () => void;
  onStartRun: (prompt: string, maxDebugIterations: number) => Promise<void>;
  onCancelRun: (runId: string) => Promise<void>;
}

export function AgentPromptPopover({
  isOpen,
  activeRun,
  isStarting,
  startError,
  cancellingRunId,
  onClose,
  onStartRun,
  onCancelRun,
}: AgentPromptPopoverProps) {
  const [prompt, setPrompt] = useState("");
  const [maxDebugIterations, setMaxDebugIterations] = useState(3);
  const [localError, setLocalError] = useState<string | null>(null);

  if (!isOpen) {
    return null;
  }

  const hasActiveRun = Boolean(activeRun && isRunActive(activeRun.status));
  const isCancelling = Boolean(activeRun && cancellingRunId === activeRun.id);

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    if (!prompt.trim()) {
      setLocalError("Describe what you want CodePilot AI to build or modify.");
      return;
    }
    setLocalError(null);
    try {
      await onStartRun(prompt.trim(), maxDebugIterations);
      setPrompt("");
      onClose();
    } catch {
      // Error surfaced via startError
    }
  };

  return (
    <div
      role="dialog"
      aria-label="Build and Run Agent Prompt"
      className="absolute top-full right-0 z-40 mt-2 w-96 rounded-xl border border-[#2c344d] bg-[#151a27] p-4 shadow-2xl shadow-black/70"
    >
      <div className="flex items-center justify-between border-b border-[#22293c] pb-2.5">
        <div>
          <h3 className="text-xs font-semibold text-slate-100">
            Build &amp; Run with AI Agent
          </h3>
          <p className="mt-0.5 text-[11px] text-slate-400">
            Planner, Developer, Sandbox Runner, Debugger &amp; Pytest
          </p>
        </div>
        <button
          type="button"
          onClick={onClose}
          className="rounded px-1.5 py-0.5 text-xs text-slate-400 hover:bg-[#22293c] hover:text-white"
        >
          ×
        </button>
      </div>

      {hasActiveRun && activeRun && (
        <div className="mt-3 rounded-lg border border-indigo-500/35 bg-indigo-500/10 p-3">
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-medium text-indigo-200">
              Active run: {activeRun.current_stage ?? activeRun.status}
            </span>
            <button
              type="button"
              disabled={isCancelling}
              onClick={() => void onCancelRun(activeRun.id)}
              className="rounded-md bg-rose-600/90 px-2.5 py-1 text-[11px] font-medium text-white hover:bg-rose-500 disabled:opacity-50"
            >
              {isCancelling ? "Cancelling..." : "Cancel Run"}
            </button>
          </div>
          <p className="mt-1 line-clamp-2 text-[11px] text-slate-300">
            {activeRun.prompt}
          </p>
        </div>
      )}

      <form onSubmit={handleSubmit} className="mt-3 space-y-3">
        <div>
          <label
            htmlFor="agent-prompt-input"
            className="block text-[11px] font-medium text-slate-300"
          >
            Application Prompt
          </label>
          <textarea
            id="agent-prompt-input"
            rows={4}
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            disabled={hasActiveRun || isStarting}
            placeholder="e.g., Build a Python CLI calculator supporting add, subtract, multiply, divide with comprehensive pytest unit tests..."
            className="mt-1.5 w-full resize-y rounded-lg border border-[#2c344d] bg-[#0d111a] p-2.5 text-xs text-slate-100 placeholder-slate-500 focus:border-indigo-500 focus:outline-none disabled:opacity-50"
            autoFocus={!hasActiveRun}
          />
        </div>

        <div className="flex items-center justify-between">
          <label
            htmlFor="agent-max-retries"
            className="text-[11px] font-medium text-slate-300"
          >
            Max Debug Iterations
          </label>
          <select
            id="agent-max-retries"
            value={maxDebugIterations}
            disabled={hasActiveRun || isStarting}
            onChange={(e) => setMaxDebugIterations(Number(e.target.value))}
            className="rounded-lg border border-[#2c344d] bg-[#0d111a] px-2.5 py-1 text-xs text-slate-100 focus:border-indigo-500 focus:outline-none"
          >
            <option value={1}>1 retry</option>
            <option value={2}>2 retries</option>
            <option value={3}>3 retries (Max)</option>
          </select>
        </div>

        {(localError || startError) && (
          <p className="rounded-md border border-rose-500/40 bg-rose-500/10 px-2.5 py-1.5 text-[11px] text-rose-300">
            {localError ?? startError}
          </p>
        )}

        <div className="flex justify-end gap-2 pt-1">
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-[#2a324a] bg-[#1e2436] px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-[#262d42]"
          >
            Close
          </button>
          <button
            type="submit"
            disabled={hasActiveRun || isStarting}
            className="rounded-lg bg-indigo-600 px-3.5 py-1.5 text-xs font-medium text-white transition hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-45"
          >
            {isStarting ? "Starting..." : "Start Build ▶"}
          </button>
        </div>
      </form>
    </div>
  );
}
