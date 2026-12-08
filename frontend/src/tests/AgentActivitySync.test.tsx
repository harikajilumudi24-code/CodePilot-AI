import { act, render, renderHook, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AgentActivityPanel } from "../components/workspace/AgentActivityPanel";
import { ProjectWorkspace } from "../components/workspace/ProjectWorkspace";
import { TestResultsPanel } from "../components/workspace/TestResultsPanel";
import { useProjectWorkspace } from "../hooks/useProjectWorkspace";
import type { AgentRunDetail, Project } from "../types/api";
import {
  computeRunProgress,
  derivePipelineStages,
  getLatestTestResult,
} from "../utils/runUtils";

vi.mock("@monaco-editor/react", () => ({
  default: function MockEditor() {
    return <div data-testid="mock-monaco-editor" />;
  },
}));

const BASE_PROJECT: Project = {
  id: "proj-1",
  name: "CLI Calculator",
  description: "Python CLI calculator",
  runtime: "python-3.11",
  created_at: "2026-12-04T10:00:00Z",
  updated_at: "2026-12-04T10:00:00Z",
};

function makeSuccessfulRun(): AgentRunDetail {
  return {
    id: "run-ok",
    project_id: "proj-1",
    prompt: "Build calculator",
    status: "completed",
    current_stage: "completed",
    debug_iterations: 0,
    max_debug_iterations: 3,
    plan_json: {
      summary: "CLI calculator",
      entrypoint: "main.py",
      execution: {
        entrypoint: "main.py",
        runtime: "python-3.11",
        args: ["add", "5", "3"],
        mode: "cli",
      },
    },
    error_summary: null,
    token_usage_json: { total: { total_tokens: 900 } },
    started_at: "2026-12-04T10:00:01Z",
    completed_at: "2026-12-04T10:00:10Z",
    created_at: "2026-12-04T10:00:00Z",
    tasks: [
      {
        id: "task-1",
        run_id: "run-ok",
        sequence_order: 1,
        title: "Implement calculator",
        description: "Build main.py",
        target_files: ["main.py"],
        status: "completed",
        created_at: "2026-12-04T10:00:02Z",
        updated_at: "2026-12-04T10:00:04Z",
      },
    ],
    files: [
      {
        id: "f-1",
        project_id: "proj-1",
        run_id: "run-ok",
        file_path: "main.py",
        language: "python",
        content: "print(8)\n",
        sha256: "abc",
        version: 1,
        is_test: false,
        created_by: "developer",
        created_at: "2026-12-04T10:00:03Z",
      },
      {
        id: "f-2",
        project_id: "proj-1",
        run_id: "run-ok",
        file_path: "tests/test_app.py",
        language: "python",
        content: "def test_add(): assert True\n",
        sha256: "def",
        version: 1,
        is_test: true,
        created_by: "tester",
        created_at: "2026-12-04T10:00:06Z",
      },
    ],
    execution_logs: [
      {
        id: "log-app",
        project_id: "proj-1",
        run_id: "run-ok",
        iteration: 0,
        execution_type: "app_run",
        runtime: "python-3.11",
        command: "python3 -u main.py add 5 3",
        exit_code: 0,
        stdout: "8\n",
        stderr: "",
        timed_out: false,
        duration_ms: 25,
        created_at: "2026-12-04T10:00:05Z",
      },
      {
        id: "log-test",
        project_id: "proj-1",
        run_id: "run-ok",
        iteration: 0,
        execution_type: "pytest",
        runtime: "python-3.11",
        command: "python3 -m pytest -v",
        exit_code: 0,
        stdout: "5 passed in 0.12s\n",
        stderr: "",
        timed_out: false,
        duration_ms: 120,
        created_at: "2026-12-04T10:00:08Z",
      },
    ],
    test_results: [
      {
        id: "tr-1",
        run_id: "run-ok",
        execution_log_id: "log-test",
        total_tests: 5,
        passed_tests: 5,
        failed_tests: 0,
        skipped_tests: 0,
        error_tests: 0,
        cases_json: [
          { classname: "tests.test_app", name: "test_add", status: "passed", duration: "0.01" },
        ],
        created_at: "2026-12-04T10:00:09Z",
      },
    ],
  };
}

