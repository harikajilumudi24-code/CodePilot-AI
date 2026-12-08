import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { CodeEditorPanel } from "../components/workspace/CodeEditorPanel";
import { LivePreviewPanel } from "../components/workspace/LivePreviewPanel";
import type {
  RunConfiguration,
  WebServerStatus,
  WorkspaceFileSummary,
} from "../types/api";

vi.mock("@monaco-editor/react", () => ({
  default: function MockEditor() {
    return <div data-testid="mock-monaco-editor" />;
  },
}));

const FLASK_FILES: WorkspaceFileSummary[] = [
  {
    path: "app.py",
    size_bytes: 420,
    sha256: "f1",
    language: "python",
    is_test: false,
    updated_at: "2026-12-06T10:00:00Z",
  },
];

const RUNNING_WEB_STATUS: WebServerStatus = {
  project_id: "proj-1",
  status: "running",
  entrypoint: "app.py",
  command: "python3 -u app.py",
  runtime: "python-3.11",
  container_name: "codepilot-web-1234",
  container_id: "cid-1234",
  container_port: 5000,
  host_port: 54321,
  preview_url: "http://127.0.0.1:54321",
  exit_code: 0,
  timed_out: false,
  stdout: "[CodePilot] Web server ready at http://127.0.0.1:54321",
  stderr: "* Running on http://0.0.0.0:5000",
  error_message: null,
  started_at: "2026-12-06T10:00:02Z",
  execution_log_id: "exec-1",
};

