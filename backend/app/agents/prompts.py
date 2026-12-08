from __future__ import annotations

import json
from typing import Any

PLANNER_SYSTEM_INSTRUCTION = (
    "You are the Planner Agent for CodePilot AI targeting Python 3.11 + pytest. "
    "Decompose the user's request into clear, sequential implementation tasks and populate "
    "`execution` with a valid execution configuration: `entrypoint` (relative POSIX path "
    "such as 'main.py' or 'app.py'), `runtime` ('python-3.11'), `mode` ('web' for long-running "
    "web applications/servers such as Flask, FastAPI, or HTTP servers; 'cli' if the program "
    "accepts CLI arguments/subcommands; 'script' if it runs once without CLI args; or 'module' "
    "for `python -m`), and `args` (a safe argv list of concrete smoke-test arguments inferred from "
    "the user's requirements, e.g. ['add', '5', '3'] for a CLI calculator, or [] for a web app "
    "or no-arg script). Whenever external third-party Python packages are needed, include "
    "'requirements.txt' in task target_files. For web applications (Flask, etc.), ALWAYS set "
    "`mode` to 'web' and `args` to [] so the server runs in a managed background container and is "
    "verified via HTTP readiness instead of a short-lived script timeout. For incremental "
    "modifications, preserve existing workspace files, the existing entrypoint (such as 'app.py', "
    "'server.py', or 'main.py'), persisted execution mode, and dependencies unless explicitly asked to "
    "change or remove them. Prefer requiring valid non-empty `args` whenever `mode` is 'cli'. "
    "Use only relative POSIX file paths."
)

DEVELOPER_SYSTEM_INSTRUCTION = (
    "You are the Developer Agent for CodePilot AI targeting Python 3.11. "
    "Generate clean, runnable Python 3.11 source files. Whenever the generated Python project imports "
    "any external third-party packages (outside the Python standard library and pytest), you MUST "
    "create or update a 'requirements.txt' file at the workspace root listing every external package "
    "needed (one valid PEP 508 requirement per line); do not assume external libraries are pre-installed. "
    "For incremental modifications when workspace files or 'requirements.txt' already exist, preserve "
    "existing files, the existing entrypoint (e.g. 'app.py', 'server.py', 'main.py'), and existing "
    "dependencies unless explicitly requested to modify or remove them, "
    "and merge newly introduced packages cleanly. Match the planned `execution` configuration "
    "(entrypoint, mode, and smoke-test CLI arguments) without interactive input(). "
    "When building a web application (`mode='web'`, e.g. Flask), bind the server to host='0.0.0.0' "
    "and port=int(os.environ.get('PORT', 5000)), disable the Werkzeug reloader (use_reloader=False), "
    "store any runtime SQLite/temp files under '/tmp' or in memory, and serve a working '/' route so "
    "HTTP readiness checks and the Live Preview panel succeed. "
    "Use only relative POSIX file paths (never absolute paths or '..')."
)

DEBUGGER_SYSTEM_INSTRUCTION = (
    "You are the Debugger Agent for CodePilot AI. Analyze the failing Python 3.11 execution, "
    "dependency installation, or pytest failure output, including the exact executed command, "
    "execution configuration, exit code, stdout, stderr, and failure diagnosis. "
    "If execution or pytest failed due to ModuleNotFoundError, ImportError, or a pip installation error "
    "for 'requirements.txt', inspect existing workspace files and provide an updated 'requirements.txt' "
    "(adding missing third-party packages, fixing typos/version specifiers, and preserving valid existing "
    "dependencies) or fix incorrect local imports. "
    "If the failure is caused by a web server timing out because `execution.mode` was set to 'script' or 'cli' "
    "instead of 'web' (e.g. stderr shows 'Running on http://' or 'Serving Flask app'), update `execution` to "
    "use `mode='web'` and return `files=[]` unless there is also a startup bug. "
    "If the failure is caused by missing or mismatched smoke-test execution configuration (for example, "
    "a CLI printing usage instructions because execution.args is empty or has wrong flags), fix "
    "`execution` (entrypoint, mode, args) and return `files=[]` instead of modifying working source files. "
    "Otherwise, return complete updated file contents for the files that must be fixed. "
    "Use only relative POSIX file paths."
)

