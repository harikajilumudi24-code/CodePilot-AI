import { useState } from "react";
import type { AgentRun, Project, WorkspaceFileSummary } from "../../types/api";
import { isRunActive } from "../../types/api";
import { FileExplorer } from "../workspace/FileExplorer";
import { RunHistoryPanel } from "../workspace/RunHistoryPanel";

interface ProjectSidebarProps {
  projects: Project[];
  selectedProjectId: string | null;
  isLoadingProjects: boolean;
  onSelectProject: (projectId: string) => void;
  onOpenCreateModal: () => void;
  onDeleteProject: (projectId: string) => void;
  files: WorkspaceFileSummary[];
  selectedFilePath: string | null;
  dirtyPaths: ReadonlySet<string>;
  isLoadingFiles: boolean;
  filesError: string | null;
  onSelectFile: (path: string) => void;
  onCreateFile: (path: string) => Promise<void>;
  onDeleteFile: (path: string) => Promise<void>;
  onRefreshFiles: () => void;
  runs: AgentRun[];
  selectedRunId: string | null;
  isLoadingRuns: boolean;
  runsError: string | null;
  cancellingRunId: string | null;
  onSelectRun: (runId: string) => void;
  onCancelRun: (runId: string) => void;
  onRefreshRuns: () => void;
  isOpenMobile: boolean;
  onCloseMobile: () => void;
}

type SidebarTab = "files" | "runs";

export function ProjectSidebar({
  projects,
  selectedProjectId,
  isLoadingProjects,
  onSelectProject,
  onOpenCreateModal,
  onDeleteProject,
  files,
  selectedFilePath,
  dirtyPaths,
  isLoadingFiles,
  filesError,
  onSelectFile,
  onCreateFile,
  onDeleteFile,
  onRefreshFiles,
  runs,
  selectedRunId,
  isLoadingRuns,
  runsError,
  cancellingRunId,
  onSelectRun,
  onCancelRun,
  onRefreshRuns,
  isOpenMobile,
  onCloseMobile,
}: ProjectSidebarProps) {
  const [activeTab, setActiveTab] = useState<SidebarTab>("files");
  const hasActiveRun = runs.some((run) => isRunActive(run.status));

  return (
    <>
      {isOpenMobile && (
        <div
          onClick={onCloseMobile}
          className="fixed inset-0 z-30 bg-slate-950/70 backdrop-blur-xs lg:hidden"
        />
      )}

      <aside
        className={`fixed inset-y-12 left-0 z-40 flex w-76 shrink-0 flex-col border-r border-slate-800 bg-slate-900/95 transition-transform lg:static lg:inset-auto lg:z-auto lg:translate-x-0 ${
          isOpenMobile ? "translate-x-0" : "-translate-x-full"
        }`}
      >
        {/* Top: Project Dashboard */}
        <div className="flex max-h-64 flex-col border-b border-slate-800">
          <div className="flex items-center justify-between border-b border-slate-800 px-3 py-2.5">
            <h2 className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
              Projects ({projects.length})
            </h2>
            <button
              type="button"
              onClick={onOpenCreateModal}
              className="rounded-md bg-indigo-600 px-2 py-1 text-[11px] font-medium text-white transition hover:bg-indigo-500"
            >
              + New Project
            </button>
          </div>

          <div className="flex-1 overflow-y-auto p-1.5">
            {isLoadingProjects ? (
              <div className="px-3 py-4 text-center text-xs text-slate-400">
                Loading projects...
              </div>
            ) : projects.length === 0 ? (
              <div className="rounded-lg border border-dashed border-slate-800 p-3 text-center">
                <p className="text-xs font-medium text-slate-300">No projects yet</p>
                <p className="mt-1 text-[11px] text-slate-500">
                  Create a project to open the agent workspace.
                </p>
              </div>
            ) : (
              <ul className="space-y-1">
                {projects.map((project) => {
                  const isSelected = project.id === selectedProjectId;
                  return (
                    <li key={project.id}>
                      <div
                        className={`group flex items-start justify-between rounded-md border px-2.5 py-2 transition ${
                          isSelected
                            ? "border-indigo-500/50 bg-indigo-500/15"
                            : "border-transparent hover:border-slate-800 hover:bg-slate-800/50"
                        }`}
                      >
                        <button
                          type="button"
                          onClick={() => {
                            onSelectProject(project.id);
                            onCloseMobile();
                          }}
                          className="min-w-0 flex-1 text-left"
                        >
                          <div className="flex items-center justify-between gap-2">
                            <p className="truncate text-xs font-medium text-slate-100">
                              {project.name}
                            </p>
                            <span className="shrink-0 rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-slate-300">
                              {project.runtime}
                            </span>
                          </div>
                          {project.description && (
                            <p className="mt-0.5 truncate text-[11px] text-slate-400">
                              {project.description}
                            </p>
                          )}
                        </button>

                        <button
                          type="button"
                          onClick={() => onDeleteProject(project.id)}
                          title="Delete project"
                          className="ml-1.5 shrink-0 rounded px-1.5 py-0.5 text-[10px] text-slate-500 opacity-0 transition hover:bg-rose-500/15 hover:text-rose-400 group-hover:opacity-100"
                        >
                          Del
                        </button>
                      </div>
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
        </div>

        {/* Bottom: Explorer & Run History Tabs */}
        {selectedProjectId ? (
          <div className="flex min-h-0 flex-1 flex-col">
            <div className="grid grid-cols-2 border-b border-slate-800 bg-slate-950/40">
              <button
                type="button"
                onClick={() => setActiveTab("files")}
                className={`border-b-2 py-2 text-xs font-medium transition ${
                  activeTab === "files"
                    ? "border-indigo-500 text-indigo-300"
                    : "border-transparent text-slate-400 hover:text-slate-200"
                }`}
              >
                Explorer ({files.length})
              </button>
              <button
                type="button"
                onClick={() => setActiveTab("runs")}
                className={`flex items-center justify-center gap-1.5 border-b-2 py-2 text-xs font-medium transition ${
                  activeTab === "runs"
                    ? "border-indigo-500 text-indigo-300"
                    : "border-transparent text-slate-400 hover:text-slate-200"
                }`}
              >
                {hasActiveRun && (
                  <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-indigo-400" />
                )}
                Runs ({runs.length})
              </button>
            </div>

            {activeTab === "files" ? (
              <FileExplorer
                files={files}
                selectedPath={selectedFilePath}
                dirtyPaths={dirtyPaths}
                isLoading={isLoadingFiles}
                error={filesError}
                onSelectFile={(path) => {
                  onSelectFile(path);
                  onCloseMobile();
                }}
                onCreateFile={onCreateFile}
                onDeleteFile={onDeleteFile}
                onRefresh={onRefreshFiles}
              />
            ) : (
              <RunHistoryPanel
                runs={runs}
                selectedRunId={selectedRunId}
                isLoading={isLoadingRuns}
                error={runsError}
                cancellingRunId={cancellingRunId}
                onSelectRun={(runId) => {
                  onSelectRun(runId);
                  onCloseMobile();
                }}
                onCancelRun={onCancelRun}
                onRefresh={onRefreshRuns}
              />
            )}
          </div>
        ) : (
          <div className="flex flex-1 items-center justify-center p-4 text-center text-xs text-slate-500">
            Select a project above to inspect files and runs.
          </div>
        )}
      </aside>
    </>
  );
}
