from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agents.graph import build_agent_graph
from app.agents.nodes import AgentRuntimeContext
from app.agents.state import AgentWorkflowState, create_initial_token_usage
from app.api.dependencies import (
    get_llm_client,
    get_sandbox_executor,
    get_web_server_manager,
    get_workspace_manager,
)
from app.core.config import Settings
from app.db.models.agent_run import RunStatus
from app.db.models.project_file import FileCreator
from app.db.repositories.agent_run_repository import AgentRunRepository
from app.db.repositories.project_file_repository import ProjectFileRepository
from app.db.repositories.project_repository import ProjectRepository
from app.db.repositories.test_result_repository import TestResultRepository
from app.db.session import get_db_session
from app.main import create_app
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
    ContainerInspectState,
    ContainerLogsResult,
    DockerSandboxExecutor,
    RawContainerResult,
    SandboxConfig,
)
from app.services.web_server_manager import WebServerManager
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
        assert isinstance(item, response_schema)
        return LLMCallResult(
            parsed=item,
            model="gemini-2.5-flash",
            prompt_tokens=40,
            completion_tokens=20,
            total_tokens=60,
        )


class HybridRunner:
    """Fake runner supporting both ephemeral CLI/pytest and detached web containers."""

    def __init__(self, ephemeral_outcomes: list[RawContainerResult]) -> None:
        self._ephemeral_outcomes = list(ephemeral_outcomes)
        self.ephemeral_commands: list[list[str]] = []
        self.web_commands: list[list[str]] = []
        self._next_port = 56100
        self._containers: dict[str, int] = {}

    async def run_container(
        self,
        docker_args: list[str],
        *,
        container_name: str,
        timeout_seconds: int,
        max_output_bytes: int,
        stdin_data: str | None = None,
    ) -> RawContainerResult:
        self.ephemeral_commands.append(docker_args)
        return self._ephemeral_outcomes.pop(0)

    async def start_detached_container(
        self,
        docker_args: list[str],
        *,
        container_name: str,
    ) -> str:
        self.web_commands.append(docker_args)
        port = self._next_port
        self._next_port += 1
        self._containers[container_name] = port
        return f"cid-{container_name}"

    async def get_published_port(
        self, container_name: str, container_port: int
    ) -> int | None:
        return self._containers.get(container_name)

    async def inspect_container(self, container_name: str) -> ContainerInspectState:
        running = container_name in self._containers
        return ContainerInspectState(
            exists=running,
            running=running,
            exit_code=None if running else 0,
        )

    async def get_container_logs(
        self, container_name: str, *, max_output_bytes: int
    ) -> ContainerLogsResult:
        return ContainerLogsResult(
            stdout="",
            stderr="* Running on http://0.0.0.0:5000\n",
        )

    async def stop_and_remove_container(
        self, container_name: str, *, grace_seconds: int = 3
    ) -> None:
        self._containers.pop(container_name, None)


def _pytest_ok_stdout() -> str:
    payload = {
        "exit_code": 0,
        "xml_present": True,
        "suites": [{"tests": 9, "failures": 0, "errors": 0, "skipped": 0}],
        "cases": [
            {
                "classname": "tests.test_app",
                "name": "test_dashboard",
                "status": "passed",
                "duration": "0.01",
                "message": "",
            }
        ],
    }
    return f"tests/test_app.py::test_dashboard PASSED\n{PYTEST_REPORT_MARKER}{json.dumps(payload)}"


def _pytest_fail_stdout() -> str:
    payload = {
        "exit_code": 1,
        "xml_present": True,
        "suites": [{"tests": 1, "failures": 1, "errors": 0, "skipped": 0}],
        "cases": [
            {
                "classname": "tests.test_app",
                "name": "test_attendance",
                "status": "failed",
                "duration": "0.01",
                "message": "AssertionError",
            }
        ],
    }
    return f"tests/test_app.py::test_attendance FAILED\n{PYTEST_REPORT_MARKER}{json.dumps(payload)}"


async def _wait_terminal(client: AsyncClient, project_id: str, run_id: str) -> dict[str, Any]:
    for _ in range(80):
        resp = await client.get(f"/api/v1/projects/{project_id}/runs/{run_id}")
        assert resp.status_code == 200
        data = resp.json()
        if data["status"] in {"completed", "completed_with_failures", "failed", "cancelled"}:
            return data
        await asyncio.sleep(0.05)
    raise AssertionError("Timed out waiting for agent run to reach terminal status")


