from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agents.graph import build_agent_graph
from app.agents.nodes import AgentRuntimeContext, infer_execution_config_from_workspace
from app.agents.state import (
    HARD_MAX_DEBUG_ITERATIONS,
    AgentWorkflowState,
    create_initial_token_usage,
)
from app.core.config import Settings
from app.db.models.agent_run import AgentRun, RunStatus
from app.db.models.project_file import ProjectFile
from app.db.models.run_task import RunTask, TaskStatus
from app.db.models.test_result import TestResult
from app.db.repositories.agent_run_repository import (
    TERMINAL_RUN_STATUSES,
    AgentRunRepository,
)
from app.db.repositories.project_file_repository import ProjectFileRepository
from app.db.repositories.test_result_repository import TestResultRepository
from app.schemas.agent_run import AgentRunCreateRequest
from app.services.execution_service import ExecutionService
from app.services.llm.gemini_client import StructuredLLMClient
from app.services.project_service import ProjectService
from app.services.sandbox_executor import DockerSandboxExecutor
from app.services.web_server_manager import WebServerManager
from app.services.workspace_manager import WorkspaceManager


class AgentRunNotFoundError(Exception):
    """Raised when a requested AgentRun does not exist for a project."""

    def __init__(self, project_id: str, run_id: str) -> None:
        self.project_id = project_id
        self.run_id = run_id
        super().__init__(f"Agent run '{run_id}' not found for project '{project_id}'.")


class ActiveRunConflictError(Exception):
    """Raised when starting a run for a project that already has an active run."""

    def __init__(self, project_id: str) -> None:
        self.project_id = project_id
        super().__init__(
            f"Project '{project_id}' already has an active agent run. "
            "Wait for it to finish or cancel it before starting another run."
        )


class RunAlreadyTerminalError(Exception):
    """Raised when attempting to cancel a run that is already in a terminal state."""

    def __init__(self, run_id: str, status: RunStatus) -> None:
        self.run_id = run_id
        self.status = status
        super().__init__(f"Agent run '{run_id}' is already in terminal state '{status.value}'.")


def compute_effective_max_debug_iterations(
    requested: int | None,
    settings: Settings,
) -> int:
    """Compute effective debug retry budget once, strictly bounded by HARD_MAX_DEBUG_ITERATIONS=3."""
    configured = max(1, settings.max_debug_iterations)
    target = configured if requested is None else max(1, requested)
    return max(1, min(target, configured, HARD_MAX_DEBUG_ITERATIONS))


