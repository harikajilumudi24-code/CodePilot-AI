from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agents.graph import build_agent_graph
from app.agents.nodes import AgentRuntimeContext, commit_generated_files
from app.agents.state import (
    HARD_MAX_DEBUG_ITERATIONS,
    AgentWorkflowState,
    create_initial_token_usage,
)
from app.db.models.agent_run import RunStatus
from app.db.models.project_file import FileCreator
from app.db.models.run_task import TaskStatus
from app.db.repositories.agent_run_repository import AgentRunRepository
from app.db.repositories.project_file_repository import ProjectFileRepository
from app.db.repositories.project_repository import ProjectRepository
from app.db.repositories.test_result_repository import TestResultRepository
from app.schemas.agent_outputs import (
    DebuggerOutput,
    DeveloperOutput,
    ExecutionConfigSchema,
    GeneratedFileSpec,
    PlannedTaskSchema,
    PlannerOutput,
    TesterOutput,
)
from app.services.execution_service import ExecutionService
from app.services.llm.gemini_client import LLMCallResult
from app.services.sandbox_executor import (
    PYTEST_REPORT_MARKER,
    DockerSandboxExecutor,
    RawContainerResult,
    SandboxConfig,
)
from app.services.workspace_manager import InvalidWorkspacePathError, WorkspaceManager


class ScriptedLLMClient:
    def __init__(self, responses: list[Any]) -> None:
        self._responses = list(responses)
        self.calls: list[str] = []
        self.prompts: list[tuple[str, str]] = []

    async def generate_structured(
        self,
        *,
        system_instruction: str,
        prompt: str,
        response_schema: type[Any],
        temperature: float | None = None,
    ) -> LLMCallResult[Any]:
        self.calls.append(response_schema.__name__)
        self.prompts.append((response_schema.__name__, prompt))
        item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        assert isinstance(item, response_schema)
        return LLMCallResult(
            parsed=item,
            model="gemini-2.5-flash",
            prompt_tokens=100,
            completion_tokens=50,
            total_tokens=150,
        )


class ScriptedDockerRunner:
    def __init__(self, outcomes: list[RawContainerResult]) -> None:
        self._outcomes = list(outcomes)
        self.commands: list[list[str]] = []

    async def run_container(
        self,
        docker_args: list[str],
        *,
        container_name: str,
        timeout_seconds: int,
        max_output_bytes: int,
    ) -> RawContainerResult:
        self.commands.append(docker_args)
        return self._outcomes.pop(0)


def _pytest_ok_stdout() -> str:
    payload = {
        "exit_code": 0,
        "xml_present": True,
        "suites": [{"tests": 2, "failures": 0, "errors": 0, "skipped": 0}],
        "cases": [
            {"classname": "tests.test_app", "name": "test_1", "status": "passed", "duration": "0.01", "message": ""},
            {"classname": "tests.test_app", "name": "test_2", "status": "passed", "duration": "0.01", "message": ""},
        ],
    }
    return f"tests/test_app.py::test_1 PASSED\n{PYTEST_REPORT_MARKER}{json.dumps(payload)}"


def _pytest_fail_stdout() -> str:
    payload = {
        "exit_code": 1,
        "xml_present": True,
        "suites": [{"tests": 1, "failures": 1, "errors": 0, "skipped": 0}],
        "cases": [
            {"classname": "tests.test_app", "name": "test_1", "status": "failed", "duration": "0.01", "message": "AssertionError"},
        ],
    }
    return f"tests/test_app.py::test_1 FAILED\n{PYTEST_REPORT_MARKER}{json.dumps(payload)}"


def _pytest_zero_stdout() -> str:
    payload = {
        "exit_code": 5,
        "xml_present": True,
        "suites": [{"tests": 0, "failures": 0, "errors": 0, "skipped": 0}],
        "cases": [],
    }
    return f"collected 0 items\n{PYTEST_REPORT_MARKER}{json.dumps(payload)}"


