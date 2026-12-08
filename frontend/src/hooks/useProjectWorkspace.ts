import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  executeProjectCode,
  getWebServerLogs,
  getWebServerStatus,
  listProjectExecutions,
  restartWebServer,
  startWebServer,
  stopWebServer,
} from "../services/executionService";
import {
  createWorkspaceFile,
  deleteWorkspaceFile,
  listWorkspaceFiles,
  readWorkspaceFile,
  saveWorkspaceFile,
} from "../services/fileService";
import {
  cancelAgentRun,
  getAgentRunDetail,
  listAgentRuns,
  startAgentRun,
} from "../services/runService";
import {
  isRunActive,
  type AgentRun,
  type AgentRunDetail,
  type ExecutionLog,
  type RunConfiguration,
  type WebServerStatus,
  type WorkspaceFileSummary,
} from "../types/api";
import {
  buildPreviewHtmlDocument,
  looksLikeHtmlDocument,
  parseProgramArgs,
  sortExecutionLogs,
  toEnvVarsRecord,
} from "../utils/runUtils";

const POLL_INTERVAL_MS = 1750;

const DEFAULT_RUN_CONFIG: RunConfiguration = {
  argsText: "",
  stdinData: "",
  envVars: [],
  mode: "script",
};

function isAbortError(err: unknown): boolean {
  return err instanceof DOMException && err.name === "AbortError";
}

