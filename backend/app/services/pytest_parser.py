from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from app.services.sandbox_executor import PYTEST_REPORT_MARKER

_VERBOSE_CASE_RE = re.compile(
    r"^(?P<nodeid>\S+::\S+)\s+(?P<status>PASSED|FAILED|SKIPPED|ERROR|XFAIL|XPASS)\b"
)
_COLLECTION_ERROR_RE = re.compile(r"^ERROR\s+collecting\s+(?P<target>.+)$", re.MULTILINE)
_SUMMARY_COUNT_RE = re.compile(
    r"(?P<count>\d+)\s+(?P<kind>passed|failed|skipped|errors?|xfailed|xpassed)\b"
)


@dataclass(frozen=True)
class ParsedPytestReport:
    clean_stdout: str
    total_tests: int
    passed_tests: int
    failed_tests: int
    skipped_tests: int
    error_tests: int
    collection_error: bool
    zero_tests_collected: bool
    timed_out: bool
    cases: list[dict[str, Any]]

    @property
    def passed_all(self) -> bool:
        """True only when pytest exited 0, ran >=1 test, and had 0 failures/errors/timeouts."""
        return (
            not self.timed_out
            and not self.collection_error
            and not self.zero_tests_collected
            and self.total_tests > 0
            and self.failed_tests == 0
            and self.error_tests == 0
        )


def strip_pytest_report_marker(stdout: str) -> str:
    """Remove internal structured report trailer from stdout before user/DB persistence."""
    idx = stdout.find(PYTEST_REPORT_MARKER)
    if idx == -1:
        return stdout
    return stdout[:idx].rstrip()


def parse_pytest_output(
    *,
    stdout: str,
    stderr: str,
    exit_code: int | None,
    timed_out: bool,
) -> ParsedPytestReport:
    """Parse structured pytest report (with fallback text parsing) into TestResult fields."""
    clean_stdout = strip_pytest_report_marker(stdout)

    if timed_out:
        return ParsedPytestReport(
            clean_stdout=clean_stdout,
            total_tests=0,
            passed_tests=0,
            failed_tests=0,
            skipped_tests=0,
            error_tests=1,
            collection_error=False,
            zero_tests_collected=False,
            timed_out=True,
            cases=[
                {
                    "name": "pytest_execution_timeout",
                    "classname": "sandbox",
                    "status": "error",
                    "message": stderr.strip() or "Pytest execution timed out in sandbox.",
                }
            ],
        )

    marker_idx = stdout.find(PYTEST_REPORT_MARKER)
    if marker_idx != -1:
        payload_text = stdout[marker_idx + len(PYTEST_REPORT_MARKER) :].strip().splitlines()[0]
        try:
            payload = json.loads(payload_text)
            return _from_structured_payload(
                payload=payload,
                clean_stdout=clean_stdout,
                stderr=stderr,
                exit_code=exit_code,
            )
        except (json.JSONDecodeError, TypeError, ValueError):
            pass

    return _from_text_fallback(
        clean_stdout=clean_stdout,
        stderr=stderr,
        exit_code=exit_code,
    )


def _from_structured_payload(
    *,
    payload: dict[str, Any],
    clean_stdout: str,
    stderr: str,
    exit_code: int | None,
) -> ParsedPytestReport:
    raw_cases = payload.get("cases") or []
    cases: list[dict[str, Any]] = []
    passed = 0
    failed = 0
    skipped = 0
    errors = 0

    for item in raw_cases:
        if not isinstance(item, dict):
            continue
        status = str(item.get("status", "error"))
        if status == "passed":
            passed += 1
        elif status == "failed":
            failed += 1
        elif status == "skipped":
            skipped += 1
        else:
            status = "error"
            errors += 1
        cases.append(
            {
                "classname": str(item.get("classname", "")),
                "name": str(item.get("name", "")),
                "status": status,
                "duration": str(item.get("duration", "0")),
                "message": str(item.get("message", "")),
            }
        )

    suites = payload.get("suites") or []
    suite_errors = sum(int(s.get("errors", 0)) for s in suites if isinstance(s, dict) and "errors" in s)
    suite_failures = sum(int(s.get("failures", 0)) for s in suites if isinstance(s, dict) and "failures" in s)
    suite_skipped = sum(int(s.get("skipped", 0)) for s in suites if isinstance(s, dict) and "skipped" in s)
    suite_tests = sum(int(s.get("tests", 0)) for s in suites if isinstance(s, dict) and "tests" in s)

    if not cases and suite_tests > 0:
        failed = suite_failures
        errors = suite_errors
        skipped = suite_skipped
        passed = max(0, suite_tests - failed - errors - skipped)

    effective_rc = payload.get("exit_code", exit_code)
    total = len(cases) if cases else suite_tests
    collection_matches = _COLLECTION_ERROR_RE.findall(clean_stdout)
    collection_error = bool(collection_matches) or (effective_rc == 2 and failed == 0)

    if collection_error and errors == 0:
        errors = max(1, len(collection_matches))
        if not cases:
            cases.append(
                {
                    "classname": "collection",
                    "name": collection_matches[0] if collection_matches else "pytest_collection",
                    "status": "error",
                    "duration": "0",
                    "message": (stderr or clean_stdout).strip()[:500],
                }
            )
        total = max(total, len(cases))

    zero_collected = (effective_rc == 5) or (total == 0 and not collection_error)
    if effective_rc not in (0, None, 5) and failed == 0 and errors == 0:
        errors = 1
        collection_error = True
        cases.append(
            {
                "classname": "pytest",
                "name": "pytest_exit_error",
                "status": "error",
                "duration": "0",
                "message": f"Pytest exited with code {effective_rc}: {(stderr or clean_stdout).strip()[:400]}",
            }
        )
        total = max(total, len(cases))

    return ParsedPytestReport(
        clean_stdout=clean_stdout,
        total_tests=total,
        passed_tests=passed,
        failed_tests=failed,
        skipped_tests=skipped,
        error_tests=errors,
        collection_error=collection_error,
        zero_tests_collected=zero_collected,
        timed_out=False,
        cases=cases,
    )