function makeCompletedAfterDebugOutOfOrderRun(): AgentRunDetail {
  return {
    id: "run-debug-ok",
    project_id: "proj-1",
    prompt: "Build calculator",
    status: "completed",
    current_stage: "completed",
    debug_iterations: 2,
    max_debug_iterations: 3,
    plan_json: {
      summary: "CLI calculator",
      entrypoint: "main.py",
      execution: {
        entrypoint: "main.py",
        runtime: "python-3.11",
        args: ["add", "5", "3"],
        mode: "cli",
      },
    },
    error_summary: null,
    token_usage_json: { total: { total_tokens: 2400 } },
    started_at: "2026-12-04T10:00:01Z",
    completed_at: "2026-12-04T10:00:30Z",
    created_at: "2026-12-04T10:00:00Z",
    tasks: [
      {
        id: "task-1",
        run_id: "run-debug-ok",
        sequence_order: 1,
        title: "Implement calculator",
        description: "Build main.py",
        target_files: ["main.py"],
        status: "completed",
        created_at: "2026-12-04T10:00:02Z",
        updated_at: "2026-12-04T10:00:04Z",
      },
    ],
    files: [
      {
        id: "f-1",
        project_id: "proj-1",
        run_id: "run-debug-ok",
        file_path: "main.py",
        language: "python",
        content: "# v1\n",
        sha256: "111",
        version: 1,
        is_test: false,
        created_by: "developer",
        created_at: "2026-12-04T10:00:03Z",
      },
      {
        id: "f-2",
        project_id: "proj-1",
        run_id: "run-debug-ok",
        file_path: "main.py",
        language: "python",
        content: "# v2\n",
        sha256: "222",
        version: 2,
        is_test: false,
        created_by: "debugger",
        created_at: "2026-12-04T10:00:15Z",
      },
      {
        id: "f-3",
        project_id: "proj-1",
        run_id: "run-debug-ok",
        file_path: "tests/test_app.py",
        language: "python",
        content: "# tests\n",
        sha256: "333",
        version: 1,
        is_test: true,
        created_by: "tester",
        created_at: "2026-12-04T10:00:08Z",
      },
    ],
    execution_logs: [
      {
        id: "log-pytest-iter2",
        project_id: "proj-1",
        run_id: "run-debug-ok",
        iteration: 2,
        execution_type: "pytest",
        runtime: "python-3.11",
        command: "python3 -m pytest -v",
        exit_code: 0,
        stdout: "collected 11 items\n11 passed in 0.27s\n",
        stderr: "",
        timed_out: false,
        duration_ms: 270,
        created_at: "2026-12-04T10:00:25Z",
      },
      {
        id: "log-pytest-iter0",
        project_id: "proj-1",
        run_id: "run-debug-ok",
        iteration: 0,
        execution_type: "pytest",
        runtime: "python-3.11",
        command: "python3 -m pytest -v",
        exit_code: 2,
        stdout: "ERROR collecting tests/test_app.py\n",
        stderr: "",
        timed_out: false,
        duration_ms: 90,
        created_at: "2026-12-04T10:00:10Z",
      },
    ],
    // Deliberately out of chronological order (newest first, stale 0/1 last)
    // to match MySQL unsorted selectinload behavior.
    test_results: [
      {
        id: "tr-newest-11",
        run_id: "run-debug-ok",
        execution_log_id: "log-pytest-iter2",
        total_tests: 11,
        passed_tests: 11,
        failed_tests: 0,
        skipped_tests: 0,
        error_tests: 0,
        cases_json: [
          { classname: "tests.test_app", name: "test_add", status: "passed", duration: "0.01" },
        ],
        created_at: "2026-12-04T10:00:26Z",
      },
      {
        id: "tr-stale-0",
        run_id: "run-debug-ok",
        execution_log_id: "log-pytest-iter0",
        total_tests: 1,
        passed_tests: 0,
        failed_tests: 0,
        skipped_tests: 0,
        error_tests: 1,
        cases_json: [
          { classname: "collection", name: "tests/test_app.py", status: "error", message: "ImportError" },
        ],
        created_at: "2026-12-04T10:00:11Z",
      },
    ],
  };
}

