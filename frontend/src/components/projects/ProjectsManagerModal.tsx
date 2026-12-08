import { useMemo, useState } from "react";
import type { Project } from "../../types/api";

interface ProjectsManagerModalProps {
  isOpen: boolean;
  projects: Project[];
  selectedProjectId: string | null;
  isLoading: boolean;
  error: string | null;
  onClose: () => void;
  onSelectProject: (projectId: string) => void;
  onOpenCreateModal: () => void;
  onDeleteProject: (projectId: string) => Promise<void>;
}

export function ProjectsManagerModal({
  isOpen,
  projects,
  selectedProjectId,
  isLoading,
  error,
  onClose,
  onSelectProject,
  onOpenCreateModal,
  onDeleteProject,
}: ProjectsManagerModalProps) {
  const [query, setQuery] = useState("");
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) {
      return projects;
    }
    return projects.filter(
      (p) =>
        p.name.toLowerCase().includes(q) ||
        (p.description ?? "").toLowerCase().includes(q),
    );
  }, [projects, query]);

  if (!isOpen) {
    return null;
  }

  const handleConfirmDelete = async (projectId: string) => {
    setDeletingId(projectId);
    try {
      await onDeleteProject(projectId);
      setConfirmDeleteId(null);
    } finally {
      setDeletingId(null);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm"
      role="dialog"
      aria-modal="true"
      aria-label="My Projects"
    >
      <div className="flex max-h-[82vh] w-full max-w-2xl flex-col rounded-xl border border-[#222736] bg-[#121620] shadow-2xl">
        <div className="flex items-center justify-between border-b border-[#222736] px-5 py-3.5">
          <div>
            <h2 className="text-sm font-semibold text-slate-100">My Projects</h2>
            <p className="mt-0.5 text-xs text-slate-400">
              Select a workspace, create a new project, or clean up old projects.
            </p>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => {
                onClose();
                onOpenCreateModal();
              }}
              className="rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white transition hover:bg-indigo-500"
            >
              + New Project
            </button>
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg border border-[#262d40] bg-[#181e2c] px-2.5 py-1.5 text-xs text-slate-300 hover:text-white"
            >
              Close
            </button>
          </div>
        </div>

        <div className="border-b border-[#222736] px-5 py-2.5">
          <input
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Filter projects by name or description..."
            className="w-full rounded-lg border border-[#262d40] bg-[#0d111a] px-3 py-1.5 text-xs text-slate-100 placeholder-slate-500 focus:border-indigo-500 focus:outline-none"
          />
        </div>

        <div className="flex-1 space-y-2 overflow-y-auto p-5">
          {error && (
            <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-300">
              {error}
            </div>
          )}

          {isLoading ? (
            <div className="py-8 text-center text-xs text-slate-400">
              Loading projects...
            </div>
          ) : filtered.length === 0 ? (
            <div className="rounded-lg border border-dashed border-[#262d40] py-10 text-center text-xs text-slate-500">
              {projects.length === 0
                ? "No projects yet. Create one to get started."
                : "No projects match your filter."}
            </div>
          ) : (
            filtered.map((proj) => {
              const isSelected = proj.id === selectedProjectId;
              const isConfirming = confirmDeleteId === proj.id;
              return (
                <div
                  key={proj.id}
                  className={`flex items-center justify-between gap-3 rounded-xl border p-3.5 transition ${
                    isSelected
                      ? "border-indigo-500/50 bg-[#182036]"
                      : "border-[#222736] bg-[#0d111a]/80 hover:border-[#2f3852]"
                  }`}
                >
                  <button
                    type="button"
                    onClick={() => {
                      onSelectProject(proj.id);
                      onClose();
                    }}
                    className="min-w-0 flex-1 text-left"
                  >
                    <div className="flex items-center gap-2">
                      <span className="truncate text-sm font-semibold text-slate-100">
                        {proj.name}
                      </span>
                      <span className="rounded border border-[#2c344d] bg-[#161c2c] px-1.5 py-0.5 font-mono text-[10px] text-slate-300">
                        {proj.runtime}
                      </span>
                      {isSelected && (
                        <span className="rounded-full bg-indigo-500/20 px-2 py-0.5 text-[10px] font-medium text-indigo-300">
                          Active
                        </span>
                      )}
                    </div>
                    {proj.description && (
                      <p className="mt-1 truncate text-xs text-slate-400">
                        {proj.description}
                      </p>
                    )}
                    <p className="mt-1 font-mono text-[10px] text-slate-500">
                      Updated {new Date(proj.updated_at).toLocaleString()}
                    </p>
                  </button>

                  <div className="flex shrink-0 items-center gap-2">
                    {isConfirming ? (
                      <>
                        <button
                          type="button"
                          disabled={deletingId === proj.id}
                          onClick={() => void handleConfirmDelete(proj.id)}
                          className="rounded-md bg-rose-600 px-2.5 py-1 text-[11px] font-medium text-white hover:bg-rose-500 disabled:opacity-50"
                        >
                          {deletingId === proj.id ? "Deleting..." : "Confirm"}
                        </button>
                        <button
                          type="button"
                          onClick={() => setConfirmDeleteId(null)}
                          className="rounded-md border border-[#2b3247] px-2 py-1 text-[11px] text-slate-300 hover:bg-[#1a2030]"
                        >
                          Cancel
                        </button>
                      </>
                    ) : (
                      <button
                        type="button"
                        onClick={() => setConfirmDeleteId(proj.id)}
                        className="rounded-md border border-[#262d40] px-2.5 py-1 text-[11px] text-slate-400 transition hover:border-rose-500/40 hover:bg-rose-500/10 hover:text-rose-300"
                      >
                        Delete
                      </button>
                    )}
                  </div>
                </div>
              );
            })
          )}
        </div>
      </div>
    </div>
  );
}
