import { FormEvent, useState } from "react";
import type { WorkspaceFileSummary } from "../../types/api";

interface FileExplorerProps {
  files: WorkspaceFileSummary[];
  selectedPath: string | null;
  dirtyPaths: ReadonlySet<string>;
  isLoading: boolean;
  error: string | null;
  onSelectFile: (path: string) => void;
  onCreateFile: (path: string) => Promise<void>;
  onDeleteFile: (path: string) => Promise<void>;
  onRefresh: () => void;
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) {
    return `${bytes} B`;
  }
  return `${(bytes / 1024).toFixed(1)} KB`;
}

export function FileExplorer({
  files,
  selectedPath,
  dirtyPaths,
  isLoading,
  error,
  onSelectFile,
  onCreateFile,
  onDeleteFile,
  onRefresh,
}: FileExplorerProps) {
  const [isCreating, setIsCreating] = useState(false);
  const [newFilePath, setNewFilePath] = useState("");
  const [createError, setCreateError] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  const handleCreate = async (event: FormEvent) => {
    event.preventDefault();
    const trimmed = newFilePath.trim();
    if (!trimmed) {
      setCreateError("Enter a relative file path (e.g. main.py).");
      return;
    }

    setIsSubmitting(true);
    setCreateError(null);
    try {
      await onCreateFile(trimmed);
      setNewFilePath("");
      setIsCreating(false);
    } catch (err) {
      setCreateError(err instanceof Error ? err.message : "Failed to create file.");
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex items-center justify-between border-b border-slate-800 px-3 py-2">
        <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
          Files ({files.length})
        </span>
        <div className="flex items-center gap-1">
          <button
            type="button"
            onClick={() => {
              setIsCreating((prev) => !prev);
              setCreateError(null);
            }}
            className="rounded px-1.5 py-0.5 text-[11px] font-medium text-indigo-300 hover:bg-indigo-500/15"
          >
            {isCreating ? "Cancel" : "+ File"}
          </button>
          <button
            type="button"
            onClick={onRefresh}
            disabled={isLoading}
            className="rounded px-1.5 py-0.5 text-[11px] text-slate-400 hover:bg-slate-800 hover:text-slate-200 disabled:opacity-50"
          >
            Sync
          </button>
        </div>
      </div>

      {isCreating && (
        <form onSubmit={handleCreate} className="border-b border-slate-800 bg-slate-950/60 p-2.5">
          <input
            type="text"
            value={newFilePath}
            onChange={(e) => setNewFilePath(e.target.value)}
            placeholder="e.g. src/utils.py"
            className="w-full rounded border border-slate-700 bg-slate-900 px-2 py-1 text-xs font-mono text-slate-100 placeholder-slate-500 focus:border-indigo-500 focus:outline-none"
            autoFocus
          />
          {createError && (
            <p className="mt-1 text-[11px] text-rose-400">{createError}</p>
          )}
          <div className="mt-1.5 flex justify-end">
            <button
              type="submit"
              disabled={isSubmitting}
              className="rounded bg-indigo-600 px-2.5 py-0.5 text-[11px] font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
            >
              {isSubmitting ? "Creating..." : "Create"}
            </button>
          </div>
        </form>
      )}

      {error && (
        <div className="m-2 rounded border border-rose-500/30 bg-rose-500/10 px-2.5 py-1.5 text-[11px] text-rose-300">
          {error}
        </div>
      )}

      <div className="flex-1 overflow-y-auto p-1.5">
        {isLoading && files.length === 0 ? (
          <div className="px-3 py-6 text-center text-xs text-slate-500">
            Loading workspace files...
          </div>
        ) : files.length === 0 ? (
          <div className="rounded-lg border border-dashed border-slate-800 p-4 text-center">
            <p className="text-xs font-medium text-slate-300">Workspace is empty</p>
            <p className="mt-1 text-[11px] text-slate-500">
              Start an agent run or click + File to create your first file.
            </p>
          </div>
        ) : (
          <ul className="space-y-0.5">
            {files.map((file) => {
              const isSelected = file.path === selectedPath;
              const isDirty = dirtyPaths.has(file.path);
              return (
                <li key={file.path}>
                  <div
                    className={`group flex items-center justify-between rounded-md px-2 py-1.5 text-xs transition ${
                      isSelected
                        ? "bg-indigo-500/20 text-indigo-200"
                        : "text-slate-300 hover:bg-slate-800/70"
                    }`}
                  >
                    <button
                      type="button"
                      onClick={() => onSelectFile(file.path)}
                      className="flex min-w-0 flex-1 items-center gap-1.5 text-left"
                      title={file.path}
                    >
                      <span
                        className={`h-1.5 w-1.5 shrink-0 rounded-full ${
                          isDirty
                            ? "bg-amber-400"
                            : file.is_test
                              ? "bg-emerald-400"
                              : "bg-sky-400"
                        }`}
                      />
                      <span className="truncate font-mono text-[11px]">
                        {file.path}
                      </span>
                    </button>

                    <div className="ml-1.5 flex shrink-0 items-center gap-1">
                      {file.is_test && (
                        <span className="rounded bg-emerald-500/15 px-1 py-0.5 text-[9px] font-medium text-emerald-300">
                          test
                        </span>
                      )}
                      <span className="text-[10px] text-slate-500 group-hover:hidden">
                        {formatBytes(file.size_bytes)}
                      </span>
                      <button
                        type="button"
                        onClick={() => void onDeleteFile(file.path)}
                        title={`Delete ${file.path}`}
                        className="hidden rounded px-1 py-0.5 text-[10px] text-slate-400 hover:bg-rose-500/20 hover:text-rose-300 group-hover:inline-block"
                      >
                        Del
                      </button>
                    </div>
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </div>
    </div>
  );
}
