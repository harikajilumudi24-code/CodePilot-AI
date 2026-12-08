import {
  isRunActive,
  type AgentRunDetail,
  type EnvVarEntry,
  type ExecutionLog,
  type TestResult,
  type WorkspaceFileSummary,
} from "../types/api";

function compareIsoTimestamps(a: string, b: string): number {
  const timeA = new Date(a).getTime();
  const timeB = new Date(b).getTime();
  if (timeA !== timeB) {
    return timeA - timeB;
  }
  return a.localeCompare(b);
}

/**
 * Sort ExecutionLog items deterministically from earliest to latest.
 */
export function sortExecutionLogs(logs: readonly ExecutionLog[]): ExecutionLog[] {
  return [...logs].sort((a, b) => {
    const timeDiff = compareIsoTimestamps(a.created_at, b.created_at);
    if (timeDiff !== 0) {
      return timeDiff;
    }
    if (a.iteration !== b.iteration) {
      return a.iteration - b.iteration;
    }
    return a.id.localeCompare(b.id);
  });
}

/**
 * Sort TestResult items deterministically from earliest to latest, correlating
 * with their parent ExecutionLog iteration and timestamp when available.
 */
export function sortTestResults(
  testResults: readonly TestResult[],
  executionLogs: readonly ExecutionLog[] = [],
): TestResult[] {
  const logsById = new Map<string, ExecutionLog>();
  for (const log of executionLogs) {
    logsById.set(log.id, log);
  }

  return [...testResults].sort((a, b) => {
    const logA = logsById.get(a.execution_log_id);
    const logB = logsById.get(b.execution_log_id);

    if (logA && logB) {
      if (logA.iteration !== logB.iteration) {
        return logA.iteration - logB.iteration;
      }
      const logTimeDiff = compareIsoTimestamps(logA.created_at, logB.created_at);
      if (logTimeDiff !== 0) {
        return logTimeDiff;
      }
    }

    const resTimeDiff = compareIsoTimestamps(a.created_at, b.created_at);
    if (resTimeDiff !== 0) {
      return resTimeDiff;
    }
    return a.id.localeCompare(b.id);
  });
}

export function getLatestTestResult(
  testResults: readonly TestResult[],
  executionLogs: readonly ExecutionLog[] = [],
): TestResult | null {
  const sorted = sortTestResults(testResults, executionLogs);
  return sorted.length > 0 ? sorted[sorted.length - 1] : null;
}

export type StageKey = "planner" | "developer" | "debugger" | "tester";
export type StageVisualState = "idle" | "active" | "completed" | "failed";

export interface StageInfo {
  key: StageKey;
  label: string;
  description: string;
  state: StageVisualState;
  statusLabel: string;
  detail: string;
}

