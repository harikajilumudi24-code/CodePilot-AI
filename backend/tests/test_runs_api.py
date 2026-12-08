from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.dependencies import (
    get_llm_client,
    get_sandbox_executor,
    get_workspace_manager,
)
from app.core.config import Settings
from app.db.models.agent_run import RunStatus
from app.db.models.run_task import TaskStatus
from app.db.repositories.agent_run_repository import AgentRunRepository
from app.db.repositories.project_repository import ProjectRepository
from app.db.session import get_db_session
from app.main import create_app
from app.schemas.agent_outputs import (
    DeveloperOutput,
    GeneratedFileSpec,
    PlannedTaskSchema,
    PlannerOutput,
    TesterOutput,
)
from app.services.agent_run_service import AgentRunManager
from app.services.llm.gemini_client import LLMCallResult
from app.services.sandbox_executor import (
    PYTEST_REPORT_MARKER,
    AsyncDockerSubprocessRunner,
    DockerSandboxExecutor,
    RawContainerResult,
    SandboxConfig,
)
from app.services.workspace_manager import WorkspaceManager


class QueueLLMClient:
    def __init__(self, responses: list[Any]) -> None:
        self._responses = list(responses)

    async def generate_structured(
        self,
        *,
        system_instruction: str,
        prompt: str,
        response_schema: type[Any],
        temperature: float | None = None,
    ) -> LLMCallResult[Any]:
        item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return LLMCallResult(
            parsed=item,
            model="gemini-2.5-flash",
            prompt_tokens=80,
            completion_tokens=40,
            total_tokens=120,
        )


class ControllableDockerRunner:
    def __init__(
        self,
        outcomes: list[RawContainerResult],
        *,
        block_event: asyncio.Event | None = None,
        started_event: asyncio.Event | None = None,
    ) -> None:
        self._outcomes = list(outcomes)
        self._block_event = block_event
        self._started_event = started_event
        self.cleaned_up = False

    async def run_container(
        self,
        docker_args: list[str],
        *,
        container_name: str,
        timeout_seconds: int,
        max_output_bytes: int,
    ) -> RawContainerResult:
        if self._started_event is not None:
            self._started_event.set()
        if self._block_event is not None:
            try:
                await self._block_event.wait()
            except asyncio.CancelledError:
                cleanup = asyncio.create_task(self._cleanup())
                while not cleanup.done():
                    try:
                        await asyncio.shield(cleanup)
                    except asyncio.CancelledError:
                        pass
                raise
        return self._outcomes.pop(0)

    async def _cleanup(self) -> None:
        await asyncio.sleep(0.05)
        self.cleaned_up = True


def _pytest_pass_stdout() -> str:
    payload = {
        "exit_code": 0,
        "xml_present": True,
        "suites": [{"tests": 1, "failures": 0, "errors": 0, "skipped": 0}],
        "cases": [
            {"classname": "tests.test_app", "name": "test_ok", "status": "passed", "duration": "0.01", "message": ""}
        ],
    }
    return f"tests/test_app.py::test_ok PASSED\n{PYTEST_REPORT_MARKER}{json.dumps(payload)}"


def _build_test_app(
    db_session_factory: async_sessionmaker[AsyncSession],
    workspace_root: Path,
    *,
    llm_client: Any,
    docker_runner: Any,
    max_debug_iterations: int = 10,
    cancel_wait_seconds: float = 5.0,
):
    settings = Settings(
        DATABASE_URL="sqlite+aiosqlite:///:memory:",
        WORKSPACE_ROOT=str(workspace_root),
        MAX_DEBUG_ITERATIONS=max_debug_iterations,
        AGENT_CANCEL_WAIT_SECONDS=cancel_wait_seconds,
    )
    app = create_app(settings=settings, session_factory=db_session_factory)
    ws_manager = WorkspaceManager.from_settings(settings)
    executor = DockerSandboxExecutor(
        ws_manager,
        SandboxConfig.from_settings(settings),
        runner=docker_runner,
    )

    async def override_db():
        async with db_session_factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[get_workspace_manager] = lambda: ws_manager
    app.dependency_overrides[get_sandbox_executor] = lambda: executor
    app.dependency_overrides[get_llm_client] = lambda: llm_client
    return app