export function useProjectWorkspace(projectId: string | null) {
  const [files, setFiles] = useState<WorkspaceFileSummary[]>([]);
  const [isLoadingFiles, setIsLoadingFiles] = useState(false);
  const [filesError, setFilesError] = useState<string | null>(null);

  const [openTabs, setOpenTabs] = useState<string[]>([]);
  const [selectedFilePath, setSelectedFilePath] = useState<string | null>(null);
  const [serverContents, setServerContents] = useState<Record<string, string>>({});
  const [fileLanguages, setFileLanguages] = useState<Record<string, string>>({});
  const [isLoadingFileContent, setIsLoadingFileContent] = useState(false);
  const [editorError, setEditorError] = useState<string | null>(null);
  const [isSavingFile, setIsSavingFile] = useState(false);
  const [saveMessage, setSaveMessage] = useState<string | null>(null);

  // Unsaved editor buffers keyed by file path so agent updates never overwrite edits
  const [dirtyBuffers, setDirtyBuffers] = useState<Record<string, string>>({});
  const [diskUpdatedPaths, setDiskUpdatedPaths] = useState<Record<string, boolean>>({});
  const loadedShaRef = useRef<Record<string, string>>({});
  const dirtyBuffersRef = useRef<Record<string, string>>({});
  dirtyBuffersRef.current = dirtyBuffers;

  const [runConfig, setRunConfig] = useState<RunConfiguration>(DEFAULT_RUN_CONFIG);

  const [runs, setRuns] = useState<AgentRun[]>([]);
  const [isLoadingRuns, setIsLoadingRuns] = useState(false);
  const [runsError, setRunsError] = useState<string | null>(null);

  const [selectedRunDetail, setSelectedRunDetail] = useState<AgentRunDetail | null>(null);
  const [isLoadingRunDetail, setIsLoadingRunDetail] = useState(false);
  const [runDetailError, setRunDetailError] = useState<string | null>(null);

  const [isStartingRun, setIsStartingRun] = useState(false);
  const [startRunError, setStartRunError] = useState<string | null>(null);
  const [cancellingRunId, setCancellingRunId] = useState<string | null>(null);
  const [pendingCancelRunId, setPendingCancelRunId] = useState<string | null>(null);

  const [projectExecutions, setProjectExecutions] = useState<ExecutionLog[]>([]);
  const [isRunningSandbox, setIsRunningSandbox] = useState(false);
  const [sandboxError, setSandboxError] = useState<string | null>(null);

  // Managed web server state
  const [webServerStatus, setWebServerStatus] = useState<WebServerStatus | null>(null);
  const [webServerAction, setWebServerAction] = useState<
    "starting" | "stopping" | "restarting" | null
  >(null);
  const [webPreviewReloadKey, setWebPreviewReloadKey] = useState(0);

  // Live preview state
  const [selectedPreviewPath, setSelectedPreviewPath] = useState<string | null>(null);
  const [previewSrcDoc, setPreviewSrcDoc] = useState<string | null>(null);
  const [previewSourceLabel, setPreviewSourceLabel] = useState<string | null>(null);
  const [isLoadingPreview, setIsLoadingPreview] = useState(false);
  const [previewError, setPreviewError] = useState<string | null>(null);

  const projectAbortRef = useRef<AbortController | null>(null);
  const lastKnownFileCountRef = useRef<number>(-1);
  const pendingCancelRunIdRef = useRef<string | null>(null);
  pendingCancelRunIdRef.current = pendingCancelRunId;

  const loadFileContent = useCallback(
    async (targetProjectId: string, path: string, signal?: AbortSignal) => {
      setIsLoadingFileContent(true);
      setEditorError(null);
      setSaveMessage(null);
      try {
        const data = await readWorkspaceFile(targetProjectId, path, signal);
        if (signal?.aborted) {
          return;
        }
        loadedShaRef.current[path] = data.sha256;
        setServerContents((prev) => ({ ...prev, [path]: data.content }));
        setFileLanguages((prev) => ({ ...prev, [path]: data.language }));
        setDiskUpdatedPaths((prev) => {
          if (!prev[path]) {
            return prev;
          }
          const next = { ...prev };
          delete next[path];
          return next;
        });
      } catch (err) {
        if (!isAbortError(err)) {
          setEditorError(err instanceof Error ? err.message : "Failed to read file.");
        }
      } finally {
        if (!signal?.aborted) {
          setIsLoadingFileContent(false);
        }
      }
    },
    [],
  );

  const refreshFiles = useCallback(
    async (targetProjectId: string, signal?: AbortSignal) => {
      setIsLoadingFiles(true);
      setFilesError(null);
      try {
        const res = await listWorkspaceFiles(targetProjectId, signal);
        if (signal?.aborted) {
          return;
        }
        setFiles(res.files);
        const existingSet = new Set(res.files.map((f) => f.path));

        // Keep open tabs aligned with existing files (retaining dirty tabs)
        setOpenTabs((prevTabs) => {
          const filtered = prevTabs.filter(
            (p) => existingSet.has(p) || Object.prototype.hasOwnProperty.call(dirtyBuffersRef.current, p),
          );
          if (filtered.length > 0) {
            return filtered;
          }
          if (res.files.length > 0) {
            const preferred =
              res.files.find((f) => f.path === "main.py")?.path ?? res.files[0].path;
            return [preferred];
          }
          return [];
        });

        // Refresh open clean tabs whose SHA changed
        for (const meta of res.files) {
          const prevSha = loadedShaRef.current[meta.path];
          if (prevSha && prevSha !== meta.sha256) {
            const isDirty = Object.prototype.hasOwnProperty.call(
              dirtyBuffersRef.current,
              meta.path,
            );
            if (isDirty) {
              setDiskUpdatedPaths((prev) => ({ ...prev, [meta.path]: true }));
            } else {
              void loadFileContent(targetProjectId, meta.path, signal);
            }
          }
        }

        setSelectedFilePath((currentPath) => {
          if (currentPath && existingSet.has(currentPath)) {
            if (!loadedShaRef.current[currentPath] && !Object.prototype.hasOwnProperty.call(dirtyBuffersRef.current, currentPath)) {
              void loadFileContent(targetProjectId, currentPath, signal);
            }
            return currentPath;
          }
          if (res.files.length > 0) {
            const preferred =
              res.files.find((f) => f.path === "main.py")?.path ?? res.files[0].path;
            if (!Object.prototype.hasOwnProperty.call(dirtyBuffersRef.current, preferred)) {
              void loadFileContent(targetProjectId, preferred, signal);
            }
            return preferred;
          }
          return null;
        });
      } catch (err) {
        if (!isAbortError(err)) {
          setFilesError(err instanceof Error ? err.message : "Failed to load files.");
        }
      } finally {
        if (!signal?.aborted) {
          setIsLoadingFiles(false);
        }
      }
    },
    [loadFileContent],
  );

  const refreshRunDetail = useCallback(
    async (targetProjectId: string, runId: string, signal?: AbortSignal, silent = false) => {
      if (!silent) {
        setIsLoadingRunDetail(true);
      }
      setRunDetailError(null);
      try {
        const detail = await getAgentRunDetail(targetProjectId, runId, signal);
        if (signal?.aborted) {
          return null;
        }
        setSelectedRunDetail(detail);
        setRuns((prev) => {
          const exists = prev.some((item) => item.id === detail.id);
          if (!exists) {
            return [detail, ...prev];
          }
          return prev.map((item) => (item.id === detail.id ? detail : item));
        });

        // Pre-populate runConfig args/mode from Planner config if user hasn't customized argsText
        const planArgs = detail.plan_json?.execution?.args;
        const planMode = detail.plan_json?.execution?.mode;
        if (planMode === "web" || (planArgs && planArgs.length > 0)) {
          setRunConfig((prev) =>
            prev.argsText.trim() === ""
              ? {
                  ...prev,
                  argsText: planArgs ? planArgs.join(" ") : prev.argsText,
                  mode: planMode ?? prev.mode,
                }
              : prev,
          );
        }
        return detail;
      } catch (err) {
        if (!isAbortError(err)) {
          setRunDetailError(err instanceof Error ? err.message : "Failed to load run details.");
        }
        return null;
      } finally {
        if (!signal?.aborted && !silent) {
          setIsLoadingRunDetail(false);
        }
      }
    },
    [],
  );

  const refreshRuns = useCallback(
    async (targetProjectId: string, signal?: AbortSignal, autoSelectLatest = false) => {
      setIsLoadingRuns(true);
      setRunsError(null);
      try {
        const res = await listAgentRuns(targetProjectId, 30, 0, signal);
        if (signal?.aborted) {
          return;
        }
        setRuns(res.items);
        if (autoSelectLatest && res.items.length > 0) {
          const active = res.items.find((r) => isRunActive(r.status)) ?? res.items[0];
          await refreshRunDetail(targetProjectId, active.id, signal);
        }
      } catch (err) {
        if (!isAbortError(err)) {
          setRunsError(err instanceof Error ? err.message : "Failed to load run history.");
        }
      } finally {
        if (!signal?.aborted) {
          setIsLoadingRuns(false);
        }
      }
    },
    [refreshRunDetail],
  );

  const refreshExecutions = useCallback(
    async (targetProjectId: string, signal?: AbortSignal) => {
      try {
        const res = await listProjectExecutions(targetProjectId, 30, 0, signal);
        if (!signal?.aborted) {
          setProjectExecutions(res.items);
        }
      } catch {
        // Non-fatal; run logs are also returned in AgentRunDetail
      }
    },
    [],
  );

  const refreshWebStatus = useCallback(
    async (targetProjectId: string, signal?: AbortSignal) => {
      try {
        const status = await getWebServerStatus(targetProjectId, signal);
        if (!signal?.aborted) {
          setWebServerStatus(status);
        }
        return status;
      } catch {
        return null;
      }
    },
    [],
  );

  // Reset & load when switching projects
  useEffect(() => {
    loadedShaRef.current = {};
    setFiles([]);
    setFilesError(null);
    setOpenTabs([]);
    setSelectedFilePath(null);
    setServerContents({});
    setFileLanguages({});
    setEditorError(null);
    setSaveMessage(null);
    setDirtyBuffers({});
    setDiskUpdatedPaths({});
    setRunConfig(DEFAULT_RUN_CONFIG);
    setRuns([]);
    setRunsError(null);
    setSelectedRunDetail(null);
    setRunDetailError(null);
    setStartRunError(null);
    setCancellingRunId(null);
    setPendingCancelRunId(null);
    setProjectExecutions([]);
    setSandboxError(null);
    setWebServerStatus(null);
    setWebServerAction(null);
    setWebPreviewReloadKey(0);
    setSelectedPreviewPath(null);
    setPreviewSrcDoc(null);
    setPreviewSourceLabel(null);
    setPreviewError(null);

    if (projectAbortRef.current) {
      projectAbortRef.current.abort();
      projectAbortRef.current = null;
    }
    lastKnownFileCountRef.current = -1;

    if (!projectId) {
      return;
    }

    const controller = new AbortController();
    projectAbortRef.current = controller;
    void refreshFiles(projectId, controller.signal);
    void refreshRuns(projectId, controller.signal, true);
    void refreshExecutions(projectId, controller.signal);
    void refreshWebStatus(projectId, controller.signal);

    return () => {
      controller.abort();
      if (projectAbortRef.current === controller) {
        projectAbortRef.current = null;
      }
    };
  }, [projectId, refreshExecutions, refreshFiles, refreshRuns, refreshWebStatus]);

  // Determine which run (if any) needs active REST polling
  const activePollingRunId = useMemo(() => {
    if (selectedRunDetail && isRunActive(selectedRunDetail.status)) {
      return selectedRunDetail.id;
    }
    if (pendingCancelRunId) {
      return pendingCancelRunId;
    }
    const activeInList = runs.find((r) => isRunActive(r.status));
    return activeInList?.id ?? null;
  }, [pendingCancelRunId, runs, selectedRunDetail]);

  // Chained REST polling every 1.75s while a run is active; stops on terminal state or unmount
  useEffect(() => {
    if (!projectId || !activePollingRunId) {
      return;
    }

    let cancelled = false;
    let timerId: number | undefined;
    const pollController = new AbortController();

    const pollOnce = async () => {
      if (cancelled) {
        return;
      }
      const detail = await getAgentRunDetail(projectId, activePollingRunId, pollController.signal).catch(
        (err) => {
          if (!isAbortError(err)) {
            setRunDetailError(err instanceof Error ? err.message : "Polling error.");
          }
          return null;
        },
      );

      if (cancelled || !detail) {
        return;
      }

      setRuns((prev) => {
        const exists = prev.some((item) => item.id === detail.id);
        return exists
          ? prev.map((item) => (item.id === detail.id ? detail : item))
          : [detail, ...prev];
      });

      setSelectedRunDetail((current) =>
        current === null || current.id === detail.id ? detail : current,
      );

      const projectSignal = projectAbortRef.current?.signal;
      if (detail.files.length !== lastKnownFileCountRef.current) {
        lastKnownFileCountRef.current = detail.files.length;
        void refreshFiles(projectId, projectSignal);
      }

      const stillActive = isRunActive(detail.status);
      if (detail.current_stage === "executing" || detail.current_stage === "testing") {
        void refreshWebStatus(projectId, projectSignal);
      }
      if (!stillActive) {
        if (pendingCancelRunIdRef.current === detail.id) {
          setPendingCancelRunId(null);
        }
        void refreshFiles(projectId, projectSignal);
        void refreshRuns(projectId, projectSignal, false);
        void refreshExecutions(projectId, projectSignal);
        void refreshWebStatus(projectId, projectSignal).then((st) => {
          if (st?.status === "running") {
            setWebPreviewReloadKey((k) => k + 1);
          }
        });
        return;
      }

      if (!cancelled) {
        timerId = window.setTimeout(() => {
          void pollOnce();
        }, POLL_INTERVAL_MS);
      }
    };

    timerId = window.setTimeout(() => {
      void pollOnce();
    }, POLL_INTERVAL_MS);

    return () => {
      cancelled = true;
      pollController.abort();
      if (timerId !== undefined) {
        window.clearTimeout(timerId);
      }
    };
  }, [
    activePollingRunId,
    projectId,
    refreshExecutions,
    refreshFiles,
    refreshRuns,
    refreshWebStatus,
  ]);

  const htmlFiles = useMemo(
    () =>
      files.filter((f) => {
        const lower = f.path.toLowerCase();
        return lower.endsWith(".html") || lower.endsWith(".htm");
      }),
    [files],
  );

  // Combine run execution logs with manual sandbox runs (deduplicated by ID)
  const terminalLogs = useMemo(() => {
    const byId = new Map<string, ExecutionLog>();
    if (selectedRunDetail) {
      for (const log of selectedRunDetail.execution_logs) {
        byId.set(log.id, log);
      }
    }
    for (const log of projectExecutions) {
      if (!selectedRunDetail || log.run_id === null || log.run_id === selectedRunDetail.id) {
        byId.set(log.id, log);
      }
    }
    return sortExecutionLogs(Array.from(byId.values()));
  }, [projectExecutions, selectedRunDetail]);

  // Build live HTML preview from workspace HTML/CSS/JS files OR HTML stdout
  const refreshPreview = useCallback(
    async (explicitPath?: string | null) => {
      if (!projectId) {
        setPreviewSrcDoc(null);
        setPreviewSourceLabel(null);
        return;
      }

      const targetHtml =
        explicitPath ??
        selectedPreviewPath ??
        htmlFiles.find((f) => f.path === "index.html")?.path ??
        htmlFiles[0]?.path ??
        null;

      if (targetHtml && files.some((f) => f.path === targetHtml)) {
        setIsLoadingPreview(true);
        setPreviewError(null);
        try {
          const assetFiles = files.filter((f) => {
            const lower = f.path.toLowerCase();
            return (
              f.path === targetHtml ||
              lower.endsWith(".css") ||
              lower.endsWith(".js")
            );
          });
          const contentMap = new Map<string, string>();
          await Promise.all(
            assetFiles.map(async (meta) => {
              if (Object.prototype.hasOwnProperty.call(dirtyBuffersRef.current, meta.path)) {
                contentMap.set(meta.path, dirtyBuffersRef.current[meta.path]);
              } else {
                const res = await readWorkspaceFile(projectId, meta.path);
                contentMap.set(meta.path, res.content);
              }
            }),
          );
          const rawHtml = contentMap.get(targetHtml) ?? "";
          const doc = buildPreviewHtmlDocument(targetHtml, rawHtml, contentMap);
          setSelectedPreviewPath(targetHtml);
          setPreviewSrcDoc(doc);
          setPreviewSourceLabel(targetHtml);
        } catch (err) {
          setPreviewError(err instanceof Error ? err.message : "Failed to load preview.");
        } finally {
          setIsLoadingPreview(false);
        }
        return;
      }

      // Fallback: check if latest app_run execution emitted an HTML document to stdout
      const htmlLog = [...terminalLogs]
        .reverse()
        .find((log) => log.execution_type === "app_run" && looksLikeHtmlDocument(log.stdout));
      if (htmlLog) {
        setPreviewSrcDoc(htmlLog.stdout);
        setPreviewSourceLabel(`stdout (${htmlLog.command})`);
        setPreviewError(null);
        return;
      }

      setPreviewSrcDoc(null);
      setPreviewSourceLabel(null);
    },
    [files, htmlFiles, projectId, selectedPreviewPath, terminalLogs],
  );

  useEffect(() => {
    void refreshPreview();
  }, [refreshPreview]);

  const handleSelectFile = useCallback(
    (path: string) => {
      if (!projectId) {
        return;
      }
      setOpenTabs((prev) => (prev.includes(path) ? prev : [...prev, path]));
      setSelectedFilePath(path);
      setSaveMessage(null);
      setEditorError(null);
      if (
        !Object.prototype.hasOwnProperty.call(dirtyBuffersRef.current, path) &&
        !Object.prototype.hasOwnProperty.call(serverContents, path)
      ) {
        void loadFileContent(projectId, path);
      }
    },
    [loadFileContent, projectId, serverContents],
  );

  const handleCloseTab = useCallback(
    (path: string) => {
      setOpenTabs((prev) => {
        const idx = prev.indexOf(path);
        const next = prev.filter((item) => item !== path);
        setSelectedFilePath((current) => {
          if (current !== path) {
            return current;
          }
          if (next.length === 0) {
            return null;
          }
          const fallback = next[Math.min(idx, next.length - 1)];
          if (
            projectId &&
            !Object.prototype.hasOwnProperty.call(dirtyBuffersRef.current, fallback) &&
            !Object.prototype.hasOwnProperty.call(serverContents, fallback)
          ) {
            void loadFileContent(projectId, fallback);
          }
          return fallback;
        });
        return next;
      });
    },
    [loadFileContent, projectId, serverContents],
  );

  const handleChangeEditorContent = useCallback(
    (newValue: string) => {
      if (!selectedFilePath) {
        return;
      }
      const baseline = serverContents[selectedFilePath] ?? "";
      setSaveMessage(null);
      setDirtyBuffers((prev) => {
        if (newValue === baseline) {
          if (!Object.prototype.hasOwnProperty.call(prev, selectedFilePath)) {
            return prev;
          }
          const next = { ...prev };
          delete next[selectedFilePath];
          return next;
        }
        return { ...prev, [selectedFilePath]: newValue };
      });
    },
    [selectedFilePath, serverContents],
  );

  const handleSaveFile = useCallback(async () => {
    if (!projectId || !selectedFilePath) {
      return;
    }
    const contentToSave = Object.prototype.hasOwnProperty.call(
      dirtyBuffersRef.current,
      selectedFilePath,
    )
      ? dirtyBuffersRef.current[selectedFilePath]
      : serverContents[selectedFilePath] ?? "";

    setIsSavingFile(true);
    setEditorError(null);
    setSaveMessage(null);
    try {
      const saved = await saveWorkspaceFile(projectId, {
        path: selectedFilePath,
        content: contentToSave,
      });
      loadedShaRef.current[selectedFilePath] = saved.sha256;
      setServerContents((prev) => ({ ...prev, [selectedFilePath]: saved.content }));
      setFileLanguages((prev) => ({ ...prev, [selectedFilePath]: saved.language }));
      setDirtyBuffers((prev) => {
        const next = { ...prev };
        delete next[selectedFilePath];
        return next;
      });
      setDiskUpdatedPaths((prev) => {
        const next = { ...prev };
        delete next[selectedFilePath];
        return next;
      });
      setSaveMessage("All changes saved");
      await refreshFiles(projectId);
    } catch (err) {
      setEditorError(err instanceof Error ? err.message : "Failed to save file.");
    } finally {
      setIsSavingFile(false);
    }
  }, [projectId, refreshFiles, selectedFilePath, serverContents]);

  const handleDiscardChanges = useCallback(() => {
    if (!selectedFilePath || !projectId) {
      return;
    }
    setDirtyBuffers((prev) => {
      const next = { ...prev };
      delete next[selectedFilePath];
      return next;
    });
    setDiskUpdatedPaths((prev) => {
      const next = { ...prev };
      delete next[selectedFilePath];
      return next;
    });
    void loadFileContent(projectId, selectedFilePath);
  }, [loadFileContent, projectId, selectedFilePath]);

  const handleReloadFromServer = useCallback(async () => {
    if (!projectId || !selectedFilePath) {
      return;
    }
    setDirtyBuffers((prev) => {
      const next = { ...prev };
      delete next[selectedFilePath];
      return next;
    });
    await loadFileContent(projectId, selectedFilePath);
  }, [loadFileContent, projectId, selectedFilePath]);

  const handleCreateFile = useCallback(
    async (path: string) => {
      if (!projectId) {
        return;
      }
      const created = await createWorkspaceFile(projectId, {
        path,
        content: "",
        overwrite: false,
      });
      loadedShaRef.current[created.path] = created.sha256;
      setServerContents((prev) => ({ ...prev, [created.path]: created.content }));
      setFileLanguages((prev) => ({ ...prev, [created.path]: created.language }));
      setOpenTabs((prev) => (prev.includes(created.path) ? prev : [...prev, created.path]));
      setSelectedFilePath(created.path);
      await refreshFiles(projectId);
    },
    [projectId, refreshFiles],
  );

  const handleDeleteFile = useCallback(
    async (path: string) => {
      if (!projectId) {
        return;
      }
      await deleteWorkspaceFile(projectId, path);
      setDirtyBuffers((prev) => {
        const next = { ...prev };
        delete next[path];
        return next;
      });
      setServerContents((prev) => {
        const next = { ...prev };
        delete next[path];
        return next;
      });
      handleCloseTab(path);
      await refreshFiles(projectId);
    },
    [handleCloseTab, projectId, refreshFiles],
  );

  const handleStartRun = useCallback(
    async (prompt: string, maxDebugIterations: number) => {
      if (!projectId) {
        return;
      }
      setIsStartingRun(true);
      setStartRunError(null);
      try {
        const created = await startAgentRun(projectId, {
          prompt,
          max_debug_iterations: maxDebugIterations,
        });
        setRuns((prev) => [created, ...prev]);
        await refreshRunDetail(projectId, created.id);
      } catch (err) {
        setStartRunError(err instanceof Error ? err.message : "Failed to start agent run.");
      } finally {
        setIsStartingRun(false);
      }
    },
    [projectId, refreshRunDetail],
  );

  const handleSelectRun = useCallback(
    (runId: string) => {
      if (!projectId) {
        return;
      }
      void refreshRunDetail(projectId, runId);
    },
    [projectId, refreshRunDetail],
  );

  const handleCancelRun = useCallback(
    async (runId: string) => {
      if (!projectId) {
        return;
      }
      setCancellingRunId(runId);
      setStartRunError(null);
      try {
        const res = await cancelAgentRun(projectId, runId);
        setRuns((prev) => prev.map((item) => (item.id === res.id ? res : item)));
        if (!res.cancellation_completed) {
          setPendingCancelRunId(res.id);
        } else {
          setPendingCancelRunId(null);
        }
        await refreshRunDetail(projectId, runId, undefined, true);
      } catch (err) {
        setStartRunError(err instanceof Error ? err.message : "Failed to cancel run.");
      } finally {
        setCancellingRunId(null);
      }
    },
    [projectId, refreshRunDetail],
  );

  const handleRunSelectedFile = useCallback(
    async (overrideConfig?: RunConfiguration) => {
      if (!projectId || !selectedFilePath) {
        return;
      }
      const cfg = overrideConfig ?? runConfig;
      if (overrideConfig) {
        setRunConfig(overrideConfig);
      }

      const parsedArgs = parseProgramArgs(cfg.argsText);
      const envVarsRecord = toEnvVarsRecord(cfg.envVars);
      const effectiveMode =
        parsedArgs.length > 0 && cfg.mode === "script" ? "cli" : cfg.mode;

      setIsRunningSandbox(true);
      setSandboxError(null);
      if (effectiveMode === "web") {
        setWebServerAction("starting");
      }
      try {
        const log = await executeProjectCode(projectId, {
          execution_type: "app_run",
          entrypoint: selectedFilePath,
          args: parsedArgs,
          stdin_data: cfg.stdinData.length > 0 ? cfg.stdinData : null,
          env_vars: envVarsRecord,
          execution_mode: effectiveMode,
        });
        setProjectExecutions((prev) => [log, ...prev]);
        await refreshFiles(projectId);
        if (effectiveMode === "web") {
          await refreshWebStatus(projectId);
          setWebPreviewReloadKey((k) => k + 1);
        }
      } catch (err) {
        setSandboxError(err instanceof Error ? err.message : "Sandbox execution failed.");
      } finally {
        setIsRunningSandbox(false);
        if (effectiveMode === "web") {
          setWebServerAction(null);
        }
      }
    },
    [projectId, refreshFiles, refreshWebStatus, runConfig, selectedFilePath],
  );

  const resolvedWebEntrypoint = useMemo(() => {
    if (webServerStatus?.entrypoint) {
      return webServerStatus.entrypoint;
    }
    const planExec = selectedRunDetail?.plan_json?.execution;
    if (planExec?.mode === "web" && planExec.entrypoint) {
      return planExec.entrypoint;
    }
    if (selectedFilePath && selectedFilePath.endsWith(".py")) {
      const base = selectedFilePath.split("/").pop() ?? selectedFilePath;
      if (!selectedFilePath.startsWith("tests/") && !base.startsWith("test_")) {
        return selectedFilePath;
      }
    }
    return (
      files.find((f) => f.path === "app.py")?.path ??
      files.find((f) => f.path === "main.py")?.path ??
      files.find((f) => f.path === "server.py")?.path ??
      files.find((f) => f.path.endsWith(".py") && !f.is_test)?.path ??
      null
    );
  }, [files, selectedFilePath, selectedRunDetail, webServerStatus?.entrypoint]);

  const canStartWebServer = Boolean(resolvedWebEntrypoint);

  const handleStartWebServer = useCallback(
    async (explicitEntrypoint?: string | null) => {
      if (!projectId) {
        return;
      }
      const entrypoint = explicitEntrypoint ?? resolvedWebEntrypoint;
      const parsedArgs = parseProgramArgs(runConfig.argsText);
      const envVarsRecord = toEnvVarsRecord(runConfig.envVars);

      setWebServerAction("starting");
      setIsRunningSandbox(true);
      setSandboxError(null);
      try {
        const nextStatus = await startWebServer(projectId, {
          entrypoint,
          args: parsedArgs,
          env_vars: envVarsRecord,
        });
        setWebServerStatus(nextStatus);
        setWebPreviewReloadKey((k) => k + 1);
        await Promise.all([refreshExecutions(projectId), refreshFiles(projectId)]);
      } catch (err) {
        setSandboxError(err instanceof Error ? err.message : "Failed to start web server.");
      } finally {
        setWebServerAction(null);
        setIsRunningSandbox(false);
      }
    },
    [
      projectId,
      refreshExecutions,
      refreshFiles,
      resolvedWebEntrypoint,
      runConfig.argsText,
      runConfig.envVars,
    ],
  );

  const handleStopWebServer = useCallback(async () => {
    if (!projectId) {
      return;
    }
    setWebServerAction("stopping");
    setSandboxError(null);
    try {
      const nextStatus = await stopWebServer(projectId);
      setWebServerStatus(nextStatus);
      await refreshExecutions(projectId);
    } catch (err) {
      setSandboxError(err instanceof Error ? err.message : "Failed to stop web server.");
    } finally {
      setWebServerAction(null);
    }
  }, [projectId, refreshExecutions]);

  const handleRestartWebServer = useCallback(async () => {
    if (!projectId) {
      return;
    }
    const parsedArgs = parseProgramArgs(runConfig.argsText);
    const envVarsRecord = toEnvVarsRecord(runConfig.envVars);
    setWebServerAction("restarting");
    setIsRunningSandbox(true);
    setSandboxError(null);
    try {
      const nextStatus = await restartWebServer(projectId, {
        entrypoint: resolvedWebEntrypoint,
        args: parsedArgs,
        env_vars: envVarsRecord,
      });
      setWebServerStatus(nextStatus);
      setWebPreviewReloadKey((k) => k + 1);
      await Promise.all([refreshExecutions(projectId), refreshFiles(projectId)]);
    } catch (err) {
      setSandboxError(err instanceof Error ? err.message : "Failed to restart web server.");
    } finally {
      setWebServerAction(null);
      setIsRunningSandbox(false);
    }
  }, [
    projectId,
    refreshExecutions,
    resolvedWebEntrypoint,
    runConfig.argsText,
    runConfig.envVars,
  ]);

  const handleRefreshWebPreview = useCallback(
    async (explicitPath?: string | null) => {
      if (projectId && webServerStatus?.status === "running") {
        try {
          const logs = await getWebServerLogs(projectId);
          setWebServerStatus((prev) =>
            prev
              ? {
                  ...prev,
                  status: logs.status,
                  preview_url: logs.preview_url,
                  stdout: logs.stdout,
                  stderr: logs.stderr,
                  error_message: logs.error_message,
                }
              : prev,
          );
        } catch {
          // Ignore non-fatal log poll error
        }
        setWebPreviewReloadKey((k) => k + 1);
        return;
      }
      await refreshPreview(explicitPath);
    },
    [projectId, refreshPreview, webServerStatus?.status],
  );

  const handleRefreshWebLogs = useCallback(async () => {
    if (!projectId) {
      return;
    }
    try {
      const logs = await getWebServerLogs(projectId);
      setWebServerStatus((prev) =>
        prev
          ? {
              ...prev,
              status: logs.status,
              preview_url: logs.preview_url,
              stdout: logs.stdout,
              stderr: logs.stderr,
              error_message: logs.error_message,
            }
          : prev,
      );
    } catch {
      // Non-fatal
    }
  }, [projectId]);

  const handleRunPytest = useCallback(async () => {
    if (!projectId) {
      return;
    }
    const envVarsRecord = toEnvVarsRecord(runConfig.envVars);
    setIsRunningSandbox(true);
    setSandboxError(null);
    try {
      const log = await executeProjectCode(projectId, {
        execution_type: "pytest",
        env_vars: envVarsRecord,
      });
      setProjectExecutions((prev) => [log, ...prev]);
    } catch (err) {
      setSandboxError(err instanceof Error ? err.message : "Pytest execution failed.");
    } finally {
      setIsRunningSandbox(false);
    }
  }, [projectId, runConfig.envVars]);

  const dirtyPathSet = useMemo(() => new Set(Object.keys(dirtyBuffers)), [dirtyBuffers]);

  const currentEditorContent =
    selectedFilePath && Object.prototype.hasOwnProperty.call(dirtyBuffers, selectedFilePath)
      ? dirtyBuffers[selectedFilePath]
      : selectedFilePath
        ? serverContents[selectedFilePath] ?? ""
        : "";

  const selectedFileLanguage = selectedFilePath
    ? fileLanguages[selectedFilePath] ??
      files.find((f) => f.path === selectedFilePath)?.language ??
      "plaintext"
    : "plaintext";

  const isCurrentFileDirty = Boolean(
    selectedFilePath && Object.prototype.hasOwnProperty.call(dirtyBuffers, selectedFilePath),
  );

  const isCurrentDiskUpdatedWhileDirty = Boolean(
    selectedFilePath && diskUpdatedPaths[selectedFilePath],
  );

  const activeRun = useMemo(() => {
    if (selectedRunDetail && isRunActive(selectedRunDetail.status)) {
      return selectedRunDetail;
    }
    return runs.find((r) => isRunActive(r.status)) ?? selectedRunDetail;
  }, [runs, selectedRunDetail]);

  return {
    files,
    isLoadingFiles,
    filesError,
    openTabs,
    selectedFilePath,
    selectedFileLanguage,
    currentEditorContent,
    isCurrentFileDirty,
    isCurrentDiskUpdatedWhileDirty,
    isLoadingFileContent,
    isSavingFile,
    saveMessage,
    editorError,
    dirtyPathSet,
    runConfig,
    setRunConfig,
    runs,
    isLoadingRuns,
    runsError,
    selectedRunDetail,
    activeRun,
    isLoadingRunDetail,
    runDetailError,
    isStartingRun,
    startRunError,
    cancellingRunId,
    terminalLogs,
    projectExecutions,
    isRunningSandbox,
    sandboxError,
    webServerStatus,
    webServerAction,
    webPreviewReloadKey,
    canStartWebServer,
    htmlFiles,
    selectedPreviewPath,
    previewSrcDoc,
    previewSourceLabel,
    isLoadingPreview,
    previewError,
    refreshFiles: () => (projectId ? void refreshFiles(projectId) : undefined),
    refreshRuns: () => (projectId ? void refreshRuns(projectId) : undefined),
    refreshPreview: handleRefreshWebPreview,
    handleSelectFile,
    handleCloseTab,
    handleChangeEditorContent,
    handleSaveFile,
    handleDiscardChanges,
    handleReloadFromServer,
    handleCreateFile,
    handleDeleteFile,
    handleStartRun,
    handleSelectRun,
    handleCancelRun,
    handleRunSelectedFile,
    handleRunPytest,
    handleStartWebServer,
    handleStopWebServer,
    handleRestartWebServer,
    handleRefreshWebLogs,
  };
}
