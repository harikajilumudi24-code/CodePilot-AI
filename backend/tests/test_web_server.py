from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agents.graph import build_agent_graph
from app.agents.nodes import AgentRuntimeContext, _diagnose_app_execution_failure
from app.agents.state import AgentWorkflowState, create_initial_token_usage
from app.api.dependencies import (
    get_sandbox_executor,
    get_web_server_manager,
    get_workspace_manager,
)
from app.core.config import Settings
from app.db.models.agent_run import RunStatus
from app.db.models.execution_log import ExecutionType
from app.db.repositories.agent_run_repository import AgentRunRepository
from app.db.repositories.project_file_repository import ProjectFileRepository
from app.db.repositories.project_repository import ProjectRepository
from app.db.repositories.test_result_repository import TestResultRepository
from app.db.session import get_db_session
from app.main import create_app
from app.schemas.agent_outputs import (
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
    SandboxValidationError,
    _assert_safe_web_docker_command,
)
from app.services.web_server_manager import WebServerManager
from app.services.workspace_manager import WorkspaceManager


@dataclass
class FakeContainerState:
    container_name: str
    docker_args: list[str]
    running: bool = True
    exit_code: int | None = None
    host_port: int = 54001
    stdout: str = ""
    stderr: str = ""
    error: str = ""
    inspect_calls: int = 0
    crash_after_inspect_calls: int | None = None
    crash_exit_code: int = 1
    crash_stderr: str = ""


class FakeWebDockerRunner:
    """Deterministic fake runner implementing both DockerRunner and WebDockerRunner."""

    def __init__(self, *, base_host_port: int = 54001) -> None:
        self._next_port = base_host_port
        self.containers: dict[str, FakeContainerState] = {}
        self.started_commands: list[list[str]] = []
        self.stopped_containers: list[str] = []
        self.ephemeral_calls: list[dict[str, Any]] = []
        self.ephemeral_outcomes: list[RawContainerResult] = []
        self.next_start_behavior: dict[str, Any] = {}

    def queue_ephemeral(self, result: RawContainerResult) -> None:
        self.ephemeral_outcomes.append(result)

    def configure_next_container(self, **kwargs: Any) -> None:
        self.next_start_behavior = dict(kwargs)

    async def run_container(
        self,
        docker_args: list[str],
        *,
        container_name: str,
        timeout_seconds: int,
        max_output_bytes: int,
        stdin_data: str | None = None,
    ) -> RawContainerResult:
        self.ephemeral_calls.append(
            {
                "docker_args": docker_args,
                "container_name": container_name,
                "timeout_seconds": timeout_seconds,
                "stdin_data": stdin_data,
            }
        )
        if self.ephemeral_outcomes:
            return self.ephemeral_outcomes.pop(0)
        return RawContainerResult(
            exit_code=0,
            stdout="ok\n",
            stderr="",
            timed_out=False,
            duration_ms=25,
        )

    async def start_detached_container(
        self,
        docker_args: list[str],
        *,
        container_name: str,
    ) -> str:
        self.started_commands.append(docker_args)
        port = self._next_port
        self._next_port += 1
        behavior = dict(self.next_start_behavior)
        self.next_start_behavior = {}

        state = FakeContainerState(
            container_name=container_name,
            docker_args=docker_args,
            running=behavior.get("running", True),
            exit_code=behavior.get("exit_code", None),
            host_port=port,
            stdout=behavior.get("stdout", ""),
            stderr=behavior.get("stderr", "* Running on http://0.0.0.0:5000\n"),
            error=behavior.get("error", ""),
            crash_after_inspect_calls=behavior.get("crash_after_inspect_calls"),
            crash_exit_code=behavior.get("crash_exit_code", 1),
            crash_stderr=behavior.get("crash_stderr", ""),
        )
        self.containers[container_name] = state
        return f"cid-{container_name}"

    async def get_published_port(
        self,
        container_name: str,
        container_port: int,
    ) -> int | None:
        state = self.containers.get(container_name)
        if state is None or not state.running:
            return None
        return state.host_port

    async def inspect_container(self, container_name: str) -> ContainerInspectState:
        state = self.containers.get(container_name)
        if state is None:
            return ContainerInspectState(exists=False, running=False, exit_code=None)
        state.inspect_calls += 1
        if (
            state.running
            and state.crash_after_inspect_calls is not None
            and state.inspect_calls >= state.crash_after_inspect_calls
        ):
            state.running = False
            state.exit_code = state.crash_exit_code
            if state.crash_stderr:
                state.stderr = f"{state.stderr}\n{state.crash_stderr}".strip()
        return ContainerInspectState(
            exists=True,
            running=state.running,
            exit_code=state.exit_code,
            error=state.error,
        )

    async def get_container_logs(
        self,
        container_name: str,
        *,
        max_output_bytes: int,
    ) -> ContainerLogsResult:
        state = self.containers.get(container_name)
        if state is None:
            return ContainerLogsResult(stdout="", stderr="")
        return ContainerLogsResult(stdout=state.stdout, stderr=state.stderr)

    async def stop_and_remove_container(
        self,
        container_name: str,
        *,
        grace_seconds: int = 3,
    ) -> None:
        self.stopped_containers.append(container_name)
        state = self.containers.get(container_name)
        if state is not None:
            state.running = False


