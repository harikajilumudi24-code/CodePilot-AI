from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from typing import Any, Literal

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agents.prompts import (
    DEBUGGER_SYSTEM_INSTRUCTION,
    DEVELOPER_SYSTEM_INSTRUCTION,
    PLANNER_SYSTEM_INSTRUCTION,
    TESTER_SYSTEM_INSTRUCTION,
    build_debugger_prompt,
    build_developer_prompt,
    build_planner_prompt,
    build_tester_prompt,
)
from app.agents.state import (
    HARD_MAX_DEBUG_ITERATIONS,
    AgentWorkflowState,
    accumulate_token_usage,
)
from app.db.base import utcnow
from app.db.models.agent_run import RunStatus
from app.db.models.execution_log import ExecutionType
from app.db.models.project_file import FileCreator
from app.db.models.run_task import TaskStatus
from app.db.repositories.agent_run_repository import AgentRunRepository
from app.db.repositories.project_file_repository import ProjectFileRepository
from app.db.repositories.test_result_repository import TestResultRepository
from app.schemas.agent_outputs import (
    DebuggerOutput,
    DeveloperOutput,
    ExecutionConfigSchema,
    GeneratedFileSpec,
    PlannerOutput,
    TesterOutput,
)
from app.schemas.execution import ExecutionCreateRequest, validate_argv_list
from app.services.execution_service import ExecutionService
from app.services.llm.gemini_client import StructuredLLMClient
from app.services.workspace_manager import StagedFileBatch, WorkspaceManager

_MODULE_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*$")
_PYTHON_CRASH_MARKERS = (
    "traceback (most recent call last)",
    "syntaxerror:",
    "importerror:",
    "modulenotfounderror:",
    "indentationerror:",
    "nameerror:",
)
_CLI_USAGE_MARKERS = (
    "usage:",
    "the following arguments are required",
    "unrecognized arguments",
    "missing required argument",
    "positional arguments:",
)
_WEB_SERVER_MARKERS = (
    "running on http://",
    "serving flask app",
    "uvicorn running on",
)


def _looks_like_flask_server(code: str) -> bool:
    return bool(re.search(r"\bFlask\s*\(", code) and re.search(r"\.run\s*\(", code))


_COMMON_ENTRYPOINT_CANDIDATES: tuple[str, ...] = ("app.py", "main.py", "server.py")


def _is_valid_workspace_entrypoint(
    entrypoint: str,
    mode: str,
    workspace_files: dict[str, str],
) -> bool:
    if not entrypoint:
        return False
    if mode == "module" and "/" not in entrypoint and not entrypoint.endswith(".py"):
        rel_py = f"{entrypoint.replace('.', '/')}.py"
        rel_pkg = f"{entrypoint.replace('.', '/')}/__main__.py"
        return rel_py in workspace_files or rel_pkg in workspace_files
    return entrypoint in workspace_files


def _pick_existing_workspace_entrypoint(workspace_files: dict[str, str]) -> str | None:
    for candidate in _COMMON_ENTRYPOINT_CANDIDATES:
        if candidate in workspace_files:
            return candidate
    root_py = [
        path
        for path in sorted(workspace_files.keys())
        if "/" not in path
        and path.endswith(".py")
        and not path.startswith("test_")
        and path not in {"conftest.py", "setup.py"}
    ]
    for path in root_py:
        content = workspace_files.get(path, "")
        if _looks_like_flask_server(content) or "__main__" in content:
            return path
    return root_py[0] if root_py else None


