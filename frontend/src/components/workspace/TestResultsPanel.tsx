import { useEffect, useMemo, useState } from "react";
import type { ExecutionLog, TestCaseResult, TestResult } from "../../types/api";
import { sortTestResults } from "../../utils/runUtils";

interface TestResultsPanelProps {
  testResults: TestResult[];
  executionLogs?: ExecutionLog[];
}

function getCaseBadgeClass(status: TestCaseResult["status"]): string {
  switch (status) {
    case "passed":
      return "border-emerald-500/30 bg-emerald-500/15 text-emerald-300";
    case "failed":
      return "border-rose-500/30 bg-rose-500/15 text-rose-300";
    case "skipped":
      return "border-amber-500/30 bg-amber-500/15 text-amber-300";
    default:
      return "border-rose-500/40 bg-rose-500/20 text-rose-200";
  }
}

export function TestResultsPanel({
  testResults,
  executionLogs = [],
}: TestResultsPanelProps) {
  const ordered = useMemo(
    () => sortTestResults(testResults, executionLogs),
    [executionLogs, testResults],
  );
  const [selectedId, setSelectedId] = useState<string | null>(null);

  const latestId = ordered.length > 0 ? ordered[ordered.length - 1].id : null;
  useEffect(() => {
    setSelectedId(latestId);
  }, [latestId]);

  if (ordered.length === 0) {
    return (
      <div className="flex h-full items-center justify-center p-4 text-center text-xs text-slate-500">
        No pytest results for this run yet. Pytest runs independently after application smoke testing.
      </div>
    );
  }

  const activeResult =
    ordered.find((item) => item.id === selectedId) ?? ordered[ordered.length - 1];

  const allPassed =
    activeResult.total_tests > 0 &&
    activeResult.failed_tests === 0 &&
    activeResult.error_tests === 0;

  return (
    <div className="flex h-full min-h-0 flex-col">
      {/* Top Status Banner & Summary Counts */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 bg-slate-950/60 px-3 py-2">
        <div className="flex flex-wrap items-center gap-2">
          <span
            className={`rounded border px-2 py-0.5 text-xs font-semibold ${
              allPassed
                ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-300"
                : "border-rose-500/40 bg-rose-500/15 text-rose-300"
            }`}
          >
            {allPassed
              ? "ALL TESTS PASSED"
              : activeResult.total_tests === 0 && activeResult.error_tests === 0
                ? "NO TESTS COLLECTED"
                : "TEST FAILURES DETECTED"}
          </span>

          {ordered.length > 1 && (
            <select
              value={activeResult.id}
              onChange={(e) => setSelectedId(e.target.value)}
              className="rounded border border-slate-700 bg-slate-900 px-2 py-0.5 text-[11px] text-slate-200"
            >
              {ordered.map((res, idx) => (
                <option key={res.id} value={res.id}>
                  Test Run #{idx + 1} ({res.passed_tests}/{res.total_tests} passed)
                </option>
              ))}
            </select>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2 font-mono text-[11px]">
          <span className="rounded bg-slate-800 px-2 py-0.5 text-slate-200">
            Total: {activeResult.total_tests}
          </span>
          <span className="rounded bg-emerald-500/15 px-2 py-0.5 text-emerald-300">
            Passed: {activeResult.passed_tests}
          </span>
          <span className="rounded bg-rose-500/15 px-2 py-0.5 text-rose-300">
            Failed: {activeResult.failed_tests}
          </span>
          <span className="rounded bg-amber-500/15 px-2 py-0.5 text-amber-300">
            Skipped: {activeResult.skipped_tests}
          </span>
          <span className="rounded bg-rose-500/20 px-2 py-0.5 text-rose-200">
            Errors: {activeResult.error_tests}
          </span>
        </div>
      </div>

      {/* Individual Test Cases */}
      <div className="flex-1 overflow-y-auto p-3">
        {activeResult.cases_json.length === 0 ? (
          <p className="text-xs text-slate-400">
            No individual test case records were emitted by pytest.
          </p>
        ) : (
          <ul className="space-y-1.5">
            {activeResult.cases_json.map((tc, index) => (
              <li
                key={`${tc.classname ?? ""}-${tc.name}-${index}`}
                className="rounded-md border border-slate-800 bg-slate-950/60 px-3 py-2 text-xs"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="truncate font-mono text-slate-200">
                    {tc.classname ? `${tc.classname}::` : ""}
                    {tc.name}
                  </span>
                  <div className="flex shrink-0 items-center gap-2">
                    {tc.duration && (
                      <span className="font-mono text-[10px] text-slate-500">
                        {tc.duration}s
                      </span>
                    )}
                    <span
                      className={`rounded border px-1.5 py-0.5 text-[10px] font-medium uppercase ${getCaseBadgeClass(
                        tc.status,
                      )}`}
                    >
                      {tc.status}
                    </span>
                  </div>
                </div>
                {tc.message && (
                  <pre className="mt-1.5 whitespace-pre-wrap break-words rounded bg-slate-900 p-2 font-mono text-[11px] text-rose-300">
                    {tc.message}
                  </pre>
                )}
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
