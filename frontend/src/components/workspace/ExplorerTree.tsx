import { FormEvent, useMemo, useState } from "react";
import type { WorkspaceFileSummary } from "../../types/api";
import { buildFileTree, type FileTreeNode } from "../../utils/runUtils";

interface ExplorerTreeProps {
  projectName: string;
  files: WorkspaceFileSummary[];
  selectedFilePath: string | null;
  dirtyPathSet: ReadonlySet<string>;
  isLoading: boolean;
  error: string | null;
  onSelectFile: (path: string) => void;
  onCreateFile: (path: string) => Promise<void>;
  onDeleteFile: (path: string) => Promise<void>;
  onCollapsePanel?: () => void;
}

function FileTypeBadge({ name }: { name: string }) {
  const lower = name.toLowerCase();
  if (lower.endsWith(".py")) {
    return (
      <span className="inline-flex h-4 w-4 shrink-0 items-center justify-center rounded text-[9px] font-bold text-amber-300">
        Py
      </span>
    );
  }
  if (lower.endsWith(".html") || lower.endsWith(".htm")) {
    return (
      <span className="inline-flex h-4 w-4 shrink-0 items-center justify-center rounded text-[9px] font-bold text-orange-400">
        &lt;/&gt;
      </span>
    );
  }
  if (lower.endsWith(".css")) {
    return (
      <span className="inline-flex h-4 w-4 shrink-0 items-center justify-center rounded text-[9px] font-bold text-sky-400">
        #
      </span>
    );
  }
  if (lower.endsWith(".js") || lower.endsWith(".ts")) {
    return (
      <span className="inline-flex h-4 w-4 shrink-0 items-center justify-center rounded text-[9px] font-bold text-yellow-300">
        JS
      </span>
    );
  }
  if (lower.endsWith(".md")) {
    return (
      <span className="inline-flex h-4 w-4 shrink-0 items-center justify-center rounded text-[9px] font-bold text-slate-300">
        M
      </span>
    );
  }
  return (
    <span className="inline-flex h-4 w-4 shrink-0 items-center justify-center rounded text-[9px] font-semibold text-amber-400/90">
      ≡
    </span>
  );
}