@pytest.mark.asyncio
async def test_web_server_startup_readiness_and_security_flags(tmp_path: Path) -> None:
    ws_manager = WorkspaceManager(tmp_path / "workspaces")
    ws_manager.create_file(
        "proj-web",
        "app.py",
        "from flask import Flask\napp = Flask(__name__)\n@app.route('/')\ndef home():\n    return 'hi'\napp.run()\n",
    )
    project_ws = ws_manager.get_project_workspace("proj-web").resolve()

    runner = FakeWebDockerRunner(base_host_port=55100)
    probe_attempts: list[tuple[str, int]] = []

    async def scripted_probe(host: str, port: int, timeout: float) -> bool:
        probe_attempts.append((host, port))
        # Not ready on first 2 probes, ready on 3rd probe
        return len(probe_attempts) >= 3

    executor = DockerSandboxExecutor(
        ws_manager,
        SandboxConfig(
            web_startup_timeout_seconds=5,
            web_readiness_poll_interval_seconds=0.05,
        ),
        runner=runner,
    )
    manager = WebServerManager(readiness_probe=scripted_probe)

    res = await manager.start_server(
        project_id="proj-web",
        runtime="python-3.11",
        sandbox_executor=executor,
        entrypoint="app.py",
    )

    assert res.ready is True
    assert res.exit_code == 0
    assert res.timed_out is False
    assert res.info.status == "running"
    assert res.info.host_port == 55100
    assert res.info.preview_url == "http://127.0.0.1:55100"
    assert res.command == "python3 -u app.py"
    assert len(probe_attempts) == 3
    assert "[CodePilot] Web server ready at http://127.0.0.1:55100" in res.stdout
    assert "* Running on http://0.0.0.0:5000" in res.stderr

    # Container must remain running in background after readiness succeeds
    assert res.info.container_name is not None
    assert runner.containers[res.info.container_name].running is True
    assert runner.stopped_containers == []

    # Verify hardened Docker isolation & localhost-only port mapping
    cmd = list(res.docker_args)
    _assert_safe_web_docker_command(cmd, project_ws)
    assert "-d" in cmd
    assert "--init" in cmd
    assert "--network=bridge" in cmd
    assert "127.0.0.1:0:5000" in cmd
    assert "--cap-drop=ALL" in cmd
    assert "--security-opt=no-new-privileges:true" in cmd
    assert "--read-only" in cmd
    assert "--privileged" not in cmd
    assert "--network=host" not in cmd

    await manager.shutdown()