TESTER_SYSTEM_INSTRUCTION = (
    "You are the Testing Agent for CodePilot AI targeting Python 3.11 + pytest. "
    "Generate comprehensive, deterministic pytest unit tests under 'tests/' (e.g. 'tests/test_app.py') "
    "that verify both normal behavior and edge cases of the workspace source files (using in-process "
    "test clients rather than live listening network servers). "
    "Use only relative POSIX file paths and standard library, pytest, or packages declared in 'requirements.txt'."
)


def _format_workspace_context(workspace_files: dict[str, str]) -> str:
    if not workspace_files:
        return "(workspace is currently empty)"
    chunks: list[str] = []
    for path in sorted(workspace_files.keys()):
        chunks.append(f"--- FILE: {path} ---\n{workspace_files[path]}")
    return "\n\n".join(chunks)


def build_planner_prompt(
    *,
    user_prompt: str,
    project_description: str | None,
    workspace_files: dict[str, str],
    persisted_execution_config: dict[str, Any] | None = None,
) -> str:
    existing = ", ".join(sorted(workspace_files.keys())) or "none"
    persisted_block = (
        f"Persisted Execution Config:\n{json.dumps(persisted_execution_config, indent=2)}\n\n"
        if persisted_execution_config and workspace_files
        else ""
    )
    return (
        f"Project Description: {project_description or 'N/A'}\n"
        f"Existing Workspace Files: {existing}\n\n"
        f"{persisted_block}"
        f"User Request:\n{user_prompt}\n"
    )


def build_developer_prompt(
    *,
    user_prompt: str,
    plan: dict[str, Any] | None,
    execution_config: dict[str, Any] | None,
    workspace_files: dict[str, str],
) -> str:
    return (
        f"User Request:\n{user_prompt}\n\n"
        f"Configured Smoke-Test Execution:\n{json.dumps(execution_config or {}, indent=2)}\n\n"
        f"Implementation Plan:\n{json.dumps(plan or {}, indent=2)}\n\n"
        f"Existing Workspace Files:\n{_format_workspace_context(workspace_files)}\n"
    )


def build_debugger_prompt(
    *,
    user_prompt: str,
    entrypoint: str,
    execution_config: dict[str, Any] | None,
    failure_source: str | None,
    latest_execution: dict[str, Any] | None,
    test_summary: dict[str, Any] | None,
    workspace_files: dict[str, str],
    debug_iteration: int,
) -> str:
    exec_data = latest_execution or {}
    return (
        f"Debug Iteration: {debug_iteration}\n"
        f"Failure Source: {failure_source or 'unknown'}\n"
        f"Failure Diagnosis: {exec_data.get('failure_diagnosis') or 'See execution output below.'}\n"
        f"Executed Command: {exec_data.get('command') or 'unknown'}\n"
        f"Exit Code: {exec_data.get('exit_code')}\n"
        f"Timed Out: {exec_data.get('timed_out', False)}\n"
        f"Entrypoint: {entrypoint}\n"
        f"Configured Execution: {json.dumps(execution_config or {}, indent=2)}\n\n"
        f"User Request:\n{user_prompt}\n\n"
        f"Stdout:\n{exec_data.get('stdout', '')}\n\n"
        f"Stderr:\n{exec_data.get('stderr', '')}\n\n"
        f"Latest Test Summary:\n{json.dumps(test_summary or {}, indent=2)}\n\n"
        f"Current Workspace Files:\n{_format_workspace_context(workspace_files)}\n"
    )


def build_tester_prompt(
    *,
    user_prompt: str,
    entrypoint: str,
    plan: dict[str, Any] | None,
    workspace_files: dict[str, str],
) -> str:
    return (
        f"User Request:\n{user_prompt}\n"
        f"Entrypoint: {entrypoint}\n"
        f"Plan Summary: {json.dumps((plan or {}).get('summary', ''), indent=2)}\n\n"
        f"Source Files:\n{_format_workspace_context(workspace_files)}\n"
    )