async def _wait_for_terminal_run(
    client: AsyncClient,
    project_id: str,
    run_id: str,
) -> dict[str, Any]:
    for _ in range(100):
        resp = await client.get(f"/api/v1/projects/{project_id}/runs/{run_id}")
        assert resp.status_code == 200
        data = resp.json()
        if data["status"] in {"completed", "completed_with_failures", "failed", "cancelled"}:
            return data
        await asyncio.sleep(0.02)
    raise AssertionError("Timed out waiting for background agent run to settle.")


@pytest.mark.asyncio
async def test_runs_api_full_lifecycle_and_effective_retry_budget(
    db_session_factory: async_sessionmaker[AsyncSession],
    workspace_root: Path,
) -> None:
    llm = QueueLLMClient(
        [
            PlannerOutput(
                summary="Plan",
                entrypoint="main.py",
                tasks=[PlannedTaskSchema(sequence_order=1, title="Task 1", description="Code", target_files=["main.py"])],
            ),
            DeveloperOutput(
                summary="Dev",
                entrypoint="main.py",
                files=[GeneratedFileSpec(path="main.py", content="print('hello')\n")],
            ),
            TesterOutput(
                test_strategy="Test",
                test_files=[GeneratedFileSpec(path="tests/test_app.py", content="def test_ok():\n    assert True\n")],
            ),
        ]
    )
    runner = ControllableDockerRunner(
        [
            RawContainerResult(exit_code=0, stdout="hello\n", stderr="", timed_out=False, duration_ms=12),
            RawContainerResult(exit_code=0, stdout=_pytest_pass_stdout(), stderr="", timed_out=False, duration_ms=18),
        ]
    )
    app = _build_test_app(
        db_session_factory,
        workspace_root,
        llm_client=llm,
        docker_runner=runner,
        max_debug_iterations=10,
    )

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            proj = await client.post("/api/v1/projects", json={"name": "Agent Project"})
            assert proj.status_code == 201
            project_id = proj.json()["id"]

            # Effective retry budget clamps MAX_DEBUG_ITERATIONS=10 to HARD_MAX_DEBUG_ITERATIONS=3
            create_run = await client.post(
                f"/api/v1/projects/{project_id}/runs",
                json={"prompt": "Build a hello script"},
            )
            assert create_run.status_code == 202
            run_data = create_run.json()
            assert run_data["max_debug_iterations"] == 3
            run_id = run_data["id"]

            detail = await _wait_for_terminal_run(client, project_id, run_id)
            assert detail["status"] == "completed"
            assert detail["completed_at"] is not None
            assert len(detail["tasks"]) == 1
            assert detail["tasks"][0]["status"] == "completed"
            assert len(detail["files"]) == 2
            assert len(detail["execution_logs"]) == 2
            assert len(detail["test_results"]) == 1

            listed = await client.get(f"/api/v1/projects/{project_id}/runs")
            assert listed.status_code == 200
            assert listed.json()["total"] == 1

            assert (await client.get(f"/api/v1/projects/{project_id}/runs/{run_id}/tasks")).status_code == 200
            assert (await client.get(f"/api/v1/projects/{project_id}/runs/{run_id}/files")).status_code == 200
            assert (await client.get(f"/api/v1/projects/{project_id}/runs/{run_id}/tests")).status_code == 200

            # Terminal run cannot be cancelled -> 409
            cancel_done = await client.post(f"/api/v1/projects/{project_id}/runs/{run_id}/cancel")
            assert cancel_done.status_code == 409
    finally:
        await app.state.run_manager.shutdown(grace_seconds=2.0)


