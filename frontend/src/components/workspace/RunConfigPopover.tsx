import { useEffect, useState } from "react";
import type { RunConfiguration, RuntimeInfo } from "../../types/api";

interface RunConfigPopoverProps {
  isOpen: boolean;
  config: RunConfiguration;
  runtime: string;
  supportedRuntimes?: RuntimeInfo[];
  filePath: string | null;
  isRunningSandbox: boolean;
  onClose: () => void;
  onUpdateConfig: (next: RunConfiguration) => void;
  onRunWithConfig: (next: RunConfiguration) => Promise<void>;
}

const ENV_KEY_PATTERN = /^[A-Za-z_][A-Za-z0-9_]{0,63}$/;
const RESERVED_ENV_KEYS = new Set([
  "PATH",
  "HOME",
  "USER",
  "PYTHONPATH",
  "PYTHONHOME",
  "LD_PRELOAD",
  "LD_LIBRARY_PATH",
  "GEMINI_API_KEY",
  "GOOGLE_API_KEY",
  "DATABASE_URL",
]);

export function RunConfigPopover({
  isOpen,
  config,
  runtime,
  supportedRuntimes,
  filePath,
  isRunningSandbox,
  onClose,
  onUpdateConfig,
  onRunWithConfig,
}: RunConfigPopoverProps) {
  const [draft, setDraft] = useState<RunConfiguration>(config);
  const [validationError, setValidationError] = useState<string | null>(null);

  useEffect(() => {
    if (isOpen) {
      setDraft(config);
      setValidationError(null);
    }
  }, [isOpen, config]);

  if (!isOpen) {
    return null;
  }

  const validateEnvVars = (): string | null => {
    for (const item of draft.envVars) {
      const key = item.key.trim();
      if (!key && !item.value) {
        continue;
      }
      if (!key) {
        return "Environment variable name cannot be empty.";
      }
      if (!ENV_KEY_PATTERN.test(key)) {
        return `Invalid variable name "${key}". Use letters, numbers, and underscores.`;
      }
      if (RESERVED_ENV_KEYS.has(key.toUpperCase())) {
        return `Environment variable "${key}" is reserved by the sandbox.`;
      }
    }
    return null;
  };

  const handleSaveAndRun = async () => {
    const err = validateEnvVars();
    if (err) {
      setValidationError(err);
      return;
    }
    setValidationError(null);
    onUpdateConfig(draft);
    onClose();
    await onRunWithConfig(draft);
  };

  const handleCancel = () => {
    setValidationError(null);
    onClose();
  };

  const handleAddEnvVar = () => {
    setDraft((prev) => ({
      ...prev,
      envVars: [...prev.envVars, { key: "", value: "" }],
    }));
  };

  const handleEnvChange = (
    idx: number,
    field: "key" | "value",
    nextVal: string,
  ) => {
    setDraft((prev) => ({
      ...prev,
      envVars: prev.envVars.map((entry, i) =>
        i === idx ? { ...entry, [field]: nextVal } : entry,
      ),
    }));
  };

  const handleRemoveEnvVar = (idx: number) => {
    setDraft((prev) => ({
      ...prev,
      envVars: prev.envVars.filter((_, i) => i !== idx),
    }));
  };

  const runtimeOptions =
    supportedRuntimes && supportedRuntimes.length > 0
      ? supportedRuntimes
      : [{ id: runtime || "python-3.11", display_name: "Python 3.11", language: "python", test_runner: "pytest" }];

  return (
    <div
      role="dialog"
      aria-label="Run Configuration"
      className="absolute top-full right-0 z-40 mt-2 w-80 rounded-xl border border-[#2c344d] bg-[#151a27] p-4 shadow-2xl shadow-black/70"
    >
      <div className="flex items-center justify-between border-b border-[#22293c] pb-2.5">
        <h3 className="text-xs font-semibold text-slate-100">
          Run Configuration
        </h3>
        {filePath && (
          <span className="max-w-36 truncate font-mono text-[10px] text-slate-400">
            {filePath}
          </span>
        )}
      </div>

      <div className="mt-3 space-y-3">
        {/* Program Arguments */}
        <div>
          <label
            htmlFor="run-config-args"
            className="block text-[11px] font-medium text-slate-300"
          >
            Program Arguments
          </label>
          <input
            id="run-config-args"
            type="text"
            value={draft.argsText}
            onChange={(e) =>
              setDraft((prev) => ({ ...prev, argsText: e.target.value }))
            }
            placeholder="add 10 20"
            className="mt-1.5 w-full rounded-lg border border-[#3a4569] bg-[#0d111a] px-2.5 py-1.5 font-mono text-xs text-slate-100 placeholder-slate-500 focus:border-indigo-500 focus:outline-none"
          />
        </div>

        {/* Standard Input */}
        <div>
          <label
            htmlFor="run-config-stdin"
            className="block text-[11px] font-medium text-slate-300"
          >
            Standard Input (optional)
          </label>
          <textarea
            id="run-config-stdin"
            rows={2}
            value={draft.stdinData}
            onChange={(e) =>
              setDraft((prev) => ({ ...prev, stdinData: e.target.value }))
            }
            placeholder="Enter input..."
            className="mt-1.5 w-full resize-y rounded-lg border border-[#262e45] bg-[#0d111a] px-2.5 py-1.5 font-mono text-xs text-slate-100 placeholder-slate-500 focus:border-indigo-500 focus:outline-none"
          />
        </div>

        {/* Environment Variables */}
        <div>
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-medium text-slate-300">
              Environment Variables
            </span>
            {draft.envVars.length > 0 && (
              <span className="font-mono text-[10px] text-slate-500">
                {draft.envVars.length}/20
              </span>
            )}
          </div>

          {draft.envVars.length > 0 && (
            <div className="mt-1.5 max-h-28 space-y-1.5 overflow-y-auto pr-0.5">
              {draft.envVars.map((entry, idx) => (
                <div key={idx} className="flex items-center gap-1.5">
                  <input
                    type="text"
                    value={entry.key}
                    onChange={(e) => handleEnvChange(idx, "key", e.target.value)}
                    placeholder="KEY"
                    aria-label={`Environment variable key ${idx + 1}`}
                    className="w-24 rounded-md border border-[#262e45] bg-[#0d111a] px-2 py-1 font-mono text-[11px] text-slate-100 placeholder-slate-500 focus:border-indigo-500 focus:outline-none"
                  />
                  <input
                    type="text"
                    value={entry.value}
                    onChange={(e) => handleEnvChange(idx, "value", e.target.value)}
                    placeholder="value"
                    aria-label={`Environment variable value ${idx + 1}`}
                    className="min-w-0 flex-1 rounded-md border border-[#262e45] bg-[#0d111a] px-2 py-1 font-mono text-[11px] text-slate-100 placeholder-slate-500 focus:border-indigo-500 focus:outline-none"
                  />
                  <button
                    type="button"
                    onClick={() => handleRemoveEnvVar(idx)}
                    aria-label={`Remove variable ${idx + 1}`}
                    className="rounded px-1.5 py-0.5 text-xs text-slate-400 hover:bg-[#22293c] hover:text-rose-300"
                  >
                    ×
                  </button>
                </div>
              ))}
            </div>
          )}

          <button
            type="button"
            onClick={handleAddEnvVar}
            disabled={draft.envVars.length >= 20}
            className="mt-1.5 inline-flex items-center gap-1 text-[11px] font-medium text-indigo-300 transition hover:text-indigo-200 disabled:opacity-40"
          >
            + Add Variable
          </button>
        </div>

        {/* Execution Mode & Runtime */}
        <div className="grid grid-cols-1 gap-2">
          <div>
            <label
              htmlFor="run-config-runtime"
              className="block text-[11px] font-medium text-slate-300"
            >
              Runtime
            </label>
            <div className="mt-1 flex items-center gap-2 rounded-lg border border-[#262e45] bg-[#0d111a] px-2.5 py-1.5">
              <span className="text-[11px] font-bold text-amber-300">Py</span>
              <select
                id="run-config-runtime"
                value={runtime}
                disabled
                aria-label="Sandbox runtime"
                className="w-full bg-transparent text-xs text-slate-100 focus:outline-none"
              >
                {runtimeOptions.map((rt) => (
                  <option key={rt.id} value={rt.id} className="bg-[#121620]">
                    {rt.display_name}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div className="flex items-center justify-between text-[11px] text-slate-400">
            <span>Execution Mode</span>
            <select
              value={draft.mode}
              aria-label="Execution mode"
              onChange={(e) =>
                setDraft((prev) => ({
                  ...prev,
                  mode: e.target.value as RunConfiguration["mode"],
                }))
              }
              className="rounded border border-[#262e45] bg-[#0d111a] px-2 py-0.5 text-[11px] text-slate-200 focus:border-indigo-500 focus:outline-none"
            >
              <option value="script">Script (python3 -u file)</option>
              <option value="cli">CLI (python3 -u file args)</option>
              <option value="module">Module (python3 -m mod)</option>
              <option value="web">Web Server (Flask / HTTP)</option>
            </select>
          </div>
        </div>

        {validationError && (
          <p className="rounded-md border border-rose-500/40 bg-rose-500/10 px-2.5 py-1.5 text-[11px] text-rose-300">
            {validationError}
          </p>
        )}

        {/* Footer Actions */}
        <div className="grid grid-cols-2 gap-2 pt-1">
          <button
            type="button"
            disabled={isRunningSandbox || !filePath?.endsWith(".py")}
            onClick={() => void handleSaveAndRun()}
            className="rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white transition hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-40"
          >
            {isRunningSandbox ? "Running..." : "Run"}
          </button>
          <button
            type="button"
            onClick={handleCancel}
            className="rounded-lg border border-[#2a324a] bg-[#1e2436] px-3 py-1.5 text-xs font-medium text-slate-200 transition hover:bg-[#262d42]"
          >
            Cancel
          </button>
        </div>
      </div>
    </div>
  );
}
