import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { AgentActivityPanel } from "../components/workspace/AgentActivityPanel";
import { CodeEditorPanel } from "../components/workspace/CodeEditorPanel";
import { ExplorerTree } from "../components/workspace/ExplorerTree";
import { LivePreviewPanel } from "../components/workspace/LivePreviewPanel";
import { ProjectWorkspace } from "../components/workspace/ProjectWorkspace";
import { TerminalPanel } from "../components/workspace/TerminalPanel";
import type {
  AgentRunDetail,
  Project,
  RunConfiguration,
  WorkspaceFileSummary,
} from "../types/api";
import { computeRunProgress, derivePipelineStages } from "../utils/runUtils";

vi.mock("@monaco-editor/react", () => ({
  default: function MockEditor() {
    return <div data-testid="mock-monaco-editor" />;
  },
}));

const SAMPLE_PROJECT: Project = {
  id: "proj-1",
  name: "calculator",
  description: "A simple calculator with testing",
  runtime: "python-3.11",
  created_at: "2026-12-04T10:00:00Z",
  updated_at: "2026-12-04T10:00:00Z",
};

const SAMPLE_FILES: WorkspaceFileSummary[] = [
  {
    path: "main.py",
    size_bytes: 310,
    sha256: "abc1",
    language: "python",
    is_test: false,
    updated_at: "2026-12-04T10:00:00Z",
  },
  {
    path: "utils.py",
    size_bytes: 120,
    sha256: "abc2",
    language: "python",
    is_test: false,
    updated_at: "2026-12-04T10:00:00Z",
  },
  {
    path: "tests/test_main.py",
    size_bytes: 280,
    sha256: "abc3",
    language: "python",
    is_test: true,
    updated_at: "2026-12-04T10:00:00Z",
  },
  {
    path: "web/index.html",
    size_bytes: 420,
    sha256: "abc4",
    language: "html",
    is_test: false,
    updated_at: "2026-12-04T10:00:00Z",
  },
];

const DEFAULT_CONFIG: RunConfiguration = {
  argsText: "",
  stdinData: "",
  envVars: [],
  mode: "script",
};

function makeRunningDebugRun(): AgentRunDetail {
  return {
    id: "run-active",
    project_id: "proj-1",
    prompt: "Fix test case edge cases",
    status: "debugging",
    current_stage: "debugging",
    debug_iterations: 1,
    max_debug_iterations: 3,
    plan_json: null,
    error_summary: null,
    token_usage_json: { total: { total_tokens: 1500 } },
    started_at: "2026-12-04T10:01:00Z",
    completed_at: null,
    created_at: "2026-12-04T10:01:00Z",
    tasks: [
      {
        id: "t-1",
        run_id: "run-active",
        sequence_order: 1,
        title: "Fix test case edge cases",
        description: "Handle division by zero cleanly",
        target_files: ["main.py"],
        status: "in_progress",
        created_at: "2026-12-04T10:01:01Z",
        updated_at: "2026-12-04T10:01:05Z",
      },
    ],
    files: [
      {
        id: "snap-1",
        project_id: "proj-1",
        run_id: "run-active",
        file_path: "main.py",
        language: "python",
        content: "print('hi')\n",
        sha256: "abc1",
        version: 1,
        is_test: false,
        created_by: "developer",
        created_at: "2026-12-04T10:01:03Z",
      },
    ],
    execution_logs: [],
    test_results: [],
  };
}