@pytest.mark.asyncio
async def test_concurrent_run_conflict_and_cancellation_cleanup(
    db_session_factory: async_sessionmaker[AsyncSession],
    workspace_root: Path,
) -> None:
    started_event = asyncio.Event()
    block_event = asyncio.Event()
    llm = QueueLLMClient(
        [
            PlannerOutput(
                summary="Plan",
                entrypoint="main.py",
                tasks=[PlannedTaskSchema(sequence_order=1, title="T1", description="D1", target_files=["main.py"])],
            ),
            DeveloperOutput(
                summary="Dev",
                entrypoint="main.py",
                files=[GeneratedFileSpec(path="main.py", content="import time; time.sleep(10)\n")],
            ),
        ]
    )
    runner = ControllableDockerRunner(
        [],
        block_event=block_event,
        started_event=started_event,
    )
    app = _build_test_app(
        db_session_factory,
        workspace_root,
        llm_client=llm,
        docker_runner=runner,
        cancel_wait_seconds=5.0,
    )

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            proj = await client.post("/api/v1/projects", json={"name": "Cancel Demo"})
            project_id = proj.json()["id"]

            r1 = await client.post(
                f"/api/v1/projects/{project_id}/runs",
                json={"prompt": "Run long task"},
            )
            assert r1.status_code == 202
            run_id = r1.json()["id"]

            await asyncio.wait_for(started_event.wait(), timeout=3.0)

            # Concurrent run on same project -> 409 Conflict
            r2 = await client.post(
                f"/api/v1/projects/{project_id}/runs",
                json={"prompt": "Conflicting run"},
            )
            assert r2.status_code == 409

            # Cancel waits for container cleanup and DB persistence -> 200 OK
            cancel_resp = await client.post(f"/api/v1/projects/{project_id}/runs/{run_id}/cancel")
            assert cancel_resp.status_code == 200
            cancel_data = cancel_resp.json()
            assert cancel_data["cancellation_completed"] is True
            assert cancel_data["status"] == "cancelled"
            assert cancel_data["completed_at"] is not None
            assert runner.cleaned_up is True

            # Verify no RunTask remains in_progress
            tasks_resp = await client.get(f"/api/v1/projects/{project_id}/runs/{run_id}/tasks")
            assert all(t["status"] != "in_progress" for t in tasks_resp.json())
    finally:
        await app.state.run_manager.shutdown(grace_seconds=2.0)


@pytest.mark.asyncio
async def test_cancel_timeout_does_not_falsely_report_cancelled(
    db_session_factory: async_sessionmaker[AsyncSession],
    workspace_root: Path,
) -> None:
    started_event = asyncio.Event()
    block_event = asyncio.Event()

    class SlowCleanupRunner(ControllableDockerRunner):
        async def _cleanup(self) -> None:
            await asyncio.sleep(0.45)
            self.cleaned_up = True

    llm = QueueLLMClient(
        [
            PlannerOutput(
                summary="Plan",
                entrypoint="main.py",
                tasks=[PlannedTaskSchema(sequence_order=1, title="T1", description="D1", target_files=["main.py"])],
            ),
            DeveloperOutput(
                summary="Dev",
                entrypoint="main.py",
                files=[GeneratedFileSpec(path="main.py", content="print(1)\n")],
            ),
        ]
    )
    runner = SlowCleanupRunner([], block_event=block_event, started_event=started_event)
    app = _build_test_app(
        db_session_factory,
        workspace_root,
        llm_client=llm,
        docker_runner=runner,
        cancel_wait_seconds=0.1,
    )

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            proj = await client.post("/api/v1/projects", json={"name": "Slow Cancel"})
            project_id = proj.json()["id"]

            r1 = await client.post(
                f"/api/v1/projects/{project_id}/runs",
                json={"prompt": "Slow cleanup"},
            )
            run_id = r1.json()["id"]
            await asyncio.wait_for(started_event.wait(), timeout=3.0)

            cancel_resp = await client.post(f"/api/v1/projects/{project_id}/runs/{run_id}/cancel")
            assert cancel_resp.status_code == 202
            data = cancel_resp.json()
            assert data["cancellation_completed"] is False
            assert data["status"] != "cancelled"

            settled = await _wait_for_terminal_run(client, project_id, run_id)
            assert settled["status"] == "cancelled"
            assert runner.cleaned_up is True
    finally:
        await app.state.run_manager.shutdown(grace_seconds=2.0)