describe("Web Application Execution & Live Preview Controls", () => {
  it("supports Start, Stop, Restart and live iframe URL in LivePreviewPanel", () => {
    const onStart = vi.fn().mockResolvedValue(undefined);
    const onStop = vi.fn().mockResolvedValue(undefined);
    const onRestart = vi.fn().mockResolvedValue(undefined);

    const { rerender } = render(
      <LivePreviewPanel
        htmlFiles={[]}
        selectedPreviewPath={null}
        previewSrcDoc={null}
        previewSourceLabel={null}
        isLoadingPreview={false}
        previewError={null}
        runFiles={[]}
        workspaceFiles={FLASK_FILES}
        webServerStatus={{ ...RUNNING_WEB_STATUS, status: "stopped", preview_url: null, host_port: null }}
        webServerAction={null}
        canStartWebServer={true}
        onStartWebServer={onStart}
        onStopWebServer={onStop}
        onRestartWebServer={onRestart}
        onRefreshPreview={vi.fn().mockResolvedValue(undefined)}
        onSelectPreviewPath={vi.fn().mockResolvedValue(undefined)}
        onOpenFileInEditor={vi.fn()}
      />,
    );

    const startBtn = screen.getByRole("button", { name: "Start web server" });
    const stopBtn = screen.getByRole("button", { name: "Stop web server" });
    const restartBtn = screen.getByRole("button", { name: "Restart web server" });

    expect(startBtn).toBeEnabled();
    expect(stopBtn).toBeDisabled();
    expect(restartBtn).toBeEnabled();

    fireEvent.click(startBtn);
    expect(onStart).toHaveBeenCalledTimes(1);

    // Rerender with running Flask server
    rerender(
      <LivePreviewPanel
        htmlFiles={[]}
        selectedPreviewPath={null}
        previewSrcDoc={null}
        previewSourceLabel={null}
        isLoadingPreview={false}
        previewError={null}
        runFiles={[]}
        workspaceFiles={FLASK_FILES}
        webServerStatus={RUNNING_WEB_STATUS}
        webServerAction={null}
        canStartWebServer={true}
        onStartWebServer={onStart}
        onStopWebServer={onStop}
        onRestartWebServer={onRestart}
        onRefreshPreview={vi.fn().mockResolvedValue(undefined)}
        onSelectPreviewPath={vi.fn().mockResolvedValue(undefined)}
        onOpenFileInEditor={vi.fn()}
      />,
    );

    expect(screen.getByText("Running")).toBeInTheDocument();
    expect(screen.getByText("http://127.0.0.1:54321")).toBeInTheDocument();

    const frame = screen.getByTitle("Live Application Preview") as HTMLIFrameElement;
    expect(frame).toHaveAttribute("src", "http://127.0.0.1:54321");

    expect(screen.getByRole("button", { name: "Start web server" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Stop web server" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Restart web server" })).toBeEnabled();

    fireEvent.click(screen.getByRole("button", { name: "Restart web server" }));
    expect(onRestart).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole("button", { name: "Stop web server" }));
    expect(onStop).toHaveBeenCalledTimes(1);

    // Startup error state
    rerender(
      <LivePreviewPanel
        htmlFiles={[]}
        selectedPreviewPath={null}
        previewSrcDoc={null}
        previewSourceLabel={null}
        isLoadingPreview={false}
        previewError={null}
        runFiles={[]}
        workspaceFiles={FLASK_FILES}
        webServerStatus={{
          ...RUNNING_WEB_STATUS,
          status: "error",
          preview_url: null,
          host_port: null,
          error_message: "ModuleNotFoundError: No module named 'flask'",
        }}
        webServerAction={null}
        canStartWebServer={true}
        onStartWebServer={onStart}
        onStopWebServer={onStop}
        onRestartWebServer={onRestart}
        onRefreshPreview={vi.fn().mockResolvedValue(undefined)}
        onSelectPreviewPath={vi.fn().mockResolvedValue(undefined)}
        onOpenFileInEditor={vi.fn()}
      />,
    );

    expect(screen.getByText("Web server failed to start")).toBeInTheDocument();
    expect(
      screen.getByText("ModuleNotFoundError: No module named 'flask'"),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Retry Start" }));
    expect(onStart).toHaveBeenCalledTimes(2);
  });

  it("includes web execution mode in RunConfigPopover and Start/Stop/Restart in CodeEditorPanel", () => {
    const webConfig: RunConfiguration = {
      argsText: "",
      stdinData: "",
      envVars: [],
      mode: "web",
    };
    const onStart = vi.fn().mockResolvedValue(undefined);
    const onStop = vi.fn().mockResolvedValue(undefined);
    const onRestart = vi.fn().mockResolvedValue(undefined);

    render(
      <CodeEditorPanel
        openTabs={["app.py"]}
        filePath="app.py"
        language="python"
        content="from flask import Flask\n"
        dirtyPathSet={new Set()}
        isDirty={false}
        isLoadingFile={false}
        isSaving={false}
        isRunningSandbox={false}
        diskUpdatedWhileDirty={false}
        saveMessage={null}
        error={null}
        runtime="python-3.11"
        runConfig={webConfig}
        activeRun={null}
        isStartingRun={false}
        startRunError={null}
        cancellingRunId={null}
        webServerStatus={RUNNING_WEB_STATUS}
        webServerAction={null}
        canStartWebServer={true}
        onStartWebServer={onStart}
        onStopWebServer={onStop}
        onRestartWebServer={onRestart}
        onSelectTab={vi.fn()}
        onCloseTab={vi.fn()}
        onCreateFile={vi.fn().mockResolvedValue(undefined)}
        onChangeContent={vi.fn()}
        onSaveFile={vi.fn().mockResolvedValue(undefined)}
        onDiscardChanges={vi.fn()}
        onReloadFromServer={vi.fn().mockResolvedValue(undefined)}
        onUpdateRunConfig={vi.fn()}
        onRunSelectedFile={vi.fn().mockResolvedValue(undefined)}
        onRunPytest={vi.fn().mockResolvedValue(undefined)}
        onStartRun={vi.fn().mockResolvedValue(undefined)}
        onCancelRun={vi.fn().mockResolvedValue(undefined)}
      />,
    );

    expect(screen.getByTitle("Start web server container")).toBeDisabled();
    expect(screen.getByTitle("Stop web server container")).toBeEnabled();
    expect(screen.getByTitle("Restart web server container")).toBeEnabled();

    fireEvent.click(screen.getByLabelText("Run Configuration"));
    const modeSelect = screen.getByLabelText("Execution mode") as HTMLSelectElement;
    expect(modeSelect.value).toBe("web");
    expect(
      screen.getByRole("option", { name: "Web Server (Flask / HTTP)" }),
    ).toBeInTheDocument();
  });
});