export function derivePipelineStages(run: AgentRunDetail): StageInfo[] {
  const active = isRunActive(run.status);
  const stage = run.current_stage ?? "";
  const status = run.status;
  const hasPlan = Boolean(run.plan_json) || run.tasks.length > 0;
  const hasDevFiles = run.files.some((f) => f.created_by === "developer");
  const hasCodingEvidence =
    hasDevFiles ||
    run.tasks.some((t) => t.status === "completed") ||
    run.execution_logs.length > 0;
  const hasTesterFiles = run.files.some((f) => f.created_by === "tester");
  const pytestLogs = sortExecutionLogs(
    run.execution_logs.filter((l) => l.execution_type === "pytest"),
  );
  const latestPytestLog =
    pytestLogs.length > 0 ? pytestLogs[pytestLogs.length - 1] : null;
  const latestTest = getLatestTestResult(run.test_results, run.execution_logs);
  const hasTesterEvidence =
    hasTesterFiles || latestTest !== null || latestPytestLog !== null;
  const maxLogIteration = run.execution_logs.reduce(
    (max, l) => (l.iteration > max ? l.iteration : max),
    0,
  );
  const effectiveDebugIterations = Math.max(run.debug_iterations, maxLogIteration);
  const hasDebuggerEvidence =
    effectiveDebugIterations > 0 ||
    run.files.some((f) => f.created_by === "debugger");

  // 1. Planner
  let plannerState: StageVisualState = "idle";
  let plannerStatus = "Pending";
  if (active && (status === "planning" || stage === "planning")) {
    plannerState = "active";
    plannerStatus = "Running";
  } else if (hasPlan) {
    plannerState = "completed";
    plannerStatus = "Completed";
  } else if (!active && (status === "failed" || status === "cancelled")) {
    plannerState = "failed";
    plannerStatus = status === "cancelled" ? "Cancelled" : "Failed";
  }

  // 2. Developer
  let developerState: StageVisualState = "idle";
  let developerStatus = "Pending";
  if (active && (status === "coding" || stage === "coding")) {
    developerState = "active";
    developerStatus = "Running";
  } else if (hasCodingEvidence) {
    developerState = "completed";
    developerStatus = "Completed";
  } else if (!active && (status === "failed" || status === "cancelled") && hasPlan) {
    developerState = "failed";
    developerStatus = status === "cancelled" ? "Cancelled" : "Failed";
  }

  // 3. Tester
  const allStructuredTestsPassed = Boolean(
    latestTest &&
      latestTest.total_tests > 0 &&
      latestTest.failed_tests === 0 &&
      latestTest.error_tests === 0,
  );
  const latestPytestLogPassed = Boolean(
    latestPytestLog &&
      latestPytestLog.exit_code === 0 &&
      !latestPytestLog.timed_out,
  );
  const testsPassedOverall =
    latestTest !== null ? allStructuredTestsPassed : latestPytestLogPassed;

  let testerState: StageVisualState = "idle";
  let testerStatus = active ? "Waiting" : "Not reached";
  let testerDetail = active ? "Waiting" : "Not reached";

  if (active && (status === "testing" || stage === "testing" || stage === "generating_tests")) {
    testerState = "active";
    testerStatus = "Running";
    testerDetail = latestTest
      ? `${latestTest.passed_tests}/${latestTest.total_tests} passed`
      : stage === "generating_tests"
        ? "Generating tests"
        : "Running test suite...";
  } else if (latestTest !== null) {
    testerDetail =
      latestTest.total_tests === 0 && latestTest.error_tests === 0
        ? "0 tests collected"
        : `${latestTest.passed_tests}/${latestTest.total_tests} passed`;
    if (allStructuredTestsPassed) {
      testerState = "completed";
      testerStatus = "Passed";
    } else {
      testerState = "failed";
      testerStatus = "Failed";
    }
  } else if (latestPytestLog !== null) {
    if (latestPytestLogPassed) {
      testerState = "completed";
      testerStatus = "Completed";
      testerDetail = "Pytest passed";
    } else {
      testerState = "failed";
      testerStatus = latestPytestLog.timed_out ? "Timed Out" : "Failed";
      testerDetail = latestPytestLog.timed_out ? "Pytest timed out" : "Pytest failed";
    }
  } else if (hasTesterEvidence && !active) {
    testerState = "failed";
    testerStatus = status === "cancelled" ? "Cancelled" : "Failed";
    testerDetail = "No test report";
  } else if (!active && status === "completed") {
    testerState = "completed";
    testerStatus = "Completed";
    testerDetail = "Completed";
  } else if (!active && status === "cancelled") {
    testerStatus = "Cancelled";
    testerDetail = "Cancelled";
  }

  // 4. Debugger
  let debuggerState: StageVisualState = "idle";
  let debuggerStatus = "Skipped";
  let debuggerDetail = "Not needed";
  if (active && (status === "debugging" || stage === "debugging")) {
    debuggerState = "active";
    debuggerStatus = "Running";
    debuggerDetail = `${effectiveDebugIterations}/${run.max_debug_iterations} iterations`;
  } else if (hasDebuggerEvidence) {
    debuggerDetail = `${effectiveDebugIterations}/${run.max_debug_iterations} iterations`;
    if (status === "completed") {
      debuggerState = "completed";
      debuggerStatus = "Completed";
    } else if (
      !active &&
      (status === "completed_with_failures" || status === "failed" || status === "cancelled")
    ) {
      const appSucceeded = run.execution_logs.some(
        (l) => l.execution_type === "app_run" && l.exit_code === 0 && !l.timed_out,
      );
      if (testsPassedOverall && appSucceeded) {
        debuggerState = "completed";
        debuggerStatus = "Recovered";
      } else {
        debuggerState = "failed";
        debuggerStatus = status === "cancelled" ? "Stopped" : "Exhausted";
      }
    } else {
      debuggerState = "completed";
      debuggerStatus = "Completed";
    }
  } else if (active) {
    debuggerStatus = "Standby";
  }

  return [
    {
      key: "planner",
      label: "Planning",
      description: hasPlan
        ? `${run.tasks.length} task(s) planned`
        : "Analyzing your request...",
      state: plannerState,
      statusLabel: plannerStatus,
      detail: hasPlan ? `${run.tasks.length} task(s)` : "Waiting",
    },
    {
      key: "developer",
      label: "Coding",
      description: hasCodingEvidence
        ? "Source files generated"
        : "Generating changes...",
      state: developerState,
      statusLabel: developerStatus,
      detail: hasCodingEvidence ? "Code written" : "Waiting",
    },
    {
      key: "tester",
      label: "Testing",
      description:
        latestTest !== null
          ? `${latestTest.passed_tests}/${latestTest.total_tests} passed`
          : latestPytestLog !== null
            ? latestPytestLogPassed
              ? "Pytest passed"
              : "Pytest failed"
            : "Running test suite...",
      state: testerState,
      statusLabel: testerStatus,
      detail: testerDetail,
    },
    {
      key: "debugger",
      label: "Debugging",
      description:
        effectiveDebugIterations > 0
          ? `Debug iteration ${effectiveDebugIterations}/${run.max_debug_iterations}`
          : "Fixing issues if needed...",
      state: debuggerState,
      statusLabel: debuggerStatus,
      detail: debuggerDetail,
    },
  ];
}

