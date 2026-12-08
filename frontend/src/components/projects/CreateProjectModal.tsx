import { FormEvent, useState } from "react";
import type { ProjectCreateInput, RuntimeInfo } from "../../types/api";

interface CreateProjectModalProps {
  isOpen: boolean;
  supportedRuntimes: RuntimeInfo[];
  onClose: () => void;
  onCreate: (input: ProjectCreateInput) => Promise<void>;
}

export function CreateProjectModal({
  isOpen,
  supportedRuntimes,
  onClose,
  onCreate,
}: CreateProjectModalProps) {
  const defaultRuntime = supportedRuntimes[0]?.id ?? "python-3.11";
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [runtime, setRuntime] = useState(defaultRuntime);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!isOpen) {
    return null;
  }

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    if (!name.trim()) {
      setError("Project name is required.");
      return;
    }

    setError(null);
    setIsSubmitting(true);
    try {
      await onCreate({
        name: name.trim(),
        description: description.trim() ? description.trim() : null,
        runtime,
      });
      setName("");
      setDescription("");
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create project.");
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/80 p-4 backdrop-blur-sm">
      <div className="w-full max-w-md rounded-xl border border-slate-800 bg-slate-900 p-6 shadow-2xl">
        <div className="flex items-center justify-between">
          <h2 className="text-base font-semibold text-slate-100">
            Create New Project
          </h2>
          <button
            type="button"
            onClick={onClose}
            className="text-sm text-slate-400 hover:text-slate-200"
          >
            Close
          </button>
        </div>

        <form onSubmit={handleSubmit} className="mt-4 space-y-4">
          <div>
            <label
              htmlFor="project-name"
              className="block text-xs font-medium text-slate-300"
            >
              Project Name
            </label>
            <input
              id="project-name"
              type="text"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="e.g., Expense Tracker CLI"
              className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder-slate-500 focus:border-indigo-500 focus:outline-none"
              autoFocus
            />
          </div>

          <div>
            <label
              htmlFor="project-description"
              className="block text-xs font-medium text-slate-300"
            >
              Description (optional)
            </label>
            <textarea
              id="project-description"
              rows={3}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Short summary of what this project builds..."
              className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder-slate-500 focus:border-indigo-500 focus:outline-none"
            />
          </div>

          <div>
            <label
              htmlFor="project-runtime"
              className="block text-xs font-medium text-slate-300"
            >
              Runtime Profile
            </label>
            <select
              id="project-runtime"
              value={runtime}
              onChange={(e) => setRuntime(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 focus:border-indigo-500 focus:outline-none"
            >
              {(supportedRuntimes.length > 0
                ? supportedRuntimes
                : [
                    {
                      id: "python-3.11",
                      display_name: "Python 3.11 (pytest)",
                      language: "python",
                      test_runner: "pytest",
                    },
                  ]
              ).map((rt) => (
                <option key={rt.id} value={rt.id}>
                  {rt.display_name}
                </option>
              ))}
            </select>
            <p className="mt-1 text-[11px] text-slate-500">
              v1 supports Python 3.11 + pytest. JavaScript/TypeScript, Java, and C++ profiles are planned for future versions.
            </p>
          </div>

          {error && (
            <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs text-rose-300">
              {error}
            </div>
          )}

          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg border border-slate-700 px-3 py-1.5 text-xs font-medium text-slate-300 hover:bg-slate-800"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={isSubmitting}
              className="rounded-lg bg-indigo-600 px-4 py-1.5 text-xs font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
            >
              {isSubmitting ? "Creating..." : "Create Project"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