function makeFailedTestsRun(): AgentRunDetail {
  return {
    ...makeSuccessfulRun(),
    id: "run-fail-tests",
    status: "completed_with_failures",
    current_stage: "completed_with_failures",
    debug_iterations: 3,
    max_debug_iterations: 3,
    error_summary: "Pytest verification failed after 3 debug iteration(s): total=5, failed=3, errors=0.",
    execution_logs: [
      {
        id: "log-test-fail",
        project_id: "proj-1",
        run_id: "run-fail-tests",
        iteration: 3,
        execution_type: "pytest",
        runtime: "python-3.11",
        command: "python3 -m pytest -v",
        exit_code: 1,
        stdout: "2 passed, 3 failed\n",
        stderr: "",
        timed_out: false,
        duration_ms: 150,
        created_at: "2026-12-04T10:00:20Z",
      },
    ],
    test_results: [
      {
        id: "tr-fail",
        run_id: "run-fail-tests",
        execution_log_id: "log-test-fail",
        total_tests: 5,
        passed_tests: 2,
        failed_tests: 3,
        skipped_tests: 0,
        error_tests: 0,
        cases_json: [
          { classname: "tests.test_app", name: "test_div_zero", status: "failed", message: "ZeroDivisionError" },
        ],
        created_at: "2026-12-04T10:00:21Z",
      },
    ],
  };
}

afterEach(() => {
  vi.restoreAllMocks();
  vi.useRealTimers();
});