@pytest.mark.asyncio
async def test_web_server_stop_restart_and_project_separation(tmp_path: Path) -> None:
    ws_manager = WorkspaceManager(tmp_path / "workspaces")
    ws_manager.create_file("proj-a", "app.py", "print('a')\n")
    ws_manager.create_file("proj-b", "app.py", "print('b')\n")

    runner = FakeWebDockerRunner(base_host_port=55200)

    async def always_ready(host: str, port: int, timeout: float) -> bool:
        return True

    executor = DockerSandboxExecutor(
        ws_manager,
        SandboxConfig(web_readiness_poll_interval_seconds=0.05),
        runner=runner,
    )
    manager = WebServerManager(readiness_probe=always_ready)

    res_a = await manager.start_server(
        project_id="proj-a",
        runtime="python-3.11",
        sandbox_executor=executor,
        entrypoint="app.py",
    )
    res_b = await manager.start_server(
        project_id="proj-b",
        runtime="python-3.11",
        sandbox_executor=executor,
        entrypoint="app.py",
    )

    assert res_a.info.preview_url == "http://127.0.0.1:55200"
    assert res_b.info.preview_url == "http://127.0.0.1:55201"
    assert res_a.info.container_name != res_b.info.container_name
    assert runner.containers[res_a.info.container_name].running is True
    assert runner.containers[res_b.info.container_name].running is True

    # Restarting Project A stops Project A's first container and leaves Project B running
    old_a_container = res_a.info.container_name
    restart_a = await manager.restart_server(
        project_id="proj-a",
        runtime="python-3.11",
        sandbox_executor=executor,
    )
    assert restart_a.ready is True
    assert restart_a.info.container_name != old_a_container
    assert restart_a.info.preview_url == "http://127.0.0.1:55202"
    assert old_a_container in runner.stopped_containers
    assert runner.containers[res_b.info.container_name].running is True

    # Explicit Stop on Project A stops Project A only
    stopped_a = await manager.stop_server("proj-a")
    assert stopped_a.status == "stopped"
    assert stopped_a.preview_url is None
    assert restart_a.info.container_name in runner.stopped_containers
    assert runner.containers[res_b.info.container_name].running is True

    await manager.shutdown()
    assert res_b.info.container_name in runner.stopped_containers


@pytest.mark.asyncio
async def test_web_server_failed_startup_crash_and_timeout(tmp_path: Path) -> None:
    ws_manager = WorkspaceManager(tmp_path / "workspaces")
    ws_manager.create_file("proj-fail", "app.py", "import nonexistent_module\n")

    runner = FakeWebDockerRunner(base_host_port=55300)
    executor = DockerSandboxExecutor(
        ws_manager,
        SandboxConfig(
            web_startup_timeout_seconds=1,
            web_readiness_poll_interval_seconds=0.05,
        ),
        runner=runner,
    )

    async def never_ready(host: str, port: int, timeout: float) -> bool:
        return False

    manager = WebServerManager(readiness_probe=never_ready)

    # 1) Immediate startup crash (exit code 1 with Python traceback)
    runner.configure_next_container(
        running=False,
        exit_code=1,
        stderr="Traceback (most recent call last):\nModuleNotFoundError: No module named 'nonexistent_module'\n",
    )
    crash_res = await manager.start_server(
        project_id="proj-fail",
        runtime="python-3.11",
        sandbox_executor=executor,
        entrypoint="app.py",
    )
    assert crash_res.ready is False
    assert crash_res.timed_out is False
    assert crash_res.exit_code == 1
    assert crash_res.info.status == "error"
    assert crash_res.info.preview_url is None
    assert "ModuleNotFoundError" in crash_res.stderr
    assert len(runner.stopped_containers) == 1

    # 2) Premature exit with code 0 without listening
    runner.configure_next_container(
        running=False,
        exit_code=0,
        stdout="printed and exited\n",
        stderr="",
    )
    premature_res = await manager.start_server(
        project_id="proj-fail",
        runtime="python-3.11",
        sandbox_executor=executor,
        entrypoint="app.py",
    )
    assert premature_res.ready is False
    assert premature_res.timed_out is False
    assert premature_res.exit_code == 1
    assert premature_res.info.status == "error"
    assert "before listening on port 5000" in premature_res.stderr

    # 3) Startup/readiness timeout when container stays running but never responds to HTTP
    runner.configure_next_container(
        running=True,
        stderr="* Initializing slow app...\n",
    )
    timeout_res = await manager.start_server(
        project_id="proj-fail",
        runtime="python-3.11",
        sandbox_executor=executor,
        entrypoint="app.py",
        timeout_seconds=1,
    )
    assert timeout_res.ready is False
    assert timeout_res.timed_out is True
    assert timeout_res.exit_code is None
    assert timeout_res.info.status == "error"
    assert "startup timed out after 1s" in timeout_res.stderr
    assert "Initializing slow app" in timeout_res.stderr
    assert len(runner.stopped_containers) == 3