@pytest.mark.asyncio
async def test_startup_reconciliation_and_orphaned_db_cancel(
    db_session_factory: async_sessionmaker[AsyncSession],
    workspace_root: Path,
) -> None:
    # Seed an orphaned active run directly in DB (no in-memory task)
    async with db_session_factory() as session:
        proj = await ProjectRepository(session).create(
            name="Orphan Demo",
            description=None,
            runtime="python-3.11",
        )
        repo = AgentRunRepository(session)
        orphan = await repo.create_run(
            project_id=proj.id,
            prompt="Interrupted run",
            max_debug_iterations=3,
        )
        await repo.create_tasks(orphan.id, [(1, "T", "D", ["main.py"])])
        await repo.update_tasks_status(
            orphan.id,
            from_statuses=[TaskStatus.PENDING],
            to_status=TaskStatus.IN_PROGRESS,
        )
        project_id = proj.id
        orphan_id = orphan.id

    # Case 1: Cancelling an orphaned DB-active run with no in-memory task reconciles cleanly
    app = _build_test_app(
        db_session_factory,
        workspace_root,
        llm_client=QueueLLMClient([]),
        docker_runner=ControllableDockerRunner([]),
    )
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            cancel_resp = await client.post(
                f"/api/v1/projects/{project_id}/runs/{orphan_id}/cancel"
            )
            assert cancel_resp.status_code == 200
            assert cancel_resp.json()["status"] == "cancelled"
            assert cancel_resp.json()["cancellation_completed"] is True
    finally:
        await app.state.run_manager.shutdown(grace_seconds=2.0)

    # Case 2: Startup reconcile_interrupted_runs marks leftover active runs as failed
    async with db_session_factory() as session:
        repo = AgentRunRepository(session)
        leftover = await repo.create_run(
            project_id=project_id,
            prompt="Crash leftover",
            max_debug_iterations=3,
        )
        leftover_id = leftover.id

    manager = AgentRunManager(
        session_factory=db_session_factory,
        settings=Settings(DATABASE_URL="sqlite+aiosqlite:///:memory:", WORKSPACE_ROOT=str(workspace_root)),
    )
    reconciled_count = await manager.reconcile_interrupted_runs()
    assert reconciled_count == 1

    async with db_session_factory() as session:
        updated = await AgentRunRepository(session).get_by_run_id(leftover_id)
        assert updated is not None
        assert updated.status == RunStatus.FAILED
        assert updated.completed_at is not None


@pytest.mark.asyncio
async def test_unexpected_llm_failure_marks_run_failed_not_stuck_running(
    db_session_factory: async_sessionmaker[AsyncSession],
    workspace_root: Path,
) -> None:
    app = _build_test_app(
        db_session_factory,
        workspace_root,
        llm_client=QueueLLMClient([RuntimeError("Simulated Gemini outage")]),
        docker_runner=ControllableDockerRunner([]),
    )
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            proj = await client.post("/api/v1/projects", json={"name": "Fail Demo"})
            project_id = proj.json()["id"]

            r = await client.post(
                f"/api/v1/projects/{project_id}/runs",
                json={"prompt": "Trigger failure"},
            )
            assert r.status_code == 202
            run_id = r.json()["id"]

            settled = await _wait_for_terminal_run(client, project_id, run_id)
            assert settled["status"] == "failed"
            assert "Simulated Gemini outage" in (settled["error_summary"] or "")
            assert settled["completed_at"] is not None
    finally:
        await app.state.run_manager.shutdown(grace_seconds=2.0)


@pytest.mark.asyncio
async def test_subprocess_runner_retained_cleanup_on_cancellation(tmp_path: Path) -> None:
    import sys

    runner = AsyncDockerSubprocessRunner(docker_bin="echo")
    cleaned = {"called": False}

    async def fake_force_remove(container_name: str) -> None:
        await asyncio.sleep(0.05)
        cleaned["called"] = True

    runner._force_remove_container = fake_force_remove  # type: ignore[method-assign]

    task = asyncio.create_task(
        runner.run_container(
            [sys.executable, "-c", "import time; time.sleep(10)"],
            container_name="cancel-test-container",
            timeout_seconds=10,
            max_output_bytes=1024,
        )
    )
    await asyncio.sleep(0.1)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert cleaned["called"] is True
