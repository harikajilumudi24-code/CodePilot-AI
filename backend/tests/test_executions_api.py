from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.dependencies import get_sandbox_executor, get_workspace_manager
from app.core.config import Settings
from app.db.session import get_db_session
from app.main import create_app
from app.services.sandbox_executor import (
    DockerSandboxExecutor,
    RawContainerResult,
    SandboxConfig,
    SandboxUnavailableError,
)
from app.services.workspace_manager import WorkspaceManager


class ScriptedDockerRunner:
    """Deterministic fake Docker runner returning queued RawContainerResult or raising."""

    def __init__(self) -> None:
        self.responses: list[RawContainerResult | Exception] = []
        self.recorded_commands: list[list[str]] = []

    def queue(self, item: RawContainerResult | Exception) -> None:
        self.responses.append(item)

    async def run_container(
        self,
        docker_args: list[str],
        *,
        container_name: str,
        timeout_seconds: int,
        max_output_bytes: int,
    ) -> RawContainerResult:
        self.recorded_commands.append(docker_args)
        outcome = self.responses.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


@pytest.mark.asyncio
async def test_execution_lifecycle_and_history_persistence(
    db_session_factory: async_sessionmaker[AsyncSession],
    workspace_root: Path,
) -> None:
    runner = ScriptedDockerRunner()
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

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
        proj_resp = await client.post("/api/v1/projects", json={"name": "Exec Demo"})
        assert proj_resp.status_code == 201
        project_id = proj_resp.json()["id"]

        await client.post(
            f"/api/v1/projects/{project_id}/files",
            json={"path": "main.py", "content": "print('hello sandbox')\n"},
        )
        await client.post(
            f"/api/v1/projects/{project_id}/files",
            json={"path": "tests/test_sample.py", "content": "def test_pass():\n    assert True\n"},
        )

        # 1. Successful app_run
        runner.queue(
            RawContainerResult(
                exit_code=0,
                stdout="hello sandbox\n",
                stderr="",
                timed_out=False,
                duration_ms=55,
            )
        )
        ok_exec = await client.post(
            f"/api/v1/projects/{project_id}/executions",
            json={"execution_type": "app_run", "entrypoint": "main.py"},
        )
        assert ok_exec.status_code == 201
        ok_data = ok_exec.json()
        assert ok_data["project_id"] == project_id
        assert ok_data["run_id"] is None
        assert ok_data["runtime"] == "python-3.11"
        assert ok_data["exit_code"] == 0
        assert ok_data["stdout"] == "hello sandbox\n"
        assert ok_data["timed_out"] is False
        assert ok_data["duration_ms"] == 55

        # 2. Runtime error execution
        runner.queue(
            RawContainerResult(
                exit_code=1,
                stdout="",
                stderr="ZeroDivisionError: division by zero\n",
                timed_out=False,
                duration_ms=33,
            )
        )
        err_exec = await client.post(
            f"/api/v1/projects/{project_id}/executions",
            json={"execution_type": "app_run", "entrypoint": "main.py"},
        )
        assert err_exec.status_code == 201
        assert err_exec.json()["exit_code"] == 1
        assert "ZeroDivisionError" in err_exec.json()["stderr"]

        # 3. Timeout execution
        runner.queue(
            RawContainerResult(
                exit_code=None,
                stdout="partial\n",
                stderr="Execution timed out after 2s.",
                timed_out=True,
                duration_ms=2001,
            )
        )
        timeout_exec = await client.post(
            f"/api/v1/projects/{project_id}/executions",
            json={"execution_type": "app_run", "entrypoint": "main.py", "timeout_seconds": 2},
        )
        assert timeout_exec.status_code == 201
        assert timeout_exec.json()["timed_out"] is True
        assert timeout_exec.json()["exit_code"] is None

        # 4. Pytest execution
        runner.queue(
            RawContainerResult(
                exit_code=0,
                stdout="1 passed in 0.02s\n",
                stderr="",
                timed_out=False,
                duration_ms=90,
            )
        )
        pytest_exec = await client.post(
            f"/api/v1/projects/{project_id}/executions",
            json={"execution_type": "pytest"},
        )
        assert pytest_exec.status_code == 201
        assert pytest_exec.json()["execution_type"] == "pytest"
        assert "pytest" in pytest_exec.json()["command"]

        # Verify persisted execution history & pagination
        history = await client.get(f"/api/v1/projects/{project_id}/executions?limit=2&offset=0")
        assert history.status_code == 200
        hist_data = history.json()
        assert hist_data["total"] == 4
        assert len(hist_data["items"]) == 2

        single = await client.get(
            f"/api/v1/projects/{project_id}/executions/{ok_data['id']}"
        )
        assert single.status_code == 200
        assert single.json()["id"] == ok_data["id"]

        # 5. Sandbox unavailable -> 503 and NOT persisted in history
        runner.queue(SandboxUnavailableError("Docker daemon is not running"))
        unavail = await client.post(
            f"/api/v1/projects/{project_id}/executions",
            json={"execution_type": "app_run", "entrypoint": "main.py"},
        )
        assert unavail.status_code == 503

        history_after = await client.get(f"/api/v1/projects/{project_id}/executions")
        assert history_after.json()["total"] == 4

        # 6. Missing entrypoint -> 404, unsafe entrypoint -> 400
        missing_entry = await client.post(
            f"/api/v1/projects/{project_id}/executions",
            json={"execution_type": "app_run", "entrypoint": "nope.py"},
        )
        assert missing_entry.status_code == 404

        bad_entry = await client.post(
            f"/api/v1/projects/{project_id}/executions",
            json={"execution_type": "app_run", "entrypoint": "../secret.py"},
        )
        assert bad_entry.status_code == 400

        # 7. Missing execution log -> 404
        missing_log = await client.get(
            f"/api/v1/projects/{project_id}/executions/nonexistent"
        )
        assert missing_log.status_code == 404

        # Verify every invoked container used hardened flags
        for cmd in runner.recorded_commands:
            assert "--network=none" in cmd
            assert "--cap-drop=ALL" in cmd
            assert "--privileged" not in cmd