def infer_execution_config_from_workspace(
    *,
    workspace_files: dict[str, str],
    runtime: str,
    persisted_execution_config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Resolve initial execution config from persisted config and existing workspace files."""
    if persisted_execution_config:
        p_entry = str(persisted_execution_config.get("entrypoint") or "").strip()
        p_mode = str(persisted_execution_config.get("mode") or "script")
        p_args = list(persisted_execution_config.get("args") or [])
        if p_entry and (
            not workspace_files
            or _is_valid_workspace_entrypoint(p_entry, p_mode, workspace_files)
        ):
            if (
                p_mode == "script"
                and not p_args
                and _looks_like_flask_server(workspace_files.get(p_entry, ""))
            ):
                p_mode = "web"
            return {
                "entrypoint": p_entry,
                "runtime": runtime,
                "args": p_args,
                "mode": p_mode,
            }

    detected = _pick_existing_workspace_entrypoint(workspace_files)
    if detected:
        inferred_mode = (
            "web"
            if _looks_like_flask_server(workspace_files.get(detected, ""))
            else "script"
        )
        return {
            "entrypoint": detected,
            "runtime": runtime,
            "args": [],
            "mode": inferred_mode,
        }

    return {
        "entrypoint": "main.py",
        "runtime": runtime,
        "args": [],
        "mode": "script",
    }


def _reconcile_execution_config_with_workspace(
    candidate_cfg: dict[str, Any],
    *,
    fallback_cfg: dict[str, Any] | None,
    workspace_files: dict[str, str],
    planned_target_files: set[str] | None = None,
) -> dict[str, Any]:
    """Ensure a valid existing entrypoint is never overwritten by a missing default like 'main.py'."""
    cfg = dict(candidate_cfg)
    entry = str(cfg.get("entrypoint") or "").strip()
    mode = str(cfg.get("mode") or "script")
    fb_entry = str((fallback_cfg or {}).get("entrypoint") or "").strip()
    fb_mode = str((fallback_cfg or {}).get("mode") or "script")
    fb_args = list((fallback_cfg or {}).get("args") or [])

    if mode == "module" and "/" not in entry and not entry.endswith(".py"):
        if not workspace_files or _is_valid_workspace_entrypoint(entry, mode, workspace_files):
            return cfg

    if workspace_files:
        if not _is_valid_workspace_entrypoint(entry, mode, workspace_files):
            if planned_target_files and entry in planned_target_files:
                return cfg
            if fb_entry and _is_valid_workspace_entrypoint(fb_entry, fb_mode, workspace_files):
                cfg["entrypoint"] = fb_entry
                if mode == "script" and fb_mode == "web" and not cfg.get("args"):
                    cfg["mode"] = "web"
                if not cfg.get("args") and fb_args and cfg["mode"] == fb_mode:
                    cfg["args"] = fb_args
            else:
                detected = _pick_existing_workspace_entrypoint(workspace_files)
                if detected:
                    cfg["entrypoint"] = detected

        resolved_entry = str(cfg.get("entrypoint") or "")
        if (
            cfg.get("mode") == "script"
            and not cfg.get("args")
            and _looks_like_flask_server(workspace_files.get(resolved_entry, ""))
        ):
            cfg["mode"] = "web"
        return cfg

    if planned_target_files and entry == "main.py" and "main.py" not in planned_target_files:
        for candidate in _COMMON_ENTRYPOINT_CANDIDATES:
            if candidate in planned_target_files:
                cfg["entrypoint"] = candidate
                break
    return cfg


def _normalize_execution_config(
    raw_exec: ExecutionConfigSchema | None,
    *,
    fallback_entrypoint: str,
    default_runtime: str,
    workspace_manager: WorkspaceManager,
) -> dict[str, Any]:
    if raw_exec is None:
        return {
            "entrypoint": workspace_manager.normalize_relative_path(fallback_entrypoint),
            "runtime": default_runtime,
            "args": [],
            "mode": "script",
        }

    if raw_exec.runtime != default_runtime:
        raise ValueError(f"Unsupported runtime '{raw_exec.runtime}' in execution config.")

    mode = raw_exec.mode
    candidate_entry = raw_exec.entrypoint.strip()
    if candidate_entry == "main.py" and fallback_entrypoint != "main.py":
        candidate_entry = fallback_entrypoint

    if mode == "module" and "/" not in candidate_entry and not candidate_entry.endswith(".py"):
        if not _MODULE_NAME_RE.match(candidate_entry):
            raise ValueError(f"Invalid Python module entrypoint '{candidate_entry}'.")
        entrypoint = candidate_entry
    else:
        entrypoint = workspace_manager.normalize_relative_path(candidate_entry)

    args = validate_argv_list(list(raw_exec.args))
    return {
        "entrypoint": entrypoint,
        "runtime": raw_exec.runtime,
        "args": args,
        "mode": mode,
    }


def _diagnose_app_execution_failure(
    *,
    command: str,
    exit_code: int | None,
    stdout: str,
    stderr: str,
    timed_out: bool,
    exec_cfg: dict[str, Any],
) -> tuple[str, str]:
    if exit_code == 0 and not timed_out:
        return "ok", "Application execution succeeded."
    combined = f"{stdout}\n{stderr}".lower()
    if timed_out:
        if exec_cfg.get("mode") == "web":
            return (
                "web_startup_timeout",
                f"Web server '{command}' did not respond to HTTP readiness checks within the startup timeout. "
                "Ensure it binds to host='0.0.0.0' and port=int(os.environ.get('PORT', 5000)) without blocking before app.run().",
            )
        if any(marker in combined for marker in _WEB_SERVER_MARKERS):
            return (
                "web_server_in_script_mode",
                f"Command '{command}' started a long-running web server while execution.mode was '{exec_cfg.get('mode', 'script')}'. "
                "Update execution.mode to 'web' instead of adding workarounds to source files.",
            )
        return "timeout", f"Command '{command}' timed out in the sandbox."

    if command.startswith("pip install") or "[dependency installation failed]" in combined:
        return (
            "dependency_install_error",
            "Dependency installation from requirements.txt failed inside the Docker sandbox. "
            "Inspect stderr, fix invalid or incompatible package entries in requirements.txt "
            "(preserving existing valid dependencies), and retry.",
        )

    if (
        "modulenotfounderror:" in combined
        or "importerror:" in combined
        or "no module named" in combined
    ):
        return (
            "missing_dependency",
            "Execution failed due to a missing module (ModuleNotFoundError / ImportError). "
            "Add any missing third-party package to requirements.txt (preserving existing dependencies) "
            "or correct local module imports.",
        )

    has_crash = any(marker in combined for marker in _PYTHON_CRASH_MARKERS)
    has_usage = any(marker in combined for marker in _CLI_USAGE_MARKERS)
    args = exec_cfg.get("args") or []

    if not args and exit_code in {1, 2} and not has_crash and has_usage:
        return (
            "missing_cli_args",
            "CLI exited with usage instructions because execution.args is empty ([]). "
            "Provide valid smoke-test execution.args (e.g. ['add', '5', '3']) instead of modifying working CLI files.",
        )

    return "runtime_error", f"Command '{command}' failed with exit code {exit_code}."


@dataclass
class AgentRuntimeContext:
    """Dependencies injected into LangGraph nodes for a single background run."""

    session: AsyncSession
    session_factory: async_sessionmaker[AsyncSession]
    llm_client: StructuredLLMClient
    workspace_manager: WorkspaceManager
    execution_service: ExecutionService
    run_repo: AgentRunRepository
    file_repo: ProjectFileRepository
    test_repo: TestResultRepository


async def _reconcile_uncertain_commit(
    *,
    session_factory: async_sessionmaker[AsyncSession],
    workspace_manager: WorkspaceManager,
    project_id: str,
    run_id: str,
    batch: StagedFileBatch,
    expected_versions: dict[str, int],
) -> None:
    """Reconcile filesystem with DB state when commit outcome is uncertain or failed."""

    async def _check_and_reconcile() -> None:
        async with session_factory() as verify_session:
            verify_repo = ProjectFileRepository(verify_session)
            committed = await verify_repo.has_exact_snapshot_versions(run_id, expected_versions)
            if committed:
                # Commit landed in DB; keep the newly applied files on disk.
                return
            try:
                batch.rollback()
            except Exception:
                latest_contents = await verify_repo.get_latest_committed_contents(run_id)
                workspace_manager.reconcile_files(
                    project_id,
                    committed_contents=latest_contents,
                    paths_to_reconcile=set(expected_versions.keys()),
                )

    reconcile_task = asyncio.create_task(_check_and_reconcile())
    while not reconcile_task.done():
        try:
            await asyncio.shield(reconcile_task)
        except asyncio.CancelledError:
            pass
    await reconcile_task


async def commit_generated_files(
    ctx: AgentRuntimeContext,
    *,
    project_id: str,
    run_id: str,
    files: list[GeneratedFileSpec],
    created_by: FileCreator,
) -> dict[str, str]:
    """Stage, apply, and commit generated files atomically across workspace and DB."""
    batch = ctx.workspace_manager.stage_batch(
        project_id,
        [(item.path, item.content) for item in files],
    )

    try:
        applied = batch.apply()
    except Exception:
        batch.rollback()
        raise

    paths = [item.path for item in applied]
    next_versions = await ctx.file_repo.get_next_versions(run_id, paths)
    snapshot_items = [
        (
            item.path,
            item.language,
            item.content,
            item.sha256,
            next_versions[item.path],
            item.is_test,
        )
        for item in applied
    ]
    ctx.file_repo.stage_snapshots(
        project_id=project_id,
        run_id=run_id,
        items=snapshot_items,
        created_by=created_by,
    )

    db_committed = False
    try:
        await ctx.session.flush()
        await ctx.session.commit()
        db_committed = True
    except asyncio.CancelledError:
        if not db_committed:
            try:
                await ctx.session.rollback()
            except Exception:
                pass
            await _reconcile_uncertain_commit(
                session_factory=ctx.session_factory,
                workspace_manager=ctx.workspace_manager,
                project_id=project_id,
                run_id=run_id,
                batch=batch,
                expected_versions=next_versions,
            )
        raise
    except Exception:
        try:
            await ctx.session.rollback()
        except Exception:
            pass
        if not db_committed:
            await _reconcile_uncertain_commit(
                session_factory=ctx.session_factory,
                workspace_manager=ctx.workspace_manager,
                project_id=project_id,
                run_id=run_id,
                batch=batch,
                expected_versions=next_versions,
            )
        raise

    return {item.path: item.content for item in applied}


def build_nodes(ctx: AgentRuntimeContext) -> dict[str, Any]:
    """Create bound async LangGraph node callables for a run."""

    async def planner_node(state: AgentWorkflowState) -> dict[str, Any]:
        run_id = state["run_id"]
        await ctx.run_repo.update_run(
            run_id,
            status=RunStatus.PLANNING,
            current_stage="planning",
            started_at=utcnow(),
        )

        prompt = build_planner_prompt(
            user_prompt=state["user_prompt"],
            project_description=state["project_description"],
            workspace_files=state["workspace_files"],
            persisted_execution_config=state.get("execution_config"),
        )
        llm_res = await ctx.llm_client.generate_structured(
            system_instruction=PLANNER_SYSTEM_INSTRUCTION,
            prompt=prompt,
            response_schema=PlannerOutput,
        )
        plan: PlannerOutput = llm_res.parsed
        fallback_entry = ctx.workspace_manager.normalize_relative_path(plan.entrypoint)
        exec_cfg = _normalize_execution_config(
            plan.execution,
            fallback_entrypoint=fallback_entry,
            default_runtime=state["runtime"],
            workspace_manager=ctx.workspace_manager,
        )
        planned_targets = {
            ctx.workspace_manager.normalize_relative_path(p)
            for task in plan.tasks
            for p in task.target_files
        }
        exec_cfg = _reconcile_execution_config_with_workspace(
            exec_cfg,
            fallback_cfg=state.get("execution_config"),
            workspace_files=state["workspace_files"],
            planned_target_files=planned_targets,
        )
        entrypoint = exec_cfg["entrypoint"]
        plan_dict = plan.model_dump()
        plan_dict["entrypoint"] = entrypoint
        plan_dict["execution"] = exec_cfg

        token_usage = accumulate_token_usage(
            state["token_usage"],
            agent_name="planner",
            model=llm_res.model,
            prompt_tokens=llm_res.prompt_tokens,
            completion_tokens=llm_res.completion_tokens,
            total_tokens=llm_res.total_tokens,
        )

        task_tuples: list[tuple[int, str, str, list[str]]] = [
            (
                task.sequence_order,
                task.title,
                task.description,
                [ctx.workspace_manager.normalize_relative_path(p) for p in task.target_files],
            )
            for task in sorted(plan.tasks, key=lambda t: t.sequence_order)
        ]
        created_tasks = await ctx.run_repo.create_tasks(run_id, task_tuples)
        await ctx.run_repo.update_run(
            run_id,
            plan_json=plan_dict,
            token_usage_json=token_usage,
        )

        return {
            "entrypoint": entrypoint,
            "execution_config": exec_cfg,
            "plan": plan_dict,
            "tasks": [
                {
                    "id": t.id,
                    "sequence_order": t.sequence_order,
                    "title": t.title,
                    "target_files": t.target_files,
                }
                for t in created_tasks
            ],
            "token_usage": token_usage,
            "current_stage": "planning",
        }

    async def developer_node(state: AgentWorkflowState) -> dict[str, Any]:
        run_id = state["run_id"]
        project_id = state["project_id"]

        await ctx.run_repo.update_run(
            run_id,
            status=RunStatus.CODING,
            current_stage="coding",
        )
        await ctx.run_repo.update_tasks_status(
            run_id,
            from_statuses=[TaskStatus.PENDING],
            to_status=TaskStatus.IN_PROGRESS,
        )

        prompt = build_developer_prompt(
            user_prompt=state["user_prompt"],
            plan=state["plan"],
            execution_config=state.get("execution_config"),
            workspace_files=state["workspace_files"],
        )
        llm_res = await ctx.llm_client.generate_structured(
            system_instruction=DEVELOPER_SYSTEM_INSTRUCTION,
            prompt=prompt,
            response_schema=DeveloperOutput,
        )
        dev_out: DeveloperOutput = llm_res.parsed
        base_cfg = dict(
            state.get("execution_config")
            or {
                "entrypoint": state["entrypoint"],
                "runtime": state["runtime"],
                "args": [],
                "mode": "script",
            }
        )
        dev_entrypoint = (
            ctx.workspace_manager.normalize_relative_path(dev_out.entrypoint)
            if dev_out.entrypoint and dev_out.entrypoint.strip()
            else base_cfg["entrypoint"]
        )

        exec_cfg = dict(base_cfg)
        if dev_out.execution is not None:
            exec_cfg = _normalize_execution_config(
                dev_out.execution,
                fallback_entrypoint=dev_entrypoint,
                default_runtime=state["runtime"],
                workspace_manager=ctx.workspace_manager,
            )
        elif exec_cfg.get("mode") != "module" and dev_out.entrypoint and dev_out.entrypoint.strip():
            exec_cfg["entrypoint"] = dev_entrypoint

        written = await commit_generated_files(
            ctx,
            project_id=project_id,
            run_id=run_id,
            files=dev_out.files,
            created_by=FileCreator.DEVELOPER,
        )
        merged_files = {**state["workspace_files"], **written}
        exec_cfg = _reconcile_execution_config_with_workspace(
            exec_cfg,
            fallback_cfg=base_cfg,
            workspace_files=merged_files,
        )
        entrypoint = exec_cfg["entrypoint"]

        updated_plan = dict(state["plan"] or {})
        updated_plan["execution"] = exec_cfg
        updated_plan["entrypoint"] = entrypoint
        token_usage = accumulate_token_usage(
            state["token_usage"],
            agent_name="developer",
            model=llm_res.model,
            prompt_tokens=llm_res.prompt_tokens,
            completion_tokens=llm_res.completion_tokens,
            total_tokens=llm_res.total_tokens,
        )

        await ctx.run_repo.update_tasks_status(
            run_id,
            from_statuses=[TaskStatus.IN_PROGRESS],
            to_status=TaskStatus.COMPLETED,
        )
        await ctx.run_repo.update_run(
            run_id,
            plan_json=updated_plan,
            token_usage_json=token_usage,
        )

        return {
            "entrypoint": entrypoint,
            "execution_config": exec_cfg,
            "plan": updated_plan,
            "workspace_files": merged_files,
            "token_usage": token_usage,
            "current_stage": "coding",
        }

    async def execute_app_node(state: AgentWorkflowState) -> dict[str, Any]:
        run_id = state["run_id"]
        project_id = state["project_id"]

        await ctx.run_repo.update_run(
            run_id,
            status=RunStatus.EXECUTING,
            current_stage="executing",
        )

        exec_cfg = dict(
            state.get("execution_config")
            or {
                "entrypoint": state["entrypoint"],
                "runtime": state["runtime"],
                "args": [],
                "mode": "script",
            }
        )
        # Validate entrypoint against actual workspace files on disk and recover if stale default was set
        if exec_cfg.get("mode") != "module":
            try:
                resolved_path, _ = ctx.workspace_manager.resolve_file_path(
                    project_id, exec_cfg["entrypoint"]
                )
                entry_exists = resolved_path.exists() and resolved_path.is_file()
            except Exception:
                entry_exists = False
            if not entry_exists:
                disk_files: dict[str, str] = {}
                for meta in ctx.workspace_manager.list_files(project_id):
                    try:
                        disk_files[meta.path] = ctx.workspace_manager.read_file(
                            project_id, meta.path
                        ).content
                    except Exception:
                        disk_files[meta.path] = ""
                reconciled = _reconcile_execution_config_with_workspace(
                    exec_cfg,
                    fallback_cfg={"entrypoint": state["entrypoint"], **exec_cfg},
                    workspace_files=disk_files or state["workspace_files"],
                )
                if reconciled["entrypoint"] != exec_cfg["entrypoint"]:
                    exec_cfg = reconciled
                    updated_plan = dict(state.get("plan") or {})
                    updated_plan["execution"] = exec_cfg
                    updated_plan["entrypoint"] = exec_cfg["entrypoint"]
                    await ctx.run_repo.update_run(run_id, plan_json=updated_plan)

        log = await ctx.execution_service.execute_project_code(
            project_id,
            ExecutionCreateRequest(
                execution_type=ExecutionType.APP_RUN,
                entrypoint=exec_cfg["entrypoint"],
                args=list(exec_cfg.get("args") or []),
                execution_mode=exec_cfg.get("mode", "script"),
            ),
            run_id=run_id,
            iteration=state["debug_iteration"],
        )
        app_passed = log.exit_code == 0 and not log.timed_out
        failure_kind, failure_diagnosis = _diagnose_app_execution_failure(
            command=log.command,
            exit_code=log.exit_code,
            stdout=log.stdout,
            stderr=log.stderr,
            timed_out=log.timed_out,
            exec_cfg=exec_cfg,
        )
        exec_summary = {
            "execution_log_id": log.id,
            "command": log.command,
            "exit_code": log.exit_code,
            "stdout": log.stdout,
            "stderr": log.stderr,
            "timed_out": log.timed_out,
            "duration_ms": log.duration_ms,
            "passed": app_passed,
            "failure_kind": failure_kind,
            "failure_diagnosis": failure_diagnosis,
            "usage_only_without_args": failure_kind == "missing_cli_args",
        }
        return {
            "entrypoint": exec_cfg["entrypoint"],
            "execution_config": exec_cfg,
            "latest_app_execution": exec_summary,
            "failure_source": None if app_passed else "app_run",
            "current_stage": "executing",
        }

    async def generate_tests_node(state: AgentWorkflowState) -> dict[str, Any]:
        run_id = state["run_id"]
        project_id = state["project_id"]

        await ctx.run_repo.update_run(
            run_id,
            status=RunStatus.TESTING,
            current_stage="generating_tests",
        )

        prompt = build_tester_prompt(
            user_prompt=state["user_prompt"],
            entrypoint=state["entrypoint"],
            plan=state["plan"],
            workspace_files=state["workspace_files"],
        )
        llm_res = await ctx.llm_client.generate_structured(
            system_instruction=TESTER_SYSTEM_INSTRUCTION,
            prompt=prompt,
            response_schema=TesterOutput,
        )
        tester_out: TesterOutput = llm_res.parsed
        written = await commit_generated_files(
            ctx,
            project_id=project_id,
            run_id=run_id,
            files=tester_out.test_files,
            created_by=FileCreator.TESTER,
        )
        merged_files = {**state["workspace_files"], **written}
        token_usage = accumulate_token_usage(
            state["token_usage"],
            agent_name="tester",
            model=llm_res.model,
            prompt_tokens=llm_res.prompt_tokens,
            completion_tokens=llm_res.completion_tokens,
            total_tokens=llm_res.total_tokens,
        )
        await ctx.run_repo.update_run(run_id, token_usage_json=token_usage)

        return {
            "workspace_files": merged_files,
            "tests_generated": True,
            "token_usage": token_usage,
            "current_stage": "generating_tests",
        }

    async def execute_tests_node(state: AgentWorkflowState) -> dict[str, Any]:
        run_id = state["run_id"]
        project_id = state["project_id"]

        await ctx.run_repo.update_run(
            run_id,
            status=RunStatus.TESTING,
            current_stage="testing",
        )

        log, parsed = await ctx.execution_service.execute_project_tests_structured(
            project_id,
            ExecutionCreateRequest(execution_type=ExecutionType.PYTEST),
            run_id=run_id,
            iteration=state["debug_iteration"],
        )
        test_record = await ctx.test_repo.create(
            run_id=run_id,
            execution_log_id=log.id,
            total_tests=parsed.total_tests,
            passed_tests=parsed.passed_tests,
            failed_tests=parsed.failed_tests,
            skipped_tests=parsed.skipped_tests,
            error_tests=parsed.error_tests,
            cases_json=parsed.cases,
        )

        test_exec_summary = {
            "execution_log_id": log.id,
            "command": log.command,
            "exit_code": log.exit_code,
            "stdout": log.stdout,
            "stderr": log.stderr,
            "timed_out": log.timed_out,
            "duration_ms": log.duration_ms,
            "failure_diagnosis": (
                "Pytest verification passed."
                if parsed.passed_all
                else f"Pytest exited with code {log.exit_code}: {parsed.failed_tests} failed, {parsed.error_tests} error(s)."
            ),
        }
        test_summary = {
            "test_result_id": test_record.id,
            "total_tests": parsed.total_tests,
            "passed_tests": parsed.passed_tests,
            "failed_tests": parsed.failed_tests,
            "skipped_tests": parsed.skipped_tests,
            "error_tests": parsed.error_tests,
            "collection_error": parsed.collection_error,
            "zero_tests_collected": parsed.zero_tests_collected,
            "timed_out": parsed.timed_out,
            "passed_all": parsed.passed_all,
        }
        return {
            "latest_test_execution": test_exec_summary,
            "test_summary": test_summary,
            "failure_source": None if parsed.passed_all else "pytest",
            "current_stage": "testing",
        }

    async def debugger_node(state: AgentWorkflowState) -> dict[str, Any]:
        effective_max = min(state["max_debug_iterations"], HARD_MAX_DEBUG_ITERATIONS)
        if state["debug_iteration"] >= effective_max:
            raise RuntimeError(
                f"Debugger invocation blocked: retry budget ({effective_max}) exhausted."
            )

        next_iteration = state["debug_iteration"] + 1
        run_id = state["run_id"]
        project_id = state["project_id"]

        await ctx.run_repo.update_run(
            run_id,
            status=RunStatus.DEBUGGING,
            current_stage="debugging",
            debug_iterations=next_iteration,
        )

        failure_source = state.get("failure_source")
        latest_exec = (
            state.get("latest_test_execution")
            if failure_source == "pytest"
            else state.get("latest_app_execution")
        )
        prompt = build_debugger_prompt(
            user_prompt=state["user_prompt"],
            entrypoint=state["entrypoint"],
            execution_config=state.get("execution_config"),
            failure_source=failure_source,
            latest_execution=latest_exec,
            test_summary=state.get("test_summary"),
            workspace_files=state["workspace_files"],
            debug_iteration=next_iteration,
        )
        llm_res = await ctx.llm_client.generate_structured(
            system_instruction=DEBUGGER_SYSTEM_INSTRUCTION,
            prompt=prompt,
            response_schema=DebuggerOutput,
        )
        dbg_out: DebuggerOutput = llm_res.parsed

        base_cfg = dict(
            state.get("execution_config")
            or {
                "entrypoint": state["entrypoint"],
                "runtime": state["runtime"],
                "args": [],
                "mode": "script",
            }
        )
        exec_cfg = dict(base_cfg)
        if dbg_out.execution is not None:
            fallback_entry = (
                ctx.workspace_manager.normalize_relative_path(dbg_out.entrypoint)
                if dbg_out.entrypoint
                else exec_cfg["entrypoint"]
            )
            exec_cfg = _normalize_execution_config(
                dbg_out.execution,
                fallback_entrypoint=fallback_entry,
                default_runtime=state["runtime"],
                workspace_manager=ctx.workspace_manager,
            )
        elif dbg_out.entrypoint:
            exec_cfg["entrypoint"] = ctx.workspace_manager.normalize_relative_path(
                dbg_out.entrypoint
            )

        written: dict[str, str] = {}
        if dbg_out.files:
            written = await commit_generated_files(
                ctx,
                project_id=project_id,
                run_id=run_id,
                files=dbg_out.files,
                created_by=FileCreator.DEBUGGER,
            )
        merged_files = {**state["workspace_files"], **written}
        exec_cfg = _reconcile_execution_config_with_workspace(
            exec_cfg,
            fallback_cfg=base_cfg,
            workspace_files=merged_files,
        )
        entrypoint = exec_cfg["entrypoint"]
        updated_plan = dict(state["plan"] or {})
        updated_plan["execution"] = exec_cfg
        updated_plan["entrypoint"] = entrypoint
        token_usage = accumulate_token_usage(
            state["token_usage"],
            agent_name="debugger",
            model=llm_res.model,
            prompt_tokens=llm_res.prompt_tokens,
            completion_tokens=llm_res.completion_tokens,
            total_tokens=llm_res.total_tokens,
        )
        await ctx.run_repo.update_run(
            run_id,
            plan_json=updated_plan,
            token_usage_json=token_usage,
        )

        return {
            "entrypoint": entrypoint,
            "execution_config": exec_cfg,
            "plan": updated_plan,
            "workspace_files": merged_files,
            "debug_iteration": next_iteration,
            "token_usage": token_usage,
            "current_stage": "debugging",
        }

    async def finalize_node(state: AgentWorkflowState) -> dict[str, Any]:
        app_exec = state.get("latest_app_execution") or {}
        test_summary = state.get("test_summary") or {}

        app_passed = app_exec.get("exit_code") == 0 and not app_exec.get("timed_out", False)
        app_non_blocking_usage = bool(app_exec.get("usage_only_without_args", False))
        tests_passed = bool(test_summary.get("passed_all", False))

        if (app_passed or app_non_blocking_usage) and tests_passed:
            final_status = RunStatus.COMPLETED
            final_stage = "completed"
            error_summary: str | None = None
            task_final_status = TaskStatus.COMPLETED
        else:
            final_status = RunStatus.COMPLETED_WITH_FAILURES
            final_stage = "completed_with_failures"
            task_final_status = TaskStatus.FAILED
            if not app_passed and not app_non_blocking_usage:
                reason = (
                    "Application execution timed out"
                    if app_exec.get("timed_out")
                    else f"Application exited with code {app_exec.get('exit_code')}"
                )
                detail = str(app_exec.get("stderr") or app_exec.get("stdout") or "").strip()[:500]
                error_summary = f"{reason} after {state['debug_iteration']} debug iteration(s). {detail}".strip()
            else:
                error_summary = (
                    f"Pytest verification failed after {state['debug_iteration']} debug iteration(s): "
                    f"total={test_summary.get('total_tests', 0)}, "
                    f"failed={test_summary.get('failed_tests', 0)}, "
                    f"errors={test_summary.get('error_tests', 0)}, "
                    f"timed_out={test_summary.get('timed_out', False)}."
                )

        await ctx.run_repo.finalize_terminal_run(
            state["run_id"],
            status=final_status,
            current_stage=final_stage,
            debug_iterations=state["debug_iteration"],
            error_summary=error_summary,
            token_usage_json=state["token_usage"],
            task_final_status=task_final_status,
        )

        return {
            "final_status": final_status.value,
            "current_stage": final_stage,
            "error_summary": error_summary,
        }

    return {
        "planner": planner_node,
        "developer": developer_node,
        "execute_app": execute_app_node,
        "generate_tests": generate_tests_node,
        "execute_tests": execute_tests_node,
        "debugger": debugger_node,
        "finalize": finalize_node,
    }


def route_after_app_execution(
    state: AgentWorkflowState,
) -> Literal["generate_tests", "execute_tests", "debugger", "finalize"]:
    """Route after app execution: debug on failure (<=3), or proceed to tests."""
    app_exec = state.get("latest_app_execution") or {}
    app_passed = app_exec.get("exit_code") == 0 and not app_exec.get("timed_out", False)
    if app_passed:
        return "execute_tests" if state.get("tests_generated") else "generate_tests"

    effective_max = min(state["max_debug_iterations"], HARD_MAX_DEBUG_ITERATIONS)
    if state["debug_iteration"] < effective_max:
        return "debugger"
    if app_exec.get("usage_only_without_args"):
        return "execute_tests" if state.get("tests_generated") else "generate_tests"
    return "finalize"


def route_after_tests(
    state: AgentWorkflowState,
) -> Literal["debugger", "finalize"]:
    """Route after pytest execution: finalize on full pass, or debug within budget."""
    test_summary = state.get("test_summary") or {}
    if bool(test_summary.get("passed_all", False)):
        return "finalize"

    effective_max = min(state["max_debug_iterations"], HARD_MAX_DEBUG_ITERATIONS)
    if state["debug_iteration"] < effective_max:
        return "debugger"
    return "finalize"