describe("Workspace UI Redesign components", () => {
  it("renders ExplorerTree folder hierarchy and filters files by search query", () => {
    const onSelectFile = vi.fn();
    render(
      <ExplorerTree
        projectName="calculator"
        files={SAMPLE_FILES}
        selectedFilePath="main.py"
        dirtyPathSet={new Set(["utils.py"])}
        isLoading={false}
        error={null}
        onSelectFile={onSelectFile}
        onCreateFile={vi.fn().mockResolvedValue(undefined)}
        onDeleteFile={vi.fn().mockResolvedValue(undefined)}
      />,
    );

    expect(screen.getByText("calculator")).toBeInTheDocument();
    expect(screen.getByText("tests/")).toBeInTheDocument();
    expect(screen.getByText("main.py")).toBeInTheDocument();
    expect(screen.getByText("test_main.py")).toBeInTheDocument();

    const searchInput = screen.getByPlaceholderText("Search files...");
    fireEvent.change(searchInput, { target: { value: "utils" } });

    expect(screen.getByText("utils.py")).toBeInTheDocument();
    expect(screen.queryByText("test_main.py")).not.toBeInTheDocument();

    fireEvent.click(screen.getByText("utils.py"));
    expect(onSelectFile).toHaveBeenCalledWith("utils.py");
  });

  it("supports multi-file tabs and Run Configuration popover with args, stdin, and env vars", async () => {
    const onSelectTab = vi.fn();
    const onCloseTab = vi.fn();
    const onUpdateRunConfig = vi.fn();
    const onRunSelectedFile = vi.fn().mockResolvedValue(undefined);

    render(
      <CodeEditorPanel
        openTabs={["main.py", "utils.py", "tests/test_main.py"]}
        filePath="main.py"
        language="python"
        content="print('hello')\n"
        dirtyPathSet={new Set()}
        isDirty={false}
        isLoadingFile={false}
        isSaving={false}
        isRunningSandbox={false}
        diskUpdatedWhileDirty={false}
        saveMessage={null}
        error={null}
        runtime="python-3.11"
        supportedRuntimes={[
          {
            id: "python-3.11",
            display_name: "Python 3.11",
            language: "python",
            test_runner: "pytest",
          },
        ]}
        runConfig={DEFAULT_CONFIG}
        activeRun={null}
        isStartingRun={false}
        startRunError={null}
        cancellingRunId={null}
        onSelectTab={onSelectTab}
        onCloseTab={onCloseTab}
        onCreateFile={vi.fn().mockResolvedValue(undefined)}
        onChangeContent={vi.fn()}
        onSaveFile={vi.fn().mockResolvedValue(undefined)}
        onDiscardChanges={vi.fn()}
        onReloadFromServer={vi.fn().mockResolvedValue(undefined)}
        onUpdateRunConfig={onUpdateRunConfig}
        onRunSelectedFile={onRunSelectedFile}
        onRunPytest={vi.fn().mockResolvedValue(undefined)}
        onStartRun={vi.fn().mockResolvedValue(undefined)}
        onCancelRun={vi.fn().mockResolvedValue(undefined)}
      />,
    );

    expect(screen.getByText("main.py")).toBeInTheDocument();
    expect(screen.getByText("utils.py")).toBeInTheDocument();
    expect(screen.getByText("test_main.py")).toBeInTheDocument();

    fireEvent.click(screen.getByLabelText("Close utils.py"));
    expect(onCloseTab).toHaveBeenCalledWith("utils.py");

    // Open Run Configuration popover
    fireEvent.click(screen.getByLabelText("Run Configuration"));
    expect(screen.getByRole("dialog", { name: "Run Configuration" })).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Program Arguments"), {
      target: { value: "add 10 20" },
    });
    fireEvent.change(screen.getByLabelText("Standard Input (optional)"), {
      target: { value: "line1\n" },
    });

    // Reject reserved env key first
    fireEvent.click(screen.getByText("+ Add Variable"));
    fireEvent.change(screen.getByLabelText("Environment variable key 1"), {
      target: { value: "GEMINI_API_KEY" },
    });
    fireEvent.change(screen.getByLabelText("Environment variable value 1"), {
      target: { value: "secret" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Run" }));
    expect(
      screen.getByText('Environment variable "GEMINI_API_KEY" is reserved by the sandbox.'),
    ).toBeInTheDocument();
    expect(onRunSelectedFile).not.toHaveBeenCalled();

    // Fix env var name to valid user var and submit
    fireEvent.change(screen.getByLabelText("Environment variable key 1"), {
      target: { value: "APP_MODE" },
    });
    fireEvent.change(screen.getByLabelText("Environment variable value 1"), {
      target: { value: "demo" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Run" }));

    expect(onUpdateRunConfig).toHaveBeenCalledWith({
      argsText: "add 10 20",
      stdinData: "line1\n",
      envVars: [{ key: "APP_MODE", value: "demo" }],
      mode: "script",
    });
    expect(onRunSelectedFile).toHaveBeenCalledWith({
      argsText: "add 10 20",
      stdinData: "line1\n",
      envVars: [{ key: "APP_MODE", value: "demo" }],
      mode: "script",
    });
  });

  it("displays AgentActivityPanel stages in Planning -> Coding -> Testing -> Debugging order with Progress and Current Task", () => {
    const run = makeRunningDebugRun();
    const stages = derivePipelineStages(run);
    expect(stages.map((s) => s.label)).toEqual([
      "Planning",
      "Coding",
      "Testing",
      "Debugging",
    ]);
    expect(computeRunProgress(run)).toBe(75);

    render(<AgentActivityPanel run={run} isLoading={false} error={null} />);

    expect(screen.getByText("75%")).toBeInTheDocument();
    expect(screen.getByText("Current Task")).toBeInTheDocument();
    expect(screen.getByText("Fix test case edge cases")).toBeInTheDocument();
  });

  it("renders sandboxed iframe preview for HTML content and honest empty state otherwise", () => {
    const { rerender } = render(
      <LivePreviewPanel
        htmlFiles={[]}
        selectedPreviewPath={null}
        previewSrcDoc={null}
        previewSourceLabel={null}
        isLoadingPreview={false}
        previewError={null}
        runFiles={[]}
        workspaceFiles={SAMPLE_FILES}
        onRefreshPreview={vi.fn().mockResolvedValue(undefined)}
        onSelectPreviewPath={vi.fn().mockResolvedValue(undefined)}
        onOpenFileInEditor={vi.fn()}
      />,
    );

    expect(screen.getByText("No HTML preview detected")).toBeInTheDocument();

    rerender(
      <LivePreviewPanel
        htmlFiles={[SAMPLE_FILES[3]]}
        selectedPreviewPath="web/index.html"
        previewSrcDoc="<html><body><h1>Calculator</h1></body></html>"
        previewSourceLabel="Workspace: web/index.html"
        isLoadingPreview={false}
        previewError={null}
        runFiles={makeRunningDebugRun().files}
        workspaceFiles={SAMPLE_FILES}
        onRefreshPreview={vi.fn().mockResolvedValue(undefined)}
        onSelectPreviewPath={vi.fn().mockResolvedValue(undefined)}
        onOpenFileInEditor={vi.fn()}
      />,
    );

    const frame = screen.getByTitle("Live Application Preview") as HTMLIFrameElement;
    expect(frame).toHaveAttribute("sandbox", "allow-scripts");
    expect(screen.getByText("Workspace: web/index.html")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Files/i }));
    expect(screen.getByText("Run Snapshots (1)")).toBeInTheDocument();
  });

  it("allows collapsing and restoring Explorer, Agent Activity, and Bottom Drawer in ProjectWorkspace", () => {
    render(
      <ProjectWorkspace
        project={SAMPLE_PROJECT}
        onOpenCreateModal={vi.fn()}
        onOpenSettingsModal={vi.fn()}
        files={SAMPLE_FILES}
        openTabs={["main.py"]}
        selectedFilePath="main.py"
        selectedFileLanguage="python"
        editorContent="print('ok')\n"
        isCurrentFileDirty={false}
        diskUpdatedWhileDirty={false}
        isLoadingFileContent={false}
        isSavingFile={false}
        saveMessage={null}
        editorError={null}
        onChangeEditorContent={vi.fn()}
        onSaveFile={vi.fn().mockResolvedValue(undefined)}
        onDiscardChanges={vi.fn()}
        onReloadFromServer={vi.fn().mockResolvedValue(undefined)}
        onRunSelectedFile={vi.fn().mockResolvedValue(undefined)}
        onRunPytest={vi.fn().mockResolvedValue(undefined)}
        activeRun={null}
        selectedRunDetail={makeRunningDebugRun()}
        isLoadingRunDetail={false}
        runDetailError={null}
        isStartingRun={false}
        startRunError={null}
        cancellingRunId={null}
        onStartRun={vi.fn().mockResolvedValue(undefined)}
        onCancelRun={vi.fn().mockResolvedValue(undefined)}
        terminalLogs={[]}
        isRunningSandbox={false}
        sandboxError={null}
      />,
    );

    // Collapse Explorer and restore
    fireEvent.click(screen.getByLabelText("Collapse Explorer"));
    expect(screen.queryByPlaceholderText("Search files...")).not.toBeInTheDocument();
    fireEvent.click(screen.getByLabelText("Expand Explorer panel"));
    expect(screen.getByPlaceholderText("Search files...")).toBeInTheDocument();

    // Collapse Bottom Drawer and restore
    fireEvent.click(screen.getByLabelText("Collapse bottom drawer"));
    expect(screen.getByText("Restore Bottom Drawer")).toBeInTheDocument();
    fireEvent.click(screen.getByText("Restore Bottom Drawer"));
    expect(screen.getByRole("button", { name: /Execution History/i })).toBeInTheDocument();

    // Collapse & restore Agent Activity panel
    fireEvent.click(screen.getByLabelText("Toggle Agent Activity panel"));
    expect(screen.queryByTestId("run-status-badge")).not.toBeInTheDocument();
    fireEvent.click(screen.getByLabelText("Toggle Agent Activity panel"));
    expect(screen.getByTestId("run-status-badge")).toBeInTheDocument();
  });

  it("surfaces dependency installation failures clearly in TerminalPanel", () => {
    render(
      <TerminalPanel
        logs={[
          {
            id: "exec-deps-fail",
            project_id: "proj-1",
            run_id: null,
            iteration: 0,
            execution_type: "app_run",
            runtime: "python-3.11",
            command: "pip install --no-cache-dir --target=/workspace/.codepilot_deps -r requirements.txt",
            exit_code: 1,
            stdout: "",
            stderr: "[Dependency installation failed]\nERROR: Could not find a version that satisfies badpkg",
            timed_out: false,
            duration_ms: 120,
            created_at: "2026-12-04T16:30:00Z",
          },
        ]}
        isLoading={false}
        error={null}
      />,
    );

    expect(
      screen.getByText("Dependency installation failed with exit code 1. Check requirements.txt below."),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/Could not find a version that satisfies badpkg/i),
    ).toBeInTheDocument();
  });
});