@pytest.mark.asyncio
async def test_incremental_flask_run_preserves_app_py_through_debug_recovery_and_no_main_py(
    db_session_factory: async_sessionmaker[AsyncSession],
    workspace_root: Path,
) -> None:
    """Reproduces the Attendance incremental failure and verifies full recovery with app.py."""
    runner = HybridRunner(
        ephemeral_outcomes=[
            # Initial pytest fails
            RawContainerResult(
                exit_code=1, stdout=_pytest_fail_stdout(), stderr="", timed_out=False, duration_ms=15
            ),
            # Debugger iteration 1 pytest passes
            RawContainerResult(
                exit_code=0, stdout=_pytest_ok_stdout(), stderr="", timed_out=False, duration_ms=20
            ),
        ]
    )

    async def always_ready(host: str, port: int, timeout: float) -> bool:
        return True

    web_manager = WebServerManager(readiness_probe=always_ready)
    settings = Settings(
        DATABASE_URL="sqlite+aiosqlite:///:memory:",
        WORKSPACE_ROOT=str(workspace_root),
    )
    app = create_app(
        settings=settings,
        session_factory=db_session_factory,
        web_server_manager=web_manager,
    )
    ws_manager = WorkspaceManager.from_settings(settings)
    executor = DockerSandboxExecutor(
        ws_manager,
        SandboxConfig(web_readiness_poll_interval_seconds=0.02),
        runner=runner,
    )

    # Planner/Developer/Debugger omit or default entrypoint to 'main.py',
    # simulating LLM defaulting during an incremental Attendance update on an existing app.py project.
    llm = QueueLLMClient(
        [
            PlannerOutput(
                summary="Add Attendance Management",
                entrypoint="main.py",
                execution=ExecutionConfigSchema(
                    entrypoint="main.py", runtime="python-3.11", args=[], mode="web"
                ),
                tasks=[
                    PlannedTaskSchema(
                        sequence_order=1,
                        title="Add attendance routes",
                        description="Extend app.py",
                        target_files=["app.py"],
                    )
                ],
            ),
            DeveloperOutput(
                summary="Updated app.py with attendance routes",
                entrypoint=None,
                execution=None,
                files=[
                    GeneratedFileSpec(
                        path="app.py",
                        content=(
                            "from flask import Flask\napp = Flask(__name__)\n"
                            "@app.route('/')\ndef home():\n    return 'attendance v1'\n"
                            "if __name__ == '__main__':\n    app.run(host='0.0.0.0', port=5000)\n"
                        ),
                    )
                ],
            ),
            TesterOutput(
                test_strategy="Test attendance",
                test_files=[
                    GeneratedFileSpec(
                        path="tests/test_app.py",
                        content="def test_dashboard():\n    assert True\n",
                    )
                ],
            ),
            # Debugger omits entrypoint and passes default ExecutionConfigSchema(mode="web")
            DebuggerOutput(
                diagnosis="Fixed attendance query bug",
                root_cause="Off-by-one",
                entrypoint=None,
                execution=ExecutionConfigSchema(mode="web"),
                files=[
                    GeneratedFileSpec(
                        path="app.py",
                        content=(
                            "from flask import Flask\napp = Flask(__name__)\n"
                            "@app.route('/')\ndef home():\n    return 'attendance v2'\n"
                            "if __name__ == '__main__':\n    app.run(host='0.0.0.0', port=5000)\n"
                        ),
                    )
                ],
            ),
        ]
    )

    async def override_db():
        async with db_session_factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[get_workspace_manager] = lambda: ws_manager
    app.dependency_overrides[get_sandbox_executor] = lambda: executor
    app.dependency_overrides[get_llm_client] = lambda: llm
    app.dependency_overrides[get_web_server_manager] = lambda: web_manager

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            proj_resp = await client.post("/api/v1/projects", json={"name": "Student Mgmt"})
            assert proj_resp.status_code == 201
            project_id = proj_resp.json()["id"]

            # Seed existing Student Management System files (app.py, NO main.py)
            await client.post(
                f"/api/v1/projects/{project_id}/files",
                json={
                    "path": "app.py",
                    "content": "from flask import Flask\napp = Flask(__name__)\napp.run()\n",
                },
            )

            # Seed a prior completed run whose persisted plan_json used app.py + web mode
            async with db_session_factory() as s:
                repo = AgentRunRepository(s)
                prior = await repo.create_run(
                    project_id=project_id, prompt="Initial build", max_debug_iterations=3
                )
                await repo.update_run(
                    prior.id,
                    plan_json={
                        "entrypoint": "app.py",
                        "execution": {
                            "entrypoint": "app.py",
                            "runtime": "python-3.11",
                            "args": [],
                            "mode": "web",
                        },
                    },
                )
                await repo.finalize_terminal_run(
                    prior.id,
                    status=RunStatus.COMPLETED,
                    current_stage="completed",
                )

            run_resp = await client.post(
                f"/api/v1/projects/{project_id}/runs",
                json={"prompt": "Add Attendance Management"},
            )
            assert run_resp.status_code == 202
            run_id = run_resp.json()["id"]

            detail = await _wait_terminal(client, project_id, run_id)
            assert detail["status"] == "completed"
            assert detail["current_stage"] == "completed"
            assert detail["error_summary"] is None
            assert detail["debug_iterations"] == 1
            assert detail["plan_json"]["entrypoint"] == "app.py"
            assert detail["plan_json"]["execution"]["entrypoint"] == "app.py"
            assert detail["plan_json"]["execution"]["mode"] == "web"

            # Verify execution logs: 2 web app runs (iter 0 & iter 1) + 2 pytest runs (iter 0 & iter 1)
            # No redundant final execution and NEVER main.py!
            app_logs = [l for l in detail["execution_logs"] if l["execution_type"] == "app_run"]
            pytest_logs = [l for l in detail["execution_logs"] if l["execution_type"] == "pytest"]
            assert len(app_logs) == 2
            assert len(pytest_logs) == 2
            assert all("app.py" in l["command"] for l in app_logs)
            assert all("main.py" not in l["command"] for l in detail["execution_logs"])
            assert len(runner.web_commands) == 2
            assert len(runner.ephemeral_commands) == 2
            latest_tr = sorted(detail["test_results"], key=lambda r: r["created_at"])[-1]
            assert latest_tr["passed_tests"] == 1
            assert latest_tr["failed_tests"] == 0
    finally:
        await app.state.run_manager.shutdown(grace_seconds=2.0)
        await web_manager.shutdown()