export function computeRunProgress(run: AgentRunDetail | null): number {
  if (!run) {
    return 0;
  }
  switch (run.status) {
    case "completed":
      return 100;
    case "completed_with_failures":
    case "failed":
    case "cancelled": {
      const hasTestEvidence =
        run.test_results.length > 0 ||
        run.execution_logs.some((l) => l.execution_type === "pytest");
      if (hasTestEvidence) {
        return 90;
      }
      const hasDebugEvidence =
        run.debug_iterations > 0 ||
        run.files.some((f) => f.created_by === "debugger");
      if (hasDebugEvidence) {
        return 75;
      }
      const hasAppExecEvidence = run.execution_logs.some(
        (l) => l.execution_type === "app_run",
      );
      if (hasAppExecEvidence) {
        return 65;
      }
      const hasCodingEvidence = run.files.some(
        (f) => f.created_by === "developer",
      );
      if (hasCodingEvidence) {
        return 45;
      }
      if (Boolean(run.plan_json) || run.tasks.length > 0) {
        return 20;
      }
      return 10;
    }
    case "testing":
      return run.current_stage === "generating_tests" ? 80 : 90;
    case "debugging":
      return 75;
    case "executing":
      return 65;
    case "coding":
      return 45;
    case "planning":
      return 20;
    default:
      return 5;
  }
}

/**
 * Parse a program arguments string into an argv list (respecting single/double quotes).
 */
export function parseProgramArgs(raw: string): string[] {
  const trimmed = raw.trim();
  if (!trimmed) {
    return [];
  }
  const args: string[] = [];
  let current = "";
  let quote: '"' | "'" | null = null;

  for (let i = 0; i < trimmed.length; i += 1) {
    const ch = trimmed[i];
    if (quote) {
      if (ch === quote) {
        quote = null;
      } else {
        current += ch;
      }
      continue;
    }
    if (ch === '"' || ch === "'") {
      quote = ch;
    } else if (/\s/.test(ch)) {
      if (current.length > 0) {
        args.push(current);
        current = "";
      }
    } else {
      current += ch;
    }
  }
  if (current.length > 0) {
    args.push(current);
  }
  return args;
}