@pytest.mark.asyncio
async def test_web_api_lifecycle_and_cli_execution_unchanged(
    db_session_factory: async_sessionmaker[AsyncSession],
    workspace_root: Path,
) -> None:
    runner = FakeWebDockerRunner(base_host_port=55400)

    async def always_ready(host: str, port: int, timeout: float) -> bool:
        return True

    web_manager = WebServerManager(readiness_probe=always_ready)
    settings = Settings(
        DATABASE_URL="sqlite+aiosqlite:///:memory:",
        WORKSPACE_ROOT=str(workspace_root),
    )
    app = create_app(settings=settings)
    ws_manager = WorkspaceManager.from_settings(settings)
    executor = DockerSandboxExecutor(
        ws_manager,
        SandboxConfig.from_settings(settings),
        runner=runner,
    )

    async def override_db():
        async with db_session_factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[get_workspace_manager] = lambda: ws_manager
    app.dependency_overrides[get_sandbox_executor] = lambda: executor
    app.dependency_overrides[get_web_server_manager] = lambda: web_manager

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
        proj_resp = await client.post("/api/v1/projects", json={"name": "Student Portal"})
        assert proj_resp.status_code == 201
        project_id = proj_resp.json()["id"]

        await client.post(
            f"/api/v1/projects/{project_id}/files",
            json={"path": "app.py", "content": "from flask import Flask\napp = Flask(__name__)\n"},
        )
        await client.post(
            f"/api/v1/projects/{project_id}/files",
            json={"path": "cli.py", "content": "import sys; print(sum(map(int, sys.argv[1:])))\n"},
        )
        await client.post(
            f"/api/v1/projects/{project_id}/files",
            json={"path": "tests/test_ok.py", "content": "def test_ok():\n    assert True\n"},
        )

        # 1) Start web server via dedicated /web/start endpoint
        start_resp = await client.post(
            f"/api/v1/projects/{project_id}/web/start",
            json={"entrypoint": "app.py"},
        )
        assert start_resp.status_code == 200
        start_data = start_resp.json()
        assert start_data["status"] == "running"
        assert start_data["preview_url"] == "http://127.0.0.1:55400"
        assert start_data["execution_log_id"] is not None

        # 2) Check status & logs
        status_resp = await client.get(f"/api/v1/projects/{project_id}/web/status")
        assert status_resp.status_code == 200
        assert status_resp.json()["status"] == "running"
        assert status_resp.json()["preview_url"] == "http://127.0.0.1:55400"

        logs_resp = await client.get(f"/api/v1/projects/{project_id}/web/logs")
        assert logs_resp.status_code == 200
        assert "Running on http://0.0.0.0:5000" in logs_resp.json()["stderr"]

        # 3) Restart without body preserves entrypoint and issues new port
        restart_resp = await client.post(f"/api/v1/projects/{project_id}/web/restart")
        assert restart_resp.status_code == 200
        assert restart_resp.json()["status"] == "running"
        assert restart_resp.json()["preview_url"] == "http://127.0.0.1:55401"

        # 4) Stop web server
        stop_resp = await client.post(f"/api/v1/projects/{project_id}/web/stop")
        assert stop_resp.status_code == 200
        assert stop_resp.json()["status"] == "stopped"
        assert stop_resp.json()["preview_url"] is None

        # 5) POST /executions with execution_mode='web' returns preview_url & server_status
        exec_web_resp = await client.post(
            f"/api/v1/projects/{project_id}/executions",
            json={
                "execution_type": "app_run",
                "entrypoint": "app.py",
                "execution_mode": "web",
            },
        )
        assert exec_web_resp.status_code == 201
        exec_web_data = exec_web_resp.json()
        assert exec_web_data["exit_code"] == 0
        assert exec_web_data["timed_out"] is False
        assert exec_web_data["preview_url"] == "http://127.0.0.1:55402"
        assert exec_web_data["server_status"] == "running"

        # 6) Normal CLI execution remains unchanged (--network=none, ephemeral, no preview_url)
        runner.queue_ephemeral(
            RawContainerResult(
                exit_code=0,
                stdout="8\n",
                stderr="",
                timed_out=False,
                duration_ms=18,
            )
        )
        cli_resp = await client.post(
            f"/api/v1/projects/{project_id}/executions",
            json={
                "execution_type": "app_run",
                "entrypoint": "cli.py",
                "args": ["5", "3"],
                "execution_mode": "cli",
            },
        )
        assert cli_resp.status_code == 201
        cli_data = cli_resp.json()
        assert cli_data["command"] == "python3 -u cli.py 5 3"
        assert cli_data["stdout"] == "8\n"
        assert cli_data["preview_url"] is None
        assert cli_data["server_status"] is None
        assert "--network=none" in runner.ephemeral_calls[0]["docker_args"]
        assert runner.ephemeral_calls[0]["timeout_seconds"] == 15

        # 7) Pytest execution remains unchanged and rejects execution_mode='web'
        runner.queue_ephemeral(
            RawContainerResult(
                exit_code=0,
                stdout="1 passed\n",
                stderr="",
                timed_out=False,
                duration_ms=30,
            )
        )
        pytest_resp = await client.post(
            f"/api/v1/projects/{project_id}/executions",
            json={"execution_type": "pytest"},
        )
        assert pytest_resp.status_code == 201
        assert "--network=none" in runner.ephemeral_calls[1]["docker_args"]

        bad_pytest_web = await client.post(
            f"/api/v1/projects/{project_id}/executions",
            json={"execution_type": "pytest", "execution_mode": "web"},
        )
        assert bad_pytest_web.status_code == 400

        # 8) Deleting project stops its running web container
        active_container = (await client.get(f"/api/v1/projects/{project_id}/web/status")).json()[
            "container_name"
        ]
        del_resp = await client.delete(f"/api/v1/projects/{project_id}")
        assert del_resp.status_code == 204
        assert active_container in runner.stopped_containers

    await web_manager.shutdown()