export function ExplorerTree({
  projectName,
  files,
  selectedFilePath,
  dirtyPathSet,
  isLoading,
  error,
  onSelectFile,
  onCreateFile,
  onDeleteFile,
  onCollapsePanel,
}: ExplorerTreeProps) {
  const [searchQuery, setSearchQuery] = useState("");
  const [isAdding, setIsAdding] = useState(false);
  const [newFilePath, setNewFilePath] = useState("");
  const [createError, setCreateError] = useState<string | null>(null);
  const [confirmDeletePath, setConfirmDeletePath] = useState<string | null>(null);
  const [collapsedFolders, setCollapsedFolders] = useState<Record<string, boolean>>({});
  const [isRootExpanded, setIsRootExpanded] = useState(true);

  const filteredFiles = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) {
      return files;
    }
    return files.filter((file) => file.path.toLowerCase().includes(q));
  }, [files, searchQuery]);

  const treeNodes = useMemo(() => buildFileTree(filteredFiles), [filteredFiles]);

  const handleCreateSubmit = async (e: FormEvent) => {
    e.preventDefault();
    const trimmed = newFilePath.trim();
    if (!trimmed) {
      setCreateError("Enter a relative path such as utils.py or tests/test_app.py.");
      return;
    }
    setCreateError(null);
    try {
      await onCreateFile(trimmed);
      setNewFilePath("");
      setIsAdding(false);
    } catch (err) {
      setCreateError(err instanceof Error ? err.message : "Failed to create file");
    }
  };

  const toggleFolder = (folderPath: string) => {
    setCollapsedFolders((prev) => ({
      ...prev,
      [folderPath]: !prev[folderPath],
    }));
  };

  const renderNode = (node: FileTreeNode, depth: number) => {
    const indentPx = 10 + depth * 14;

    if (node.kind === "folder") {
      const isCollapsed = Boolean(collapsedFolders[node.path]) && !searchQuery.trim();
      return (
        <div key={node.path}>
          <button
            type="button"
            onClick={() => toggleFolder(node.path)}
            style={{ paddingLeft: `${indentPx}px` }}
            className="flex w-full items-center gap-1.5 rounded-md py-1 pr-2 text-left text-xs text-slate-300 transition hover:bg-[#192032] hover:text-white"
          >
            <svg
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              className={`h-3 w-3 shrink-0 text-slate-500 transition-transform ${
                isCollapsed ? "" : "rotate-90"
              }`}
              aria-hidden="true"
            >
              <polyline points="9 18 15 12 9 6" />
            </svg>
            <svg
              viewBox="0 0 24 24"
              fill="currentColor"
              className="h-3.5 w-3.5 shrink-0 text-amber-400/90"
              aria-hidden="true"
            >
              <path d="M10 4H4a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-8l-2-2z" />
            </svg>
            <span className="truncate font-medium">{node.name}/</span>
          </button>

          {!isCollapsed &&
            node.children.map((child) => renderNode(child, depth + 1))}
        </div>
      );
    }

    const isSelected = selectedFilePath === node.path;
    const isDirty = dirtyPathSet.has(node.path);
    const isConfirmingDelete = confirmDeletePath === node.path;

    return (
      <div
        key={node.path}
        style={{ paddingLeft: `${indentPx}px` }}
        className={`group flex items-center justify-between rounded-md py-1 pr-1.5 transition ${
          isSelected
            ? "bg-[#1d253b] text-white"
            : "text-slate-300 hover:bg-[#171d2d] hover:text-slate-100"
        }`}
      >
        <button
          type="button"
          onClick={() => onSelectFile(node.path)}
          className="flex min-w-0 flex-1 items-center gap-1.5 text-left text-xs"
          title={node.path}
        >
          <span className="text-[10px] text-slate-600">&gt;</span>
          <FileTypeBadge name={node.name} />
          <span className="truncate font-medium">{node.name}</span>
          {isDirty && (
            <span
              className="h-1.5 w-1.5 shrink-0 rounded-full bg-amber-400"
              title="Unsaved edits"
            />
          )}
        </button>

        {isConfirmingDelete ? (
          <div className="flex shrink-0 items-center gap-1">
            <button
              type="button"
              onClick={() => {
                void onDeleteFile(node.path);
                setConfirmDeletePath(null);
              }}
              className="rounded bg-rose-600 px-1.5 py-0.5 text-[10px] text-white"
            >
              Del
            </button>
            <button
              type="button"
              onClick={() => setConfirmDeletePath(null)}
              className="text-[10px] text-slate-400 hover:text-slate-200"
            >
              No
            </button>
          </div>
        ) : (
          <button
            type="button"
            onClick={() => setConfirmDeletePath(node.path)}
            title={`Delete ${node.path}`}
            aria-label={`Delete ${node.path}`}
            className="hidden rounded px-1 text-[11px] text-slate-500 hover:text-rose-400 group-hover:inline-block"
          >
            ×
          </button>
        )}
      </div>
    );
  };

  return (
    <section className="flex min-h-0 flex-1 flex-col rounded-xl border border-[#222736] bg-[#121620]">
      {/* Header */}
      <div className="flex items-center justify-between px-3.5 pt-3 pb-2">
        <h2 className="text-sm font-semibold tracking-tight text-slate-100">
          Explorer
        </h2>
        <div className="flex items-center gap-1">
          <button
            type="button"
            onClick={() => {
              setIsAdding((v) => !v);
              setCreateError(null);
            }}
            title="New workspace file"
            aria-label="New file"
            className="flex h-6 w-6 items-center justify-center rounded-md text-slate-400 transition hover:bg-[#1a2030] hover:text-white"
          >
            +
          </button>
          {onCollapsePanel && (
            <button
              type="button"
              onClick={onCollapsePanel}
              title="Collapse Explorer"
              aria-label="Collapse Explorer"
              className="flex h-6 w-6 items-center justify-center rounded-md text-sm text-slate-400 transition hover:bg-[#1a2030] hover:text-white"
            >
              ×
            </button>
          )}
        </div>
      </div>

      {/* Search */}
      <div className="px-3 pb-2.5">
        <div className="relative flex items-center">
          <svg
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
            className="pointer-events-none absolute left-2.5 h-3.5 w-3.5 text-slate-500"
            aria-hidden="true"
          >
            <circle cx="11" cy="11" r="8" />
            <line x1="21" y1="21" x2="16.65" y2="16.65" />
          </svg>
          <input
            type="text"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Search files..."
            aria-label="Search workspace files"
            className="w-full rounded-lg border border-[#222736] bg-[#0d111a] py-1.5 pr-2.5 pl-8 text-xs text-slate-200 placeholder-slate-500 focus:border-indigo-500 focus:outline-none"
          />
        </div>
      </div>

      {/* New File Form */}
      {isAdding && (
        <form
          onSubmit={handleCreateSubmit}
          className="mx-3 mb-2 space-y-1.5 rounded-lg border border-[#2a3247] bg-[#0d111a] p-2"
        >
          <input
            type="text"
            value={newFilePath}
            onChange={(e) => setNewFilePath(e.target.value)}
            placeholder="e.g., utils.py or index.html"
            className="w-full rounded border border-[#283045] bg-[#121620] px-2 py-1 font-mono text-[11px] text-slate-100 placeholder-slate-500 focus:border-indigo-500 focus:outline-none"
            autoFocus
          />
          {createError && <p className="text-[11px] text-rose-400">{createError}</p>}
          <div className="flex justify-end gap-1.5">
            <button
              type="button"
              onClick={() => {
                setIsAdding(false);
                setCreateError(null);
              }}
              className="rounded border border-[#283045] px-2 py-0.5 text-[11px] text-slate-300"
            >
              Cancel
            </button>
            <button
              type="submit"
              className="rounded bg-indigo-600 px-2 py-0.5 text-[11px] font-medium text-white hover:bg-indigo-500"
            >
              Create
            </button>
          </div>
        </form>
      )}

      {/* File Tree */}
      <div className="flex-1 overflow-y-auto px-2 pb-2">
        {error && <p className="px-2 py-1.5 text-xs text-rose-300">{error}</p>}

        {isLoading && files.length === 0 ? (
          <p className="px-2 py-2 text-xs text-slate-400">Loading files...</p>
        ) : (
          <div>
            {/* Root folder row */}
            <button
              type="button"
              onClick={() => setIsRootExpanded((v) => !v)}
              className="flex w-full items-center gap-1.5 rounded-md px-2 py-1 text-left text-xs font-medium text-slate-200 hover:bg-[#171d2d]"
            >
              <svg
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                className={`h-3 w-3 shrink-0 text-slate-400 transition-transform ${
                  isRootExpanded ? "rotate-90" : ""
                }`}
                aria-hidden="true"
              >
                <polyline points="9 18 15 12 9 6" />
              </svg>
              <svg
                viewBox="0 0 24 24"
                fill="currentColor"
                className="h-3.5 w-3.5 shrink-0 text-slate-400"
                aria-hidden="true"
              >
                <path d="M10 4H4a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-8l-2-2z" />
              </svg>
              <span className="truncate">{projectName}</span>
            </button>

            {isRootExpanded && (
              <div className="mt-0.5 space-y-0.5">
                {treeNodes.length === 0 ? (
                  <p className="px-5 py-2 text-[11px] text-slate-500">
                    {files.length === 0
                      ? "Workspace is empty."
                      : "No files match search."}
                  </p>
                ) : (
                  treeNodes.map((node) => renderNode(node, 1))
                )}
              </div>
            )}
          </div>
        )}
      </div>
    </section>
  );
}