export function toEnvVarsRecord(entries: readonly EnvVarEntry[]): Record<string, string> {
  const result: Record<string, string> = {};
  for (const entry of entries) {
    const key = entry.key.trim();
    if (key) {
      result[key] = entry.value;
    }
  }
  return result;
}

export interface FileTreeNode {
  name: string;
  path: string;
  kind: "folder" | "file";
  children: FileTreeNode[];
  file?: WorkspaceFileSummary;
}

export function buildFileTree(files: readonly WorkspaceFileSummary[]): FileTreeNode[] {
  const rootChildren: FileTreeNode[] = [];

  for (const file of files) {
    const parts = file.path.split("/");
    let currentList = rootChildren;
    let accumPath = "";

    for (let idx = 0; idx < parts.length; idx += 1) {
      const part = parts[idx];
      accumPath = accumPath ? `${accumPath}/${part}` : part;
      const isLeaf = idx === parts.length - 1;

      if (isLeaf) {
        currentList.push({
          name: part,
          path: file.path,
          kind: "file",
          children: [],
          file,
        });
      } else {
        let folder = currentList.find(
          (node) => node.kind === "folder" && node.name === part,
        );
        if (!folder) {
          folder = {
            name: part,
            path: accumPath,
            kind: "folder",
            children: [],
          };
          currentList.push(folder);
        }
        currentList = folder.children;
      }
    }
  }

  const sortRecursive = (nodes: FileTreeNode[]): FileTreeNode[] => {
    nodes.sort((a, b) => {
      if (a.kind !== b.kind) {
        return a.kind === "folder" ? -1 : 1;
      }
      return a.name.localeCompare(b.name);
    });
    for (const node of nodes) {
      if (node.kind === "folder") {
        sortRecursive(node.children);
      }
    }
    return nodes;
  };

  return sortRecursive(rootChildren);
}

/**
 * Resolve relative workspace CSS/JS references inside an HTML file so it renders
 * cleanly inside a sandboxed `<iframe sandbox="allow-scripts" srcDoc={...} />`.
 */
export function buildPreviewHtmlDocument(
  htmlPath: string,
  htmlContent: string,
  workspaceContents: ReadonlyMap<string, string>,
): string {
  const baseDirParts = htmlPath.split("/").slice(0, -1);

  const resolveRelativeAsset = (ref: string): string | null => {
    if (!ref || /^(https?:|data:|blob:|\/\/)/i.test(ref.trim())) {
      return null;
    }
    const cleanRef = ref.split("?")[0].split("#")[0].replace(/^\.\//, "");
    const joined = [...baseDirParts, ...cleanRef.split("/")];
    const resolved: string[] = [];
    for (const seg of joined) {
      if (!seg || seg === ".") {
        continue;
      }
      if (seg === "..") {
        resolved.pop();
      } else {
        resolved.push(seg);
      }
    }
    return resolved.join("/");
  };

  let doc = htmlContent.replace(
    /<link\b[^>]*rel=["']stylesheet["'][^>]*href=["']([^"']+)["'][^>]*\/?>/gi,
    (fullMatch, href: string) => {
      const assetPath = resolveRelativeAsset(href);
      if (assetPath && workspaceContents.has(assetPath)) {
        const css = workspaceContents.get(assetPath) ?? "";
        return `<style>\n${css}\n</style>`;
      }
      return fullMatch;
    },
  );

  doc = doc.replace(
    /<script\b[^>]*src=["']([^"']+)["'][^>]*>\s*<\/script>/gi,
    (fullMatch, src: string) => {
      const assetPath = resolveRelativeAsset(src);
      if (assetPath && workspaceContents.has(assetPath)) {
        const js = workspaceContents.get(assetPath) ?? "";
        const safeJs = js.replace(/<\/script>/gi, "<\\/script>");
        return `<script>\n${safeJs}\n</script>`;
      }
      return fullMatch;
    },
  );

  return doc;
}

export function looksLikeHtmlDocument(text: string): boolean {
  const trimmed = text.trimStart().toLowerCase();
  return trimmed.startsWith("<!doctype html") || trimmed.startsWith("<html");
}
