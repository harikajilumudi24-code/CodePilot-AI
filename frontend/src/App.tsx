import { useCallback, useEffect, useState } from "react";
import { Header, type TopNavSection } from "./components/layout/Header";
import { CreateProjectModal } from "./components/projects/CreateProjectModal";
import { EditProjectModal } from "./components/projects/EditProjectModal";
import { ProjectsManagerModal } from "./components/projects/ProjectsManagerModal";
import {
  ProjectWorkspace,
  type BottomTab,
} from "./components/workspace/ProjectWorkspace";
import { RecentRunsModal } from "./components/workspace/RecentRunsModal";
import { useProjectWorkspace } from "./hooks/useProjectWorkspace";
import { fetchHealth } from "./services/healthService";
import {
  createProject,
  deleteProject,
  listProjects,
  updateProject,
} from "./services/projectService";
import type {
  HealthResponse,
  Project,
  ProjectCreateInput,
  ProjectUpdateInput,
} from "./types/api";

export function App() {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);
  const [isCheckingHealth, setIsCheckingHealth] = useState(true);

  const [projects, setProjects] = useState<Project[]>([]);
  const [selectedProjectId, setSelectedProjectId] = useState<string | null>(null);
  const [isLoadingProjects, setIsLoadingProjects] = useState(true);
  const [projectsError, setProjectsError] = useState<string | null>(null);

  const [activeNav, setActiveNav] = useState<TopNavSection>("home");
  const [isCreateModalOpen, setIsCreateModalOpen] = useState(false);
  const [isEditModalOpen, setIsEditModalOpen] = useState(false);
  const [isProjectsModalOpen, setIsProjectsModalOpen] = useState(false);
  const [isRecentModalOpen, setIsRecentModalOpen] = useState(false);
  const [isSidebarOpenMobile, setIsSidebarOpenMobile] = useState(false);
  const [requestedBottomTab, setRequestedBottomTab] = useState<BottomTab | null>(
    null,
  );

  const workspace = useProjectWorkspace(selectedProjectId);

  const loadHealth = useCallback(async () => {
    setIsCheckingHealth(true);
    setHealthError(null);
    try {
      const data = await fetchHealth();
      setHealth(data);
    } catch (err) {
      setHealth(null);
      setHealthError(err instanceof Error ? err.message : "Health check failed");
    } finally {
      setIsCheckingHealth(false);
    }
  }, []);

  const loadProjects = useCallback(async () => {
    setIsLoadingProjects(true);
    setProjectsError(null);
    try {
      const data = await listProjects();
      setProjects(data.items);
      setSelectedProjectId((current) => {
        if (current && data.items.some((item) => item.id === current)) {
          return current;
        }
        return data.items[0]?.id ?? null;
      });
    } catch (err) {
      setProjectsError(
        err instanceof Error ? err.message : "Failed to load projects",
      );
    } finally {
      setIsLoadingProjects(false);
    }
  }, []);

  useEffect(() => {
    void loadHealth();
    void loadProjects();
  }, [loadHealth, loadProjects]);

  const handleCreateProject = async (payload: ProjectCreateInput) => {
    const created = await createProject(payload);
    setProjects((prev) => [created, ...prev]);
    setSelectedProjectId(created.id);
  };

  const handleUpdateProject = async (
    projectId: string,
    payload: ProjectUpdateInput,
  ) => {
    const updated = await updateProject(projectId, payload);
    setProjects((prev) =>
      prev.map((item) => (item.id === projectId ? updated : item)),
    );
  };

  const handleDeleteProject = async (projectId: string) => {
    try {
      await deleteProject(projectId);
      setProjects((prev) => {
        const remaining = prev.filter((item) => item.id !== projectId);
        if (selectedProjectId === projectId) {
          setSelectedProjectId(remaining[0]?.id ?? null);
        }
        return remaining;
      });
    } catch (err) {
      setProjectsError(
        err instanceof Error ? err.message : "Failed to delete project",
      );
    }
  };

  const handleSelectNav = (section: TopNavSection) => {
    setActiveNav(section);
    if (section === "home") {
      setIsProjectsModalOpen(false);
      setIsRecentModalOpen(false);
      setIsEditModalOpen(false);
      return;
    }
    if (section === "projects") {
      setIsProjectsModalOpen(true);
      return;
    }
    if (section === "recent") {
      setIsRecentModalOpen(true);
      return;
    }
    if (section === "settings") {
      if (selectedProjectId) {
        setIsEditModalOpen(true);
      } else {
        setIsProjectsModalOpen(true);
      }
    }
  };

  const selectedProject =
    projects.find((item) => item.id === selectedProjectId) ?? null;

  return (
    <div className="flex h-screen flex-col overflow-hidden bg-[#0b0e14] text-slate-100">
      <Header
        health={health}
        healthError={healthError}
        isCheckingHealth={isCheckingHealth}
        selectedProject={selectedProject}
        activeNav={activeNav}
        onSelectNav={handleSelectNav}
        onRefreshHealth={() => void loadHealth()}
        onToggleSidebar={() => setIsSidebarOpenMobile((prev) => !prev)}
      />

      {projectsError && (
        <div className="border-b border-rose-500/30 bg-rose-500/10 px-4 py-1.5 text-xs text-rose-300">
          API Warning: {projectsError}
        </div>
      )}

      <ProjectWorkspace
        project={selectedProject}
        supportedRuntimes={health?.supported_runtimes ?? []}
        onOpenCreateModal={() => setIsCreateModalOpen(true)}
        onOpenSettingsModal={() => setIsEditModalOpen(true)}
        files={workspace.files}
        isLoadingFiles={workspace.isLoadingFiles}
        filesError={workspace.filesError}
        openTabs={workspace.openTabs}
        selectedFilePath={workspace.selectedFilePath}
        selectedFileLanguage={workspace.selectedFileLanguage}
        editorContent={workspace.currentEditorContent}
        dirtyPathSet={workspace.dirtyPathSet}
        isCurrentFileDirty={workspace.isCurrentFileDirty}
        diskUpdatedWhileDirty={workspace.isCurrentDiskUpdatedWhileDirty}
        isLoadingFileContent={workspace.isLoadingFileContent}
        isSavingFile={workspace.isSavingFile}
        saveMessage={workspace.saveMessage}
        editorError={workspace.editorError}
        onSelectFile={workspace.handleSelectFile}
        onCloseTab={workspace.handleCloseTab}
        onCreateFile={workspace.handleCreateFile}
        onDeleteFile={workspace.handleDeleteFile}
        onChangeEditorContent={workspace.handleChangeEditorContent}
        onSaveFile={workspace.handleSaveFile}
        onDiscardChanges={workspace.handleDiscardChanges}
        onReloadFromServer={workspace.handleReloadFromServer}
        runConfig={workspace.runConfig}
        onUpdateRunConfig={workspace.setRunConfig}
        onRunSelectedFile={workspace.handleRunSelectedFile}
        onRunPytest={workspace.handleRunPytest}
        terminalLogs={workspace.terminalLogs}
        projectExecutions={workspace.projectExecutions}
        isRunningSandbox={workspace.isRunningSandbox}
        sandboxError={workspace.sandboxError}
        runs={workspace.runs}
        activeRun={workspace.activeRun}
        selectedRunDetail={workspace.selectedRunDetail}
        isLoadingRuns={workspace.isLoadingRuns}
        runsError={workspace.runsError}
        isLoadingRunDetail={workspace.isLoadingRunDetail}
        runDetailError={workspace.runDetailError}
        isStartingRun={workspace.isStartingRun}
        startRunError={workspace.startRunError}
        cancellingRunId={workspace.cancellingRunId}
        onSelectRun={workspace.handleSelectRun}
        onStartRun={workspace.handleStartRun}
        onCancelRun={workspace.handleCancelRun}
        onRefreshRuns={workspace.refreshRuns}
        webServerStatus={workspace.webServerStatus}
        webServerAction={workspace.webServerAction}
        webPreviewReloadKey={workspace.webPreviewReloadKey}
        canStartWebServer={workspace.canStartWebServer}
        onStartWebServer={workspace.handleStartWebServer}
        onStopWebServer={workspace.handleStopWebServer}
        onRestartWebServer={workspace.handleRestartWebServer}
        onRefreshWebLogs={workspace.handleRefreshWebLogs}
        htmlFiles={workspace.htmlFiles}
        selectedPreviewPath={workspace.selectedPreviewPath}
        previewSrcDoc={workspace.previewSrcDoc}
        previewSourceLabel={workspace.previewSourceLabel}
        isLoadingPreview={workspace.isLoadingPreview}
        previewError={workspace.previewError}
        onRefreshPreview={workspace.refreshPreview}
        onSelectPreviewPath={workspace.refreshPreview}
        requestedBottomTab={requestedBottomTab}
        onConsumeRequestedBottomTab={() => setRequestedBottomTab(null)}
        isMobileSidebarOpen={isSidebarOpenMobile}
        onCloseMobileSidebar={() => setIsSidebarOpenMobile(false)}
      />

      <ProjectsManagerModal
        isOpen={isProjectsModalOpen}
        projects={projects}
        selectedProjectId={selectedProjectId}
        isLoading={isLoadingProjects}
        error={projectsError}
        onClose={() => {
          setIsProjectsModalOpen(false);
          setActiveNav("home");
        }}
        onSelectProject={(projectId) => setSelectedProjectId(projectId)}
        onOpenCreateModal={() => setIsCreateModalOpen(true)}
        onDeleteProject={handleDeleteProject}
      />

      <RecentRunsModal
        isOpen={isRecentModalOpen}
        projectName={selectedProject?.name ?? null}
        runs={workspace.runs}
        executions={workspace.projectExecutions}
        selectedRunId={workspace.selectedRunDetail?.id ?? null}
        onClose={() => {
          setIsRecentModalOpen(false);
          setActiveNav("home");
        }}
        onSelectRun={workspace.handleSelectRun}
        onOpenExecutionTab={() => setRequestedBottomTab("history")}
      />

      <CreateProjectModal
        isOpen={isCreateModalOpen}
        supportedRuntimes={health?.supported_runtimes ?? []}
        onClose={() => setIsCreateModalOpen(false)}
        onCreate={handleCreateProject}
      />

      <EditProjectModal
        isOpen={isEditModalOpen}
        project={selectedProject}
        onClose={() => {
          setIsEditModalOpen(false);
          setActiveNav("home");
        }}
        onSave={handleUpdateProject}
      />
    </div>
  );
}

export default App;