class AgentRunManager:
    """Coordinates background LangGraph runs for a single Uvicorn worker process.

    Concurrency note: Phase 3 supports a single Uvicorn worker (`--workers 1`).
    Per-project `asyncio.Lock` and in-memory task tracking enforce single-active-run
    isolation within one worker process and do not coordinate across multiple workers.
    """

    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        settings: Settings,
        web_server_manager: WebServerManager | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._settings = settings
        self._web_server_manager = web_server_manager or WebServerManager()
        self._project_locks: dict[str, asyncio.Lock] = {}
        self._active_tasks: dict[str, asyncio.Task[None]] = {}
        self._active_project_runs: dict[str, str] = {}

    def get_project_lock(self, project_id: str) -> asyncio.Lock:
        lock = self._project_locks.get(project_id)
        if lock is None:
            lock = asyncio.Lock()
            self._project_locks[project_id] = lock
        return lock

    def get_active_task(self, run_id: str) -> asyncio.Task[None] | None:
        return self._active_tasks.get(run_id)

    async def reconcile_interrupted_runs(self) -> int:
        """Mark leftover active runs from a previous crash/restart as failed on startup."""
        async with self._session_factory() as session:
            repo = AgentRunRepository(session)
            return await repo.reconcile_interrupted_runs()

    async def start_run(
        self,
        *,
        request_session: AsyncSession,
        project_id: str,
        prompt: str,
        max_debug_iterations: int | None,
        llm_client_factory: Callable[[], StructuredLLMClient],
        workspace_manager_factory: Callable[[], WorkspaceManager],
        sandbox_executor_factory: Callable[[WorkspaceManager], DockerSandboxExecutor],
    ) -> AgentRun:
        project_service = ProjectService(request_session)
        project = await project_service.get_project(project_id)

        effective_max = compute_effective_max_debug_iterations(
            max_debug_iterations,
            self._settings,
        )

        lock = self.get_project_lock(project.id)
        async with lock:
            if project.id in self._active_project_runs:
                raise ActiveRunConflictError(project.id)

            repo = AgentRunRepository(request_session)
            if await repo.has_active_run(project.id):
                raise ActiveRunConflictError(project.id)

            run = await repo.create_run(
                project_id=project.id,
                prompt=prompt,
                max_debug_iterations=effective_max,
            )

            self._active_project_runs[project.id] = run.id
            task = asyncio.create_task(
                self._execute_run_lifecycle(
                    run_id=run.id,
                    project_id=project.id,
                    runtime=project.runtime,
                    user_prompt=run.prompt,
                    project_description=project.description,
                    effective_max_debug_iterations=effective_max,
                    llm_client_factory=llm_client_factory,
                    workspace_manager_factory=workspace_manager_factory,
                    sandbox_executor_factory=sandbox_executor_factory,
                ),
                name=f"agent-run-{run.id}",
            )
            self._active_tasks[run.id] = task
            return run

    async def _finalize_aborted_run(
        self,
        *,
        run_id: str,
        status: RunStatus,
        current_stage: str,
        error_summary: str,
    ) -> None:
        async def _persist() -> None:
            async with self._session_factory() as cleanup_session:
                repo = AgentRunRepository(cleanup_session)
                existing = await repo.get_by_run_id(run_id)
                if existing is not None and existing.status in TERMINAL_RUN_STATUSES:
                    return
                await repo.finalize_terminal_run(
                    run_id,
                    status=status,
                    current_stage=current_stage,
                    error_summary=error_summary,
                    task_final_status=TaskStatus.FAILED,
                )

        persist_task = asyncio.create_task(_persist())
        while not persist_task.done():
            try:
                await asyncio.shield(persist_task)
            except asyncio.CancelledError:
                pass
        await persist_task

    async def _execute_run_lifecycle(
        self,
        *,
        run_id: str,
        project_id: str,
        runtime: str,
        user_prompt: str,
        project_description: str | None,
        effective_max_debug_iterations: int,
        llm_client_factory: Callable[[], StructuredLLMClient],
        workspace_manager_factory: Callable[[], WorkspaceManager],
        sandbox_executor_factory: Callable[[WorkspaceManager], DockerSandboxExecutor],
    ) -> None:
        try:
            async with self._session_factory() as run_session:
                workspace_manager = workspace_manager_factory()
                sandbox_executor = sandbox_executor_factory(workspace_manager)
                execution_service = ExecutionService(
                    run_session,
                    workspace_manager=workspace_manager,
                    sandbox_executor=sandbox_executor,
                    web_server_manager=self._web_server_manager,
                )
                llm_client = llm_client_factory()
                run_repo = AgentRunRepository(run_session)
                file_repo = ProjectFileRepository(run_session)
                test_repo = TestResultRepository(run_session)

                initial_files: dict[str, str] = {}
                for meta in workspace_manager.list_files(project_id):
                    try:
                        initial_files[meta.path] = workspace_manager.read_file(
                            project_id, meta.path
                        ).content
                    except Exception:
                        # Skip unreadable/non-UTF-8 files from LLM prompt context
                        pass

                prior_runs, _ = await run_repo.list_by_project(project_id, limit=10)
                persisted_plan_exec: dict[str, Any] | None = None
                for prev in prior_runs:
                    if prev.id == run_id or not isinstance(prev.plan_json, dict):
                        continue
                    prev_exec = prev.plan_json.get("execution")
                    if isinstance(prev_exec, dict) and prev_exec.get("entrypoint"):
                        persisted_plan_exec = prev_exec
                        break
                    prev_entry = prev.plan_json.get("entrypoint")
                    if isinstance(prev_entry, str) and prev_entry.strip():
                        persisted_plan_exec = {
                            "entrypoint": prev_entry.strip(),
                            "runtime": runtime,
                            "args": [],
                            "mode": "script",
                        }
                        break

                initial_exec_cfg = infer_execution_config_from_workspace(
                    workspace_files=initial_files,
                    runtime=runtime,
                    persisted_execution_config=persisted_plan_exec,
                )

                ctx = AgentRuntimeContext(
                    session=run_session,
                    session_factory=self._session_factory,
                    llm_client=llm_client,
                    workspace_manager=workspace_manager,
                    execution_service=execution_service,
                    run_repo=run_repo,
                    file_repo=file_repo,
                    test_repo=test_repo,
                )
                graph = build_agent_graph(ctx)
                initial_state: AgentWorkflowState = {
                    "run_id": run_id,
                    "project_id": project_id,
                    "runtime": runtime,
                    "user_prompt": user_prompt,
                    "project_description": project_description,
                    "entrypoint": initial_exec_cfg["entrypoint"],
                    "execution_config": initial_exec_cfg,
                    "plan": None,
                    "tasks": [],
                    "workspace_files": initial_files,
                    "tests_generated": False,
                    "failure_source": None,
                    "latest_app_execution": None,
                    "latest_test_execution": None,
                    "test_summary": None,
                    "debug_iteration": 0,
                    "max_debug_iterations": effective_max_debug_iterations,
                    "current_stage": "queued",
                    "final_status": "",
                    "error_summary": None,
                    "token_usage": create_initial_token_usage(),
                }
                try:
                    await graph.ainvoke(initial_state)
                except asyncio.CancelledError:
                    try:
                        await run_session.rollback()
                    except Exception:
                        pass
                    await self._finalize_aborted_run(
                        run_id=run_id,
                        status=RunStatus.CANCELLED,
                        current_stage="cancelled",
                        error_summary="Run cancelled by user.",
                    )
                    raise
                except Exception as exc:
                    try:
                        await run_session.rollback()
                    except Exception:
                        pass
                    await self._finalize_aborted_run(
                        run_id=run_id,
                        status=RunStatus.FAILED,
                        current_stage="failed",
                        error_summary=str(exc)[:2000] or type(exc).__name__,
                    )
        finally:
            self._active_tasks.pop(run_id, None)
            if self._active_project_runs.get(project_id) == run_id:
                self._active_project_runs.pop(project_id, None)

    async def cancel_run(
        self,
        *,
        request_session: AsyncSession,
        project_id: str,
        run_id: str,
        wait_seconds: float | None = None,
    ) -> tuple[AgentRun, bool]:
        """Cancel an active run and return (latest_db_run, cancellation_completed)."""
        project_service = ProjectService(request_session)
        await project_service.get_project(project_id)

        repo = AgentRunRepository(request_session)
        run = await repo.get_by_id(project_id, run_id)
        if run is None:
            raise AgentRunNotFoundError(project_id, run_id)
        if run.status in TERMINAL_RUN_STATUSES:
            raise RunAlreadyTerminalError(run.id, run.status)

        task = self._active_tasks.get(run_id)
        if task is None:
            lock = self.get_project_lock(project_id)
            async with lock:
                task = self._active_tasks.get(run_id)
                if task is None:
                    # DB says active but no in-memory task exists: reconcile safely under lock.
                    async with self._session_factory() as fresh_session:
                        fresh_repo = AgentRunRepository(fresh_session)
                        current = await fresh_repo.get_by_id(project_id, run_id)
                        if current is None:
                            raise AgentRunNotFoundError(project_id, run_id)
                        if current.status in TERMINAL_RUN_STATUSES:
                            raise RunAlreadyTerminalError(current.id, current.status)
                        await fresh_repo.finalize_terminal_run(
                            run_id,
                            status=RunStatus.CANCELLED,
                            current_stage="cancelled",
                            error_summary="Run cancelled (no active worker task found).",
                            task_final_status=TaskStatus.FAILED,
                        )
                        if self._active_project_runs.get(project_id) == run_id:
                            self._active_project_runs.pop(project_id, None)
                        updated = await fresh_repo.get_by_id(project_id, run_id)
                        assert updated is not None
                        return updated, True

        task.cancel()
        timeout = (
            self._settings.agent_cancel_wait_seconds
            if wait_seconds is None
            else wait_seconds
        )
        settled = False
        try:
            await asyncio.wait_for(asyncio.shield(task), timeout=timeout)
            settled = True
        except (asyncio.TimeoutError, asyncio.CancelledError):
            settled = task.done()
        except Exception:
            settled = task.done()

        async with self._session_factory() as check_session:
            check_repo = AgentRunRepository(check_session)
            latest = await check_repo.get_by_id(project_id, run_id)
            assert latest is not None
            completed = settled and latest.status == RunStatus.CANCELLED
            return latest, completed

    async def shutdown(self, grace_seconds: float | None = None) -> None:
        """Cancel all active background runs and await cleanup before DB engine disposal."""
        tasks = list(self._active_tasks.values())
        if not tasks:
            return
        for task in tasks:
            task.cancel()
        timeout = (
            self._settings.agent_shutdown_grace_seconds
            if grace_seconds is None
            else grace_seconds
        )
        try:
            await asyncio.wait_for(
                asyncio.gather(*tasks, return_exceptions=True),
                timeout=timeout,
            )
        except asyncio.TimeoutError:
            pass