def _from_text_fallback(
    *,
    clean_stdout: str,
    stderr: str,
    exit_code: int | None,
) -> ParsedPytestReport:
    cases: list[dict[str, Any]] = []
    passed = 0
    failed = 0
    skipped = 0
    errors = 0

    for line in clean_stdout.splitlines():
        match = _VERBOSE_CASE_RE.match(line.strip())
        if not match:
            continue
        raw_status = match.group("status")
        if raw_status in {"PASSED", "XPASS"}:
            status = "passed"
            passed += 1
        elif raw_status in {"FAILED", "XFAIL"}:
            status = "failed"
            failed += 1
        elif raw_status == "SKIPPED":
            status = "skipped"
            skipped += 1
        else:
            status = "error"
            errors += 1
        nodeid = match.group("nodeid")
        classname, _, name = nodeid.partition("::")
        cases.append(
            {
                "classname": classname,
                "name": name or nodeid,
                "status": status,
                "duration": "0",
                "message": "",
            }
        )

    if not cases:
        summary_counts: dict[str, int] = {}
        for line in reversed(clean_stdout.splitlines()):
            if " in " in line and ("passed" in line or "failed" in line or "error" in line or "skipped" in line):
                for m in _SUMMARY_COUNT_RE.finditer(line):
                    kind = m.group("kind")
                    summary_counts[kind] = summary_counts.get(kind, 0) + int(m.group("count"))
                if summary_counts:
                    break
        passed = summary_counts.get("passed", 0) + summary_counts.get("xpassed", 0)
        failed = summary_counts.get("failed", 0) + summary_counts.get("xfailed", 0)
        skipped = summary_counts.get("skipped", 0)
        errors = summary_counts.get("error", 0) + summary_counts.get("errors", 0)

    collection_matches = _COLLECTION_ERROR_RE.findall(clean_stdout)
    collection_error = bool(collection_matches) or (exit_code == 2 and failed == 0)
    if collection_error and errors == 0:
        errors = max(1, len(collection_matches))
        cases.append(
            {
                "classname": "collection",
                "name": collection_matches[0] if collection_matches else "pytest_collection",
                "status": "error",
                "duration": "0",
                "message": (stderr or clean_stdout).strip()[:500],
            }
        )

    total = len(cases) if cases else (passed + failed + skipped + errors)
    zero_collected = (exit_code == 5) or (total == 0 and not collection_error)

    if exit_code not in (0, None, 5) and failed == 0 and errors == 0:
        errors = 1
        collection_error = True
        cases.append(
            {
                "classname": "pytest",
                "name": "pytest_exit_error",
                "status": "error",
                "duration": "0",
                "message": f"Pytest exited with code {exit_code}: {(stderr or clean_stdout).strip()[:400]}",
            }
        )
        total = max(total, len(cases))

    return ParsedPytestReport(
        clean_stdout=clean_stdout,
        total_tests=total,
        passed_tests=passed,
        failed_tests=failed,
        skipped_tests=skipped,
        error_tests=errors,
        collection_error=collection_error,
        zero_tests_collected=zero_collected,
        timed_out=False,
        cases=cases,
    )