def _planner_out() -> PlannerOutput:
    return PlannerOutput(
        summary="Build calculator CLI",
        entrypoint="main.py",
        tasks=[
            PlannedTaskSchema(
                sequence_order=1,
                title="Implement calculator",
                description="Create main.py",
                target_files=["main.py"],
            )
        ],
    )


def _dev_out(code: str = "print('ok')\n") -> DeveloperOutput:
    return DeveloperOutput(
        summary="Created main.py",
        entrypoint="main.py",
        files=[GeneratedFileSpec(path="main.py", content=code)],
    )


def _tester_out() -> TesterOutput:
    return TesterOutput(
        test_strategy="Unit test main",
        test_files=[
            GeneratedFileSpec(path="tests/test_app.py", content="def test_1():\n    assert True\n")
        ],
    )


def _debugger_out(code: str = "print('fixed')\n") -> DebuggerOutput:
    return DebuggerOutput(
        diagnosis="Fixed bug",
        root_cause="Logic error",
        files=[GeneratedFileSpec(path="main.py", content=code)],
    )


async def _setup_run_ctx(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
    *,
    llm_responses: list[Any],
    docker_outcomes: list[RawContainerResult],
    max_debug_iterations: int = 3,
):
    ws_manager = WorkspaceManager(tmp_path / "workspaces")
    runner = ScriptedDockerRunner(docker_outcomes)
    executor = DockerSandboxExecutor(ws_manager, SandboxConfig(), runner=runner)

    session = session_factory()
    proj = await ProjectRepository(session).create(
        name="Workflow Project",
        description="Test",
        runtime="python-3.11",
    )
    run_repo = AgentRunRepository(session)
    run = await run_repo.create_run(
        project_id=proj.id,
        prompt="Build calculator",
        max_debug_iterations=max_debug_iterations,
    )
    ctx = AgentRuntimeContext(
        session=session,
        session_factory=session_factory,
        llm_client=ScriptedLLMClient(llm_responses),
        workspace_manager=ws_manager,
        execution_service=ExecutionService(
            session,
            workspace_manager=ws_manager,
            sandbox_executor=executor,
        ),
        run_repo=run_repo,
        file_repo=ProjectFileRepository(session),
        test_repo=TestResultRepository(session),
    )
    initial_state: AgentWorkflowState = {
        "run_id": run.id,
        "project_id": proj.id,
        "runtime": proj.runtime,
        "user_prompt": run.prompt,
        "project_description": proj.description,
        "entrypoint": "main.py",
        "execution_config": {
            "entrypoint": "main.py",
            "runtime": proj.runtime,
            "args": [],
            "mode": "script",
        },
        "plan": None,
        "tasks": [],
        "workspace_files": {},
        "tests_generated": False,
        "failure_source": None,
        "latest_app_execution": None,
        "latest_test_execution": None,
        "test_summary": None,
        "debug_iteration": 0,
        "max_debug_iterations": max_debug_iterations,
        "current_stage": "queued",
        "final_status": "",
        "error_summary": None,
        "token_usage": create_initial_token_usage(),
    }
    return session, proj.id, run.id, ctx, initial_state, runner


@pytest.mark.asyncio
async def test_workflow_happy_path(
    db_session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
) -> None:
    session, project_id, run_id, ctx, state, runner = await _setup_run_ctx(
        db_session_factory,
        tmp_path,
        llm_responses=[_planner_out(), _dev_out(), _tester_out()],
        docker_outcomes=[
            RawContainerResult(exit_code=0, stdout="ok\n", stderr="", timed_out=False, duration_ms=10),
            RawContainerResult(exit_code=0, stdout=_pytest_ok_stdout(), stderr="", timed_out=False, duration_ms=20),
        ],
    )
    try:
        graph = build_agent_graph(ctx)
        final_state = await graph.ainvoke(state)

        assert final_state["final_status"] == RunStatus.COMPLETED.value
        assert final_state["debug_iteration"] == 0
        assert ctx.llm_client.calls == ["PlannerOutput", "DeveloperOutput", "TesterOutput"]
        assert len(runner.commands) == 2

        detail = await ctx.run_repo.get_detail_by_id(project_id, run_id)
        assert detail is not None
        assert detail.status == RunStatus.COMPLETED
        assert detail.completed_at is not None
        assert all(t.status == TaskStatus.COMPLETED for t in detail.tasks)
        assert len(detail.files) == 2
        assert len(detail.execution_logs) == 2
        assert len(detail.test_results) == 1
        assert detail.test_results[0].passed_tests == 2
        assert detail.token_usage_json["total"]["total_tokens"] == 450
    finally:
        await session.close()