@pytest.mark.asyncio
@pytest.mark.parametrize("entrypoint_name", ["app.py", "main.py", "server.py"])
async def test_workflow_supports_different_valid_entrypoints(
    db_session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
    entrypoint_name: str,
) -> None:
    ws_manager = WorkspaceManager(tmp_path / "workspaces")
    runner = HybridRunner(
        ephemeral_outcomes=[
            RawContainerResult(exit_code=0, stdout="ok\n", stderr="", timed_out=False, duration_ms=10),
            RawContainerResult(exit_code=0, stdout=_pytest_ok_stdout(), stderr="", timed_out=False, duration_ms=15),
        ]
    )
    executor = DockerSandboxExecutor(ws_manager, SandboxConfig(), runner=runner)

    async with db_session_factory() as session:
        proj = await ProjectRepository(session).create(
            name=f"Project {entrypoint_name}",
            description="Test",
            runtime="python-3.11",
        )
        run_repo = AgentRunRepository(session)
        run = await run_repo.create_run(
            project_id=proj.id, prompt=f"Build {entrypoint_name}", max_debug_iterations=3
        )

        llm = QueueLLMClient(
            [
                PlannerOutput(
                    summary="Plan",
                    entrypoint=entrypoint_name,
                    execution=ExecutionConfigSchema(
                        entrypoint=entrypoint_name, runtime="python-3.11", args=[], mode="script"
                    ),
                    tasks=[
                        PlannedTaskSchema(
                            sequence_order=1,
                            title="Create entrypoint",
                            description="Code",
                            target_files=[entrypoint_name],
                        )
                    ],
                ),
                DeveloperOutput(
                    summary="Dev",
                    entrypoint=None,
                    files=[GeneratedFileSpec(path=entrypoint_name, content="print('ok')\n")],
                ),
                TesterOutput(
                    test_strategy="Test",
                    test_files=[
                        GeneratedFileSpec(
                            path="tests/test_app.py",
                            content="def test_dashboard():\n    assert True\n",
                        )
                    ],
                ),
            ]
        )

        ctx = AgentRuntimeContext(
            session=session,
            session_factory=db_session_factory,
            llm_client=llm,
            workspace_manager=ws_manager,
            execution_service=ExecutionService(
                session, workspace_manager=ws_manager, sandbox_executor=executor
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
            "entrypoint": entrypoint_name,
            "execution_config": {
                "entrypoint": entrypoint_name,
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
            "max_debug_iterations": 3,
            "current_stage": "queued",
            "final_status": "",
            "error_summary": None,
            "token_usage": create_initial_token_usage(),
        }

        final_state = await build_agent_graph(ctx).ainvoke(initial_state)
        assert final_state["final_status"] == RunStatus.COMPLETED.value
        assert final_state["entrypoint"] == entrypoint_name
        assert final_state["latest_app_execution"]["command"] == f"python3 -u {entrypoint_name}"
        assert len(runner.ephemeral_commands) == 2