@pytest.mark.asyncio
async def test_execution_api_cli_args_and_invalid_argv_rejected(
    db_session_factory: async_sessionmaker[AsyncSession],
    workspace_root: Path,
) -> None:
    runner = ScriptedDockerRunner()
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

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
        proj_resp = await client.post("/api/v1/projects", json={"name": "CLI Exec"})
        project_id = proj_resp.json()["id"]
        await client.post(
            f"/api/v1/projects/{project_id}/files",
            json={"path": "main.py", "content": "print('8')\n"},
        )

        runner.queue(
            RawContainerResult(
                exit_code=0,
                stdout="8\n",
                stderr="",
                timed_out=False,
                duration_ms=19,
            )
        )
        cli_resp = await client.post(
            f"/api/v1/projects/{project_id}/executions",
            json={
                "execution_type": "app_run",
                "entrypoint": "main.py",
                "args": ["add", "5", "3"],
                "execution_mode": "cli",
            },
        )
        assert cli_resp.status_code == 201
        assert cli_resp.json()["command"] == "python3 -u main.py add 5 3"
        assert runner.recorded_commands[0][-6:] == ["python3", "-u", "main.py", "add", "5", "3"]

        bad_args_resp = await client.post(
            f"/api/v1/projects/{project_id}/executions",
            json={
                "execution_type": "app_run",
                "entrypoint": "main.py",
                "args": ["add\x00bad"],
                "execution_mode": "cli",
            },
        )
        assert bad_args_resp.status_code == 422

        bad_env_resp = await client.post(
            f"/api/v1/projects/{project_id}/executions",
            json={
                "execution_type": "app_run",
                "entrypoint": "main.py",
                "env_vars": {"GEMINI_API_KEY": "stolen"},
            },
        )
        assert bad_env_resp.status_code == 422


@pytest.mark.asyncio
async def test_execution_api_dependency_install_and_failure_reporting(
    db_session_factory: async_sessionmaker[AsyncSession],
    workspace_root: Path,
) -> None:
    runner = ScriptedDockerRunner()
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

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
        proj_resp = await client.post("/api/v1/projects", json={"name": "Deps API"})
        project_id = proj_resp.json()["id"]
        await client.post(
            f"/api/v1/projects/{project_id}/files",
            json={"path": "app.py", "content": "import httpx\nprint('ready')\n"},
        )
        await client.post(
            f"/api/v1/projects/{project_id}/files",
            json={"path": "requirements.txt", "content": "httpx==0.27.0\n"},
        )

        # 1) Fresh install + app execution -> persists install log and returns app log
        runner.queue(
            RawContainerResult(
                exit_code=0,
                stdout="Successfully installed httpx-0.27.0\n",
                stderr="",
                timed_out=False,
                duration_ms=210,
            )
        )
        runner.queue(
            RawContainerResult(
                exit_code=0,
                stdout="ready\n",
                stderr="",
                timed_out=False,
                duration_ms=35,
            )
        )
        ok_resp = await client.post(
            f"/api/v1/projects/{project_id}/executions",
            json={"execution_type": "app_run", "entrypoint": "app.py"},
        )
        assert ok_resp.status_code == 201
        assert ok_resp.json()["stdout"] == "ready\n"
        assert len(runner.recorded_commands) == 2

        history_resp = await client.get(f"/api/v1/projects/{project_id}/executions")
        assert history_resp.status_code == 200
        commands = [item["command"] for item in history_resp.json()["items"]]
        assert any(cmd.startswith("pip install") for cmd in commands)
        assert "python3 -u app.py" in commands

        # 2) Failed dependency install must abort execution and surface error in response
        upd_resp = await client.put(
            f"/api/v1/projects/{project_id}/files/content",
            json={"path": "requirements.txt", "content": "does-not-exist-pkg-404\n"},
        )
        assert upd_resp.status_code == 200
        runner.queue(
            RawContainerResult(
                exit_code=1,
                stdout="",
                stderr="ERROR: No matching distribution found for does-not-exist-pkg-404",
                timed_out=False,
                duration_ms=140,
            )
        )
        fail_resp = await client.post(
            f"/api/v1/projects/{project_id}/executions",
            json={"execution_type": "app_run", "entrypoint": "app.py"},
        )
        assert fail_resp.status_code == 201
        fail_data = fail_resp.json()
        assert fail_data["exit_code"] == 1
        assert fail_data["command"].startswith("pip install")
        assert "[Dependency installation failed]" in fail_data["stderr"]
        assert "does-not-exist-pkg-404" in fail_data["stderr"]
        # App container did not execute on failed install
        assert len(runner.recorded_commands) == 3