@pytest.mark.asyncio
async def test_workflow_pytest_failure_routes_to_debugger_then_reruns_app_and_tests(
    db_session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
) -> None:
    session, project_id, run_id, ctx, state, _runner = await _setup_run_ctx(
        db_session_factory,
        tmp_path,
        llm_responses=[_planner_out(), _dev_out("print('v1')\n"), _tester_out(), _debugger_out("print('v2')\n")],
        docker_outcomes=[
            RawContainerResult(exit_code=0, stdout="v1\n", stderr="", timed_out=False, duration_ms=10),
            RawContainerResult(exit_code=1, stdout=_pytest_fail_stdout(), stderr="", timed_out=False, duration_ms=15),
            RawContainerResult(exit_code=0, stdout="v2\n", stderr="", timed_out=False, duration_ms=10),
            RawContainerResult(exit_code=0, stdout=_pytest_ok_stdout(), stderr="", timed_out=False, duration_ms=20),
        ],
    )
    try:
        graph = build_agent_graph(ctx)
        final_state = await graph.ainvoke(state)

        assert final_state["final_status"] == RunStatus.COMPLETED.value
        assert final_state["debug_iteration"] == 1
        # TesterOutput is NOT regenerated on rerun after debugger fixes pytest failure
        assert ctx.llm_client.calls == ["PlannerOutput", "DeveloperOutput", "TesterOutput", "DebuggerOutput"]

        snapshots = await ctx.file_repo.list_by_run(run_id)
        main_versions = [s for s in snapshots if s.file_path == "main.py"]
        assert [s.version for s in main_versions] == [1, 2]
        assert main_versions[1].created_by == FileCreator.DEBUGGER
    finally:
        await session.close()


@pytest.mark.asyncio
async def test_workflow_hard_caps_debug_retries_at_three(
    db_session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
) -> None:
    # Even if state receives max_debug_iterations=10, HARD_MAX_DEBUG_ITERATIONS=3 caps debugger calls.
    session, project_id, run_id, ctx, state, _runner = await _setup_run_ctx(
        db_session_factory,
        tmp_path,
        llm_responses=[
            _planner_out(),
            _dev_out(),
            _debugger_out("print('try1')\n"),
            _debugger_out("print('try2')\n"),
            _debugger_out("print('try3')\n"),
            _debugger_out("print('should_not_run')\n"),
        ],
        docker_outcomes=[
            RawContainerResult(exit_code=1, stdout="", stderr="err0", timed_out=False, duration_ms=5),
            RawContainerResult(exit_code=1, stdout="", stderr="err1", timed_out=False, duration_ms=5),
            RawContainerResult(exit_code=1, stdout="", stderr="err2", timed_out=False, duration_ms=5),
            RawContainerResult(exit_code=1, stdout="", stderr="err3", timed_out=False, duration_ms=5),
        ],
        max_debug_iterations=10,
    )
    try:
        graph = build_agent_graph(ctx)
        final_state = await graph.ainvoke(state)

        assert final_state["debug_iteration"] == HARD_MAX_DEBUG_ITERATIONS
        assert final_state["final_status"] == RunStatus.COMPLETED_WITH_FAILURES.value
        assert ctx.llm_client.calls.count("DebuggerOutput") == 3

        detail = await ctx.run_repo.get_detail_by_id(project_id, run_id)
        assert detail is not None
        assert detail.status == RunStatus.COMPLETED_WITH_FAILURES
        assert detail.completed_at is not None
        assert all(t.status != TaskStatus.IN_PROGRESS for t in detail.tasks)
    finally:
        await session.close()