@pytest.mark.asyncio
async def test_agent_workflow_flask_web_mode_and_timeout_diagnosis(
    db_session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
) -> None:
    # Verify diagnostic helper recognizes Flask server timeout when misconfigured as script
    kind, msg = _diagnose_app_execution_failure(
        command="python3 -u app.py",
        exit_code=None,
        stdout="",
        stderr="* Running on http://127.0.0.1:5000\nExecution timed out after 15s.",
        timed_out=True,
        exec_cfg={"mode": "script", "args": []},
    )
    assert kind == "web_server_in_script_mode"
    assert "execution.mode to 'web'" in msg

    class QueueLLM:
        def __init__(self, items: list[Any]) -> None:
            self._items = list(items)

        async def generate_structured(self, **kwargs: Any) -> LLMCallResult[Any]:
            return LLMCallResult(
                parsed=self._items.pop(0),
                model="gemini-2.5-flash",
                prompt_tokens=50,
                completion_tokens=25,
                total_tokens=75,
            )

    ws_manager = WorkspaceManager(tmp_path / "workspaces")
    runner = FakeWebDockerRunner(base_host_port=55500)
    pytest_payload = {
        "exit_code": 0,
        "xml_present": True,
        "suites": [{"tests": 1, "failures": 0, "errors": 0, "skipped": 0}],
        "cases": [
            {
                "classname": "tests.test_app",
                "name": "test_home",
                "status": "passed",
                "duration": "0.01",
                "message": "",
            }
        ],
    }
    runner.queue_ephemeral(
        RawContainerResult(
            exit_code=0,
            stdout=f"tests/test_app.py::test_home PASSED\n{PYTEST_REPORT_MARKER}{json.dumps(pytest_payload)}",
            stderr="",
            timed_out=False,
            duration_ms=25,
        )
    )

    executor = DockerSandboxExecutor(ws_manager, SandboxConfig(), runner=runner)

    async def always_ready(host: str, port: int, timeout: float) -> bool:
        return True

    web_manager = WebServerManager(readiness_probe=always_ready)

    async with db_session_factory() as session:
        proj = await ProjectRepository(session).create(
            name="Student Management System",
            description="Flask app",
            runtime="python-3.11",
        )
        run_repo = AgentRunRepository(session)
        run = await run_repo.create_run(
            project_id=proj.id,
            prompt="Build a Student Management System with Flask",
            max_debug_iterations=3,
        )
        ctx = AgentRuntimeContext(
            session=session,
            session_factory=db_session_factory,
            llm_client=QueueLLM(
                [
                    PlannerOutput(
                        summary="Build Flask Student Management System",
                        entrypoint="app.py",
                        execution=ExecutionConfigSchema(
                            entrypoint="app.py",
                            runtime="python-3.11",
                            args=[],
                            mode="web",
                        ),
                        tasks=[
                            PlannedTaskSchema(
                                sequence_order=1,
                                title="Create Flask app",
                                description="Implement routes",
                                target_files=["app.py"],
                            )
                        ],
                    ),
                    DeveloperOutput(
                        summary="Created app.py",
                        entrypoint="app.py",
                        execution=ExecutionConfigSchema(
                            entrypoint="app.py",
                            runtime="python-3.11",
                            args=[],
                            mode="web",
                        ),
                        files=[
                            GeneratedFileSpec(
                                path="app.py",
                                content=(
                                    "from flask import Flask\n"
                                    "app = Flask(__name__)\n"
                                    "@app.route('/')\n"
                                    "def index():\n"
                                    "    return '<h1>Students</h1>'\n"
                                    "if __name__ == '__main__':\n"
                                    "    app.run(host='0.0.0.0', port=5000)\n"
                                ),
                            )
                        ],
                    ),
                    TesterOutput(
                        test_strategy="Test routes",
                        test_files=[
                            GeneratedFileSpec(
                                path="tests/test_app.py",
                                content="def test_home():\n    assert True\n",
                            )
                        ],
                    ),
                ]
            ),
            workspace_manager=ws_manager,
            execution_service=ExecutionService(
                session,
                workspace_manager=ws_manager,
                sandbox_executor=executor,
                web_server_manager=web_manager,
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
            "max_debug_iterations": 3,
            "current_stage": "queued",
            "final_status": "",
            "error_summary": None,
            "token_usage": create_initial_token_usage(),
        }

        graph = build_agent_graph(ctx)
        final_state = await graph.ainvoke(initial_state)

        assert final_state["final_status"] == RunStatus.COMPLETED.value
        assert final_state["latest_app_execution"]["exit_code"] == 0
        assert final_state["latest_app_execution"]["timed_out"] is False

        live_status = await web_manager.get_status(proj.id, sandbox_executor=executor)
        assert live_status.status == "running"
        assert live_status.preview_url == "http://127.0.0.1:55500"

    await web_manager.shutdown()


def test_sandbox_web_mode_rejects_direct_ephemeral_execute(tmp_path: Path) -> None:
    ws_manager = WorkspaceManager(tmp_path / "workspaces")
    ws_manager.create_file("proj-1", "app.py", "print('hi')\n")
    executor = DockerSandboxExecutor(ws_manager, SandboxConfig())

    import asyncio

    with pytest.raises(SandboxValidationError, match="WebServerManager"):
        asyncio.run(
            executor.execute(
                project_id="proj-1",
                runtime="python-3.11",
                execution_type=ExecutionType.APP_RUN,
                entrypoint="app.py",
                execution_mode="web",
            )
        )