class AgentRunService:
    """Application service for starting, inspecting, and cancelling agent runs."""

    def __init__(
        self,
        session: AsyncSession,
        *,
        run_manager: AgentRunManager,
        llm_client_factory: Callable[[], StructuredLLMClient],
        workspace_manager_factory: Callable[[], WorkspaceManager],
        sandbox_executor_factory: Callable[[WorkspaceManager], DockerSandboxExecutor],
    ) -> None:
        self._session = session
        self._project_service = ProjectService(session)
        self._run_repo = AgentRunRepository(session)
        self._file_repo = ProjectFileRepository(session)
        self._test_repo = TestResultRepository(session)
        self._run_manager = run_manager
        self._llm_client_factory = llm_client_factory
        self._workspace_manager_factory = workspace_manager_factory
        self._sandbox_executor_factory = sandbox_executor_factory

    async def create_and_start_run(
        self,
        project_id: str,
        payload: AgentRunCreateRequest,
    ) -> AgentRun:
        return await self._run_manager.start_run(
            request_session=self._session,
            project_id=project_id,
            prompt=payload.prompt,
            max_debug_iterations=payload.max_debug_iterations,
            llm_client_factory=self._llm_client_factory,
            workspace_manager_factory=self._workspace_manager_factory,
            sandbox_executor_factory=self._sandbox_executor_factory,
        )

    async def list_runs(
        self,
        project_id: str,
        *,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[AgentRun], int]:
        await self._project_service.get_project(project_id)
        return await self._run_repo.list_by_project(project_id, limit=limit, offset=offset)

    async def get_run_detail(self, project_id: str, run_id: str) -> AgentRun:
        await self._project_service.get_project(project_id)
        run = await self._run_repo.get_detail_by_id(project_id, run_id)
        if run is None:
            raise AgentRunNotFoundError(project_id, run_id)
        return run

    async def list_run_tasks(self, project_id: str, run_id: str) -> list[RunTask]:
        await self._project_service.get_project(project_id)
        run = await self._run_repo.get_by_id(project_id, run_id)
        if run is None:
            raise AgentRunNotFoundError(project_id, run_id)
        return await self._run_repo.list_tasks(run_id)

    async def list_run_files(self, project_id: str, run_id: str) -> list[ProjectFile]:
        await self._project_service.get_project(project_id)
        run = await self._run_repo.get_by_id(project_id, run_id)
        if run is None:
            raise AgentRunNotFoundError(project_id, run_id)
        return await self._file_repo.list_by_run(run_id)

    async def list_run_tests(self, project_id: str, run_id: str) -> list[TestResult]:
        await self._project_service.get_project(project_id)
        run = await self._run_repo.get_by_id(project_id, run_id)
        if run is None:
            raise AgentRunNotFoundError(project_id, run_id)
        return await self._test_repo.list_by_run(run_id)

    async def cancel_run(self, project_id: str, run_id: str) -> tuple[AgentRun, bool]:
        return await self._run_manager.cancel_run(
            request_session=self._session,
            project_id=project_id,
            run_id=run_id,
        )