@pytest.mark.asyncio
async def test_workflow_zero_tests_collected_never_passes(
    db_session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
) -> None:
    session, _project_id, _run_id, ctx, state, _runner = await _setup_run_ctx(
        db_session_factory,
        tmp_path,
        llm_responses=[
            _planner_out(),
            _dev_out(),
            _tester_out(),
            _debugger_out("print('try1')\n"),
        ],
        docker_outcomes=[
            RawContainerResult(exit_code=0, stdout="ok", stderr="", timed_out=False, duration_ms=5),
            RawContainerResult(exit_code=5, stdout=_pytest_zero_stdout(), stderr="", timed_out=False, duration_ms=5),
            RawContainerResult(exit_code=0, stdout="ok", stderr="", timed_out=False, duration_ms=5),
            RawContainerResult(exit_code=0, stdout=_pytest_ok_stdout(), stderr="", timed_out=False, duration_ms=5),
        ],
        max_debug_iterations=1,
    )
    try:
        graph = build_agent_graph(ctx)
        final_state = await graph.ainvoke(state)
        assert final_state["debug_iteration"] == 1
        assert final_state["final_status"] == RunStatus.COMPLETED.value
    finally:
        await session.close()


@pytest.mark.asyncio
async def test_atomic_file_batch_rollback_on_validation_and_db_failure(
    db_session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session, project_id, run_id, ctx, _state, _runner = await _setup_run_ctx(
        db_session_factory,
        tmp_path,
        llm_responses=[],
        docker_outcomes=[],
    )
    try:
        # Establish initial committed file v1
        await commit_generated_files(
            ctx,
            project_id=project_id,
            run_id=run_id,
            files=[GeneratedFileSpec(path="main.py", content="initial_v1 = True\n")],
            created_by=FileCreator.DEVELOPER,
        )

        # 1. Invalid second file in batch must leave existing file untouched and create 0 new files
        with pytest.raises(InvalidWorkspacePathError):
            await commit_generated_files(
                ctx,
                project_id=project_id,
                run_id=run_id,
                files=[
                    GeneratedFileSpec(path="main.py", content="corrupted = True\n"),
                    GeneratedFileSpec(path="../escape.py", content="evil = True\n"),
                ],
                created_by=FileCreator.DEBUGGER,
            )
        assert ctx.workspace_manager.read_file(project_id, "main.py").content == "initial_v1 = True\n"

        # 2. DB commit failure must roll back BOTH overwritten and newly created workspace files
        async def failing_commit() -> None:
            raise RuntimeError("Simulated MySQL commit failure")

        monkeypatch.setattr(ctx.session, "commit", failing_commit)

        with pytest.raises(RuntimeError, match="Simulated MySQL commit failure"):
            await commit_generated_files(
                ctx,
                project_id=project_id,
                run_id=run_id,
                files=[
                    GeneratedFileSpec(path="main.py", content="uncommitted_v2 = True\n"),
                    GeneratedFileSpec(path="helper.py", content="uncommitted_new = True\n"),
                ],
                created_by=FileCreator.DEBUGGER,
            )

        assert ctx.workspace_manager.read_file(project_id, "main.py").content == "initial_v1 = True\n"
        assert [f.path for f in ctx.workspace_manager.list_files(project_id)] == ["main.py"]
        assert len(await ctx.file_repo.list_by_run(run_id)) == 1
    finally:
        await session.close()


@pytest.mark.asyncio
async def test_uncertain_commit_reconciliation_preserves_committed_files(
    db_session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio

    session, project_id, run_id, ctx, _state, _runner = await _setup_run_ctx(
        db_session_factory,
        tmp_path,
        llm_responses=[],
        docker_outcomes=[],
    )
    try:
        await commit_generated_files(
            ctx,
            project_id=project_id,
            run_id=run_id,
            files=[GeneratedFileSpec(path="main.py", content="v1\n")],
            created_by=FileCreator.DEVELOPER,
        )

        # Case A: Cancellation hits BEFORE commit lands -> filesystem rolls back to v1
        async def cancel_before_commit() -> None:
            raise asyncio.CancelledError()

        monkeypatch.setattr(ctx.session, "commit", cancel_before_commit)
        with pytest.raises(asyncio.CancelledError):
            await commit_generated_files(
                ctx,
                project_id=project_id,
                run_id=run_id,
                files=[GeneratedFileSpec(path="main.py", content="v2_uncommitted\n")],
                created_by=FileCreator.DEBUGGER,
            )
        await ctx.session.rollback()
        assert ctx.workspace_manager.read_file(project_id, "main.py").content == "v1\n"

        # Case B: DB commit actually succeeded, then cancellation arrives -> v2 MUST stay on disk
        monkeypatch.undo()
        real_commit = ctx.session.commit

        async def commit_then_cancel() -> None:
            await real_commit()
            raise asyncio.CancelledError()

        monkeypatch.setattr(ctx.session, "commit", commit_then_cancel)
        with pytest.raises(asyncio.CancelledError):
            await commit_generated_files(
                ctx,
                project_id=project_id,
                run_id=run_id,
                files=[GeneratedFileSpec(path="main.py", content="v2_committed\n")],
                created_by=FileCreator.DEBUGGER,
            )
        assert ctx.workspace_manager.read_file(project_id, "main.py").content == "v2_committed\n"
    finally:
        await session.close()


@pytest.mark.asyncio
async def test_workflow_cli_smoke_test_with_args_followed_by_pytest(
    db_session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
) -> None:
    cli_plan = PlannerOutput(
        summary="Build CLI calculator",
        entrypoint="main.py",
        execution=ExecutionConfigSchema(
            entrypoint="main.py",
            runtime="python-3.11",
            args=["add", "5", "3"],
            mode="cli",
        ),
        tasks=[
            PlannedTaskSchema(
                sequence_order=1,
                title="Implement CLI calculator",
                description="Create main.py accepting <op> <a> <b>",
                target_files=["main.py"],
            )
        ],
    )
    session, project_id, run_id, ctx, state, runner = await _setup_run_ctx(
        db_session_factory,
        tmp_path,
        llm_responses=[cli_plan, _dev_out("print('8')\n"), _tester_out()],
        docker_outcomes=[
            RawContainerResult(exit_code=0, stdout="8\n", stderr="", timed_out=False, duration_ms=10),
            RawContainerResult(exit_code=0, stdout=_pytest_ok_stdout(), stderr="", timed_out=False, duration_ms=20),
        ],
    )
    try:
        graph = build_agent_graph(ctx)
        final_state = await graph.ainvoke(state)

        assert final_state["final_status"] == RunStatus.COMPLETED.value
        assert final_state["debug_iteration"] == 0
        assert runner.commands[0][-6:] == ["python3", "-u", "main.py", "add", "5", "3"]

        detail = await ctx.run_repo.get_detail_by_id(project_id, run_id)
        assert detail is not None
        assert detail.plan_json is not None
        assert detail.plan_json["execution"] == {
            "entrypoint": "main.py",
            "runtime": "python-3.11",
            "args": ["add", "5", "3"],
            "mode": "cli",
        }
        assert len(detail.execution_logs) == 2
        assert detail.execution_logs[0].command == "python3 -u main.py add 5 3"
        assert len(detail.test_results) == 1
        assert detail.test_results[0].passed_tests == 2
    finally:
        await session.close()


@pytest.mark.asyncio
async def test_workflow_missing_cli_args_fixed_via_debugger_execution_config_without_rewriting_files(
    db_session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
) -> None:
    # Planner forgot CLI args (args=[]), CLI prints usage and exits with code 1.
    # Debugger receives exact command/stderr/diagnosis and fixes execution.args with files=[].
    debugger_exec_fix = DebuggerOutput(
        diagnosis="CLI requires <op> <a> <b> arguments; smoke-test args were empty.",
        root_cause="Missing execution.args in smoke-test configuration.",
        execution=ExecutionConfigSchema(
            entrypoint="main.py",
            runtime="python-3.11",
            args=["add", "5", "3"],
            mode="cli",
        ),
        files=[],
    )
    session, project_id, run_id, ctx, state, runner = await _setup_run_ctx(
        db_session_factory,
        tmp_path,
        llm_responses=[_planner_out(), _dev_out("print('cli')\n"), debugger_exec_fix, _tester_out()],
        docker_outcomes=[
            RawContainerResult(
                exit_code=1,
                stdout="",
                stderr="usage: main.py <operation> <a> <b>\n",
                timed_out=False,
                duration_ms=8,
            ),
            RawContainerResult(exit_code=0, stdout="8\n", stderr="", timed_out=False, duration_ms=10),
            RawContainerResult(exit_code=0, stdout=_pytest_ok_stdout(), stderr="", timed_out=False, duration_ms=20),
        ],
    )
    try:
        graph = build_agent_graph(ctx)
        final_state = await graph.ainvoke(state)

        assert final_state["final_status"] == RunStatus.COMPLETED.value
        assert final_state["debug_iteration"] == 1
        assert runner.commands[0][-3:] == ["python3", "-u", "main.py"]
        assert runner.commands[1][-6:] == ["python3", "-u", "main.py", "add", "5", "3"]

        # Verify debugger prompt included executed command, exit code, stderr, and missing_cli_args hint
        dbg_prompts = [p for name, p in ctx.llm_client.prompts if name == "DebuggerOutput"]
        assert len(dbg_prompts) == 1
        assert "Executed Command: python3 -u main.py" in dbg_prompts[0]
        assert "Exit Code: 1" in dbg_prompts[0]
        assert "usage: main.py <operation> <a> <b>" in dbg_prompts[0]
        assert "execution.args" in dbg_prompts[0]

        # Verify source file was NOT unnecessarily modified/re-snapshotted
        detail = await ctx.run_repo.get_detail_by_id(project_id, run_id)
        assert detail is not None
        assert len(detail.files) == 2
        assert detail.plan_json["execution"]["args"] == ["add", "5", "3"]
        assert len(detail.test_results) == 1
    finally:
        await session.close()


@pytest.mark.asyncio
async def test_workflow_expected_cli_usage_unconfigured_still_runs_pytest(
    db_session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
) -> None:
    # Even if retries are exhausted while CLI prints expected usage with args=[],
    # pytest still executes independently and verifies the project.
    debugger_still_no_args = DebuggerOutput(
        diagnosis="Reviewed usage output",
        root_cause="No args configured",
        execution=ExecutionConfigSchema(
            entrypoint="main.py",
            runtime="python-3.11",
            args=[],
            mode="script",
        ),
        files=[],
    )
    session, project_id, run_id, ctx, state, _runner = await _setup_run_ctx(
        db_session_factory,
        tmp_path,
        llm_responses=[_planner_out(), _dev_out(), debugger_still_no_args, _tester_out()],
        docker_outcomes=[
            RawContainerResult(exit_code=2, stdout="", stderr="usage: main.py [-h] op a b\n", timed_out=False, duration_ms=5),
            RawContainerResult(exit_code=2, stdout="", stderr="usage: main.py [-h] op a b\n", timed_out=False, duration_ms=5),
            RawContainerResult(exit_code=0, stdout=_pytest_ok_stdout(), stderr="", timed_out=False, duration_ms=15),
        ],
        max_debug_iterations=1,
    )
    try:
        graph = build_agent_graph(ctx)
        final_state = await graph.ainvoke(state)

        assert final_state["final_status"] == RunStatus.COMPLETED.value
        detail = await ctx.run_repo.get_detail_by_id(project_id, run_id)
        assert detail is not None
        assert len(detail.test_results) == 1
        assert detail.test_results[0].passed_tests == 2
    finally:
        await session.close()


@pytest.mark.asyncio
async def test_workflow_failed_cli_smoke_test_bounded_debugging(
    db_session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
) -> None:
    cli_plan = PlannerOutput(
        summary="Build CLI calculator",
        entrypoint="main.py",
        execution=ExecutionConfigSchema(
            entrypoint="main.py",
            runtime="python-3.11",
            args=["divide", "5", "0"],
            mode="cli",
        ),
        tasks=[
            PlannedTaskSchema(
                sequence_order=1,
                title="Implement CLI calculator",
                description="Create main.py",
                target_files=["main.py"],
            )
        ],
    )
    session, project_id, run_id, ctx, state, _runner = await _setup_run_ctx(
        db_session_factory,
        tmp_path,
        llm_responses=[
            cli_plan,
            _dev_out(),
            _debugger_out("print('try1')\n"),
            _debugger_out("print('try2')\n"),
            _debugger_out("print('try3')\n"),
        ],
        docker_outcomes=[
            RawContainerResult(exit_code=1, stdout="", stderr="Traceback: ZeroDivisionError", timed_out=False, duration_ms=5),
            RawContainerResult(exit_code=1, stdout="", stderr="Traceback: ZeroDivisionError", timed_out=False, duration_ms=5),
            RawContainerResult(exit_code=1, stdout="", stderr="Traceback: ZeroDivisionError", timed_out=False, duration_ms=5),
            RawContainerResult(exit_code=1, stdout="", stderr="Traceback: ZeroDivisionError", timed_out=False, duration_ms=5),
        ],
        max_debug_iterations=3,
    )
    try:
        graph = build_agent_graph(ctx)
        final_state = await graph.ainvoke(state)

        assert final_state["debug_iteration"] == HARD_MAX_DEBUG_ITERATIONS
        assert final_state["final_status"] == RunStatus.COMPLETED_WITH_FAILURES.value
        assert ctx.llm_client.calls.count("DebuggerOutput") == 3
    finally:
        await session.close()


@pytest.mark.asyncio
async def test_workflow_missing_dependency_fixed_via_debugger_and_shared_env(
    db_session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
) -> None:
    plan = PlannerOutput(
        summary="Build web service",
        entrypoint="app.py",
        execution=ExecutionConfigSchema(
            entrypoint="app.py",
            runtime="python-3.11",
            args=[],
            mode="script",
        ),
        tasks=[
            PlannedTaskSchema(
                sequence_order=1,
                title="Create app.py",
                description="Generate app.py and requirements.txt",
                target_files=["app.py", "requirements.txt"],
            )
        ],
    )
    dev_missing_reqs = DeveloperOutput(
        summary="Generated app.py",
        entrypoint="app.py",
        files=[
            GeneratedFileSpec(
                path="app.py",
                content="import samplepkg\nprint('ok')\n",
            )
        ],
    )
    dbg_adds_reqs = DebuggerOutput(
        diagnosis="Missing external dependency 'samplepkg' in requirements.txt",
        root_cause="ModuleNotFoundError: No module named 'samplepkg'",
        files=[
            GeneratedFileSpec(
                path="requirements.txt",
                content="samplepkg>=1.0.0\n",
            )
        ],
    )
    tester = TesterOutput(
        test_strategy="Verify app",
        test_files=[
            GeneratedFileSpec(
                path="tests/test_app.py",
                content="import samplepkg\ndef test_ok():\n    assert True\n",
            )
        ],
    )

    session, project_id, run_id, ctx, state, runner = await _setup_run_ctx(
        db_session_factory,
        tmp_path,
        llm_responses=[plan, dev_missing_reqs, dbg_adds_reqs, tester],
        docker_outcomes=[
            # 1) Initial execute_app fails due to missing dependency
            RawContainerResult(
                exit_code=1,
                stdout="",
                stderr="Traceback (most recent call last):\nModuleNotFoundError: No module named 'samplepkg'\n",
                timed_out=False,
                duration_ms=8,
            ),
            # 2) After debugger creates requirements.txt -> controlled pip install succeeds
            RawContainerResult(
                exit_code=0,
                stdout="Successfully installed samplepkg-1.2.0\n",
                stderr="",
                timed_out=False,
                duration_ms=250,
            ),
            # 3) execute_app succeeds using installed dependency
            RawContainerResult(
                exit_code=0,
                stdout="ok\n",
                stderr="",
                timed_out=False,
                duration_ms=15,
            ),
            # 4) execute_tests hits cache and uses exact same PYTHONPATH environment
            RawContainerResult(
                exit_code=0,
                stdout=_pytest_ok_stdout(),
                stderr="",
                timed_out=False,
                duration_ms=25,
            ),
        ],
    )
    try:
        graph = build_agent_graph(ctx)
        final_state = await graph.ainvoke(state)

        assert final_state["final_status"] == RunStatus.COMPLETED.value
        assert final_state["debug_iteration"] == 1
        # Existing app.py preserved while requirements.txt added
        assert "app.py" in final_state["workspace_files"]
        assert "requirements.txt" in final_state["workspace_files"]

        # Verify 4 container invocations: app_fail, pip_install (bridge), app_ok (none + PYTHONPATH), pytest (none + PYTHONPATH)
        assert len(runner.commands) == 4
        assert "--network=bridge" in runner.commands[1]
        assert "--target=/workspace/.codepilot_deps" in runner.commands[1]
        assert "--network=none" in runner.commands[2]
        assert "PYTHONPATH=/workspace/.codepilot_deps" in runner.commands[2]
        assert "--network=none" in runner.commands[3]
        assert "PYTHONPATH=/workspace/.codepilot_deps" in runner.commands[3]

        detail = await ctx.run_repo.get_detail_by_id(project_id, run_id)
        assert detail is not None
        assert detail.status == RunStatus.COMPLETED
        assert len(detail.test_results) == 1
        assert detail.test_results[0].passed_tests == 2
    finally:
        await session.close()


@pytest.mark.asyncio
async def test_workflow_pip_install_failure_routes_to_debugger_and_preserves_existing_deps(
    db_session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
) -> None:
    session, project_id, run_id, ctx, state, runner = await _setup_run_ctx(
        db_session_factory,
        tmp_path,
        llm_responses=[
            _planner_out(),
            DeveloperOutput(
                summary="Incremental update adding bad dependency",
                entrypoint="main.py",
                files=[
                    GeneratedFileSpec(path="requirements.txt", content="requests>=2.31\ntypo-pkg-404\n"),
                ],
            ),
            DebuggerOutput(
                diagnosis="Fixed typo package in requirements.txt while preserving requests",
                root_cause="pip could not find typo-pkg-404",
                files=[
                    GeneratedFileSpec(path="requirements.txt", content="requests>=2.31\nhttpx>=0.27\n"),
                ],
            ),
            _tester_out(),
        ],
        docker_outcomes=[
            # 1) pip install fails -> app container must NOT run
            RawContainerResult(
                exit_code=1,
                stdout="",
                stderr="ERROR: No matching distribution found for typo-pkg-404",
                timed_out=False,
                duration_ms=110,
            ),
            # 2) Debugger fixes requirements.txt -> pip install succeeds
            RawContainerResult(
                exit_code=0,
                stdout="Successfully installed requests-2.32.3 httpx-0.27.2\n",
                stderr="",
                timed_out=False,
                duration_ms=300,
            ),
            # 3) app executes cleanly
            RawContainerResult(
                exit_code=0,
                stdout="ok\n",
                stderr="",
                timed_out=False,
                duration_ms=15,
            ),
            # 4) pytest succeeds cleanly using same deps
            RawContainerResult(
                exit_code=0,
                stdout=_pytest_ok_stdout(),
                stderr="",
                timed_out=False,
                duration_ms=25,
            ),
        ],
    )
    # Seed pre-existing incremental files before starting run
    ctx.workspace_manager.create_file(project_id, "existing_helper.py", "def helper():\n    return 1\n")
    ctx.workspace_manager.create_file(project_id, "main.py", "from existing_helper import helper\nprint(helper())\n")
    state["workspace_files"] = {
        meta.path: ctx.workspace_manager.read_file(project_id, meta.path).content
        for meta in ctx.workspace_manager.list_files(project_id)
    }

    try:
        graph = build_agent_graph(ctx)
        final_state = await graph.ainvoke(state)

        assert final_state["final_status"] == RunStatus.COMPLETED.value
        assert final_state["debug_iteration"] == 1
        assert "existing_helper.py" in final_state["workspace_files"]
        assert "requests>=2.31" in final_state["workspace_files"]["requirements.txt"]
        assert len(runner.commands) == 4
    finally:
        await session.close()