describe("AgentActivityPanel and run status synchronization", () => {
  it("renders successful run without debugging accurately", () => {
    const run = makeSuccessfulRun();
    render(<AgentActivityPanel run={run} isLoading={false} error={null} />);

    expect(screen.getByTestId("run-status-badge")).toHaveTextContent("completed");
    expect(screen.getByText("5/5 passed")).toBeInTheDocument();
    expect(screen.getByText("Not needed")).toBeInTheDocument();
    expect(screen.getByText("Skipped")).toBeInTheDocument();
    expect(screen.getByText("Passed")).toBeInTheDocument();
  });

  it("picks latest pytest result (11/11 passed) even when backend returns test_results out of order", () => {
    const run = makeCompletedAfterDebugOutOfOrderRun();

    const latest = getLatestTestResult(run.test_results, run.execution_logs);
    expect(latest?.id).toBe("tr-newest-11");
    expect(latest?.passed_tests).toBe(11);

    const stages = derivePipelineStages(run);
    const dbg = stages.find((s) => s.key === "debugger");
    const tester = stages.find((s) => s.key === "tester");
    expect(dbg?.state).toBe("completed");
    expect(dbg?.statusLabel).toBe("Completed");
    expect(dbg?.detail).toBe("2/3 iterations");
    expect(tester?.state).toBe("completed");
    expect(tester?.statusLabel).toBe("Passed");
    expect(tester?.detail).toBe("11/11 passed");

    render(
      <ProjectWorkspace
        project={BASE_PROJECT}
        onOpenCreateModal={vi.fn()}
        onOpenSettingsModal={vi.fn()}
        selectedFilePath="main.py"
        selectedFileLanguage="python"
        editorContent="# v2\n"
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
        activeRun={run}
        selectedRunDetail={run}
        isLoadingRunDetail={false}
        runDetailError={null}
        isStartingRun={false}
        startRunError={null}
        cancellingRunId={null}
        onStartRun={vi.fn().mockResolvedValue(undefined)}
        onCancelRun={vi.fn().mockResolvedValue(undefined)}
        terminalLogs={run.execution_logs}
        isRunningSandbox={false}
        sandboxError={null}
      />,
    );

    // Tab badge shows 11/11, NOT 0/1
    expect(screen.getByText("11/11")).toBeInTheDocument();
    expect(screen.getByText("11/11 passed")).toBeInTheDocument();
    expect(screen.getByText("2/3 iterations")).toBeInTheDocument();
    expect(screen.queryByText("0/1 passed")).not.toBeInTheDocument();
  });

  it("displays failed test results and exhausted debugger state clearly", () => {
    const run = makeFailedTestsRun();
    render(
      <div>
        <AgentActivityPanel run={run} isLoading={false} error={null} />
        <TestResultsPanel
          testResults={run.test_results}
          executionLogs={run.execution_logs}
        />
      </div>,
    );

    expect(screen.getByTestId("run-status-badge")).toHaveTextContent("completed_with_failures");
    expect(screen.getByText("Exhausted")).toBeInTheDocument();
    expect(screen.getByText("3/3 iterations")).toBeInTheDocument();
    expect(screen.getByText("2/5 passed")).toBeInTheDocument();
    expect(screen.getByText("TEST FAILURES DETECTED")).toBeInTheDocument();
    expect(screen.getByText("ZeroDivisionError")).toBeInTheDocument();
  });

  it("never leaves any stage active once a run reaches a terminal status", () => {
    const interruptedRun: AgentRunDetail = {
      ...makeSuccessfulRun(),
      status: "failed",
      current_stage: "debugging",
      debug_iterations: 1,
      test_results: [],
      execution_logs: [],
      files: [],
    };
    const stages = derivePipelineStages(interruptedRun);
    expect(stages.every((stage) => stage.state !== "active")).toBe(true);
    const dbg = stages.find((s) => s.key === "debugger");
    expect(dbg?.state).toBe("failed");
    expect(dbg?.statusLabel).toBe("Exhausted");
  });

  it("selects latest TestResult in TestResultsPanel regardless of input order", () => {
    const run = makeCompletedAfterDebugOutOfOrderRun();
    const { container } = render(
      <TestResultsPanel
        testResults={run.test_results}
        executionLogs={run.execution_logs}
      />,
    );
    expect(within(container).getByText("ALL TESTS PASSED")).toBeInTheDocument();
    expect(within(container).getByText("Passed: 11")).toBeInTheDocument();
  });

  it("stops polling on terminal state and completes post-terminal file refresh without aborting", async () => {
    vi.useFakeTimers();

    const activeDetail: AgentRunDetail = {
      ...makeSuccessfulRun(),
      status: "testing",
      current_stage: "testing",
      completed_at: null,
      test_results: [],
    };
    const completedDetail: AgentRunDetail = {
      ...makeCompletedAfterDebugOutOfOrderRun(),
      id: activeDetail.id,
    };

    let detailPollCount = 0;
    let finalFilesRefreshedWithUnabortedSignal = false;

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/files")) {
        if (detailPollCount >= 1 && init?.signal && !init.signal.aborted) {
          finalFilesRefreshedWithUnabortedSignal = true;
        }
        return new Response(
          JSON.stringify({ project_id: "proj-1", files: [], total: 0 }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url.endsWith("/runs?limit=30&offset=0")) {
        return new Response(
          JSON.stringify({
            project_id: "proj-1",
            items: [detailPollCount >= 1 ? completedDetail : activeDetail],
            total: 1,
            limit: 30,
            offset: 0,
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url.endsWith("/executions?limit=30&offset=0")) {
        return new Response(
          JSON.stringify({ project_id: "proj-1", items: [], total: 0, limit: 30, offset: 0 }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url.includes("/runs/")) {
        detailPollCount += 1;
        const payload = detailPollCount >= 2 ? completedDetail : activeDetail;
        return new Response(JSON.stringify(payload), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      throw new Error(`Unexpected fetch URL: ${url}`);
    });

    vi.stubGlobal("fetch", fetchMock);

    const { result } = renderHook(() => useProjectWorkspace("proj-1"));

    // Flush initial load microtasks and let polling effect arm its 1750ms timer
    await act(async () => {
      await vi.advanceTimersByTimeAsync(50);
    });
    expect(result.current.selectedRunDetail?.status).toBe("testing");

    // Advance one polling cycle -> transitions to completed
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1800);
    });

    expect(result.current.selectedRunDetail?.status).toBe("completed");
    expect(finalFilesRefreshedWithUnabortedSignal).toBe(true);

    const countAtCompletion = detailPollCount;
    // Further timer advances must NOT trigger more polls
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5000);
    });
    expect(detailPollCount).toBe(countAtCompletion);
  });

  it("derives Testing as Completed from pytest execution logs and never reports 100% progress for failed runs even when all tasks are completed", () => {
    const recoveredFromPytestLogs: AgentRunDetail = {
      ...makeCompletedAfterDebugOutOfOrderRun(),
      debug_iterations: 1,
      test_results: [],
      files: [
        {
          id: "f-dev",
          project_id: "proj-1",
          run_id: "run-debug-ok",
          file_path: "app.py",
          language: "python",
          content: "print('app')\n",
          sha256: "111",
          version: 1,
          is_test: false,
          created_by: "developer",
          created_at: "2026-12-04T10:00:03Z",
        },
      ],
      execution_logs: [
        {
          id: "log-app-iter1",
          project_id: "proj-1",
          run_id: "run-debug-ok",
          iteration: 1,
          execution_type: "app_run",
          runtime: "python-3.11",
          command: "python3 -u app.py",
          exit_code: 0,
          stdout: "ready\n",
          stderr: "",
          timed_out: false,
          duration_ms: 40,
          created_at: "2026-12-04T10:00:20Z",
        },
        {
          id: "log-pytest-iter1",
          project_id: "proj-1",
          run_id: "run-debug-ok",
          iteration: 1,
          execution_type: "pytest",
          runtime: "python-3.11",
          command: "python3 -m pytest -v",
          exit_code: 0,
          stdout: "9 passed in 3.47s\n",
          stderr: "",
          timed_out: false,
          duration_ms: 3470,
          created_at: "2026-12-04T10:00:25Z",
        },
      ],
    };

    const stages = derivePipelineStages(recoveredFromPytestLogs);
    expect(stages.find((s) => s.key === "planner")?.statusLabel).toBe("Completed");
    expect(stages.find((s) => s.key === "developer")?.statusLabel).toBe("Completed");
    expect(stages.find((s) => s.key === "tester")?.state).toBe("completed");
    expect(stages.find((s) => s.key === "tester")?.statusLabel).toBe("Completed");
    expect(stages.find((s) => s.key === "debugger")?.state).toBe("completed");
    expect(computeRunProgress(recoveredFromPytestLogs)).toBe(100);

    // Failed run with all tasks marked completed by developer must NOT report 100% progress
    const failedBeforeExecRun: AgentRunDetail = {
      ...makeSuccessfulRun(),
      status: "failed",
      current_stage: "failed",
      error_summary: "Entrypoint 'main.py' not found in workspace.",
      files: [
        {
          id: "f-dev-only",
          project_id: "proj-1",
          run_id: "run-ok",
          file_path: "app.py",
          language: "python",
          content: "print('app')\n",
          sha256: "111",
          version: 1,
          is_test: false,
          created_by: "developer",
          created_at: "2026-12-04T10:00:03Z",
        },
      ],
      execution_logs: [],
      test_results: [],
    };
    expect(computeRunProgress(failedBeforeExecRun)).toBe(45);
    expect(computeRunProgress(failedBeforeExecRun)).toBeLessThan(100);
  });
});
