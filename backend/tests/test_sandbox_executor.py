import sys
from pathlib import Path

import pytest

from app.db.models.execution_log import ExecutionType
from app.services.sandbox_executor import (
    AsyncDockerSubprocessRunner,
    DockerSandboxExecutor,
    RawContainerResult,
    SandboxConfig,
    SandboxUnavailableError,
    SandboxValidationError,
    _assert_safe_deps_docker_command,
    _assert_safe_docker_command,
)
from app.services.workspace_manager import (
    InvalidWorkspacePathError,
    WorkspaceFileNotFoundError,
    WorkspaceManager,
)


class RecordingDockerRunner:
    def __init__(self, result: RawContainerResult) -> None:
        self.result = result
        self.calls: list[dict[str, object]] = []

    async def run_container(
        self,
        docker_args: list[str],
        *,
        container_name: str,
        timeout_seconds: int,
        max_output_bytes: int,
    ) -> RawContainerResult:
        self.calls.append(
            {
                "docker_args": docker_args,
                "container_name": container_name,
                "timeout_seconds": timeout_seconds,
                "max_output_bytes": max_output_bytes,
            }
        )
        return self.result


@pytest.mark.asyncio
async def test_sandbox_security_configuration_and_success(tmp_path: Path) -> None:
    manager = WorkspaceManager(tmp_path / "workspaces")
    manager.create_file("proj-1", "main.py", "print('ok')\n")
    project_ws = manager.get_project_workspace("proj-1").resolve()

    runner = RecordingDockerRunner(
        RawContainerResult(
            exit_code=0,
            stdout="ok\n",
            stderr="",
            timed_out=False,
            duration_ms=42,
        )
    )
    config = SandboxConfig(
        python_image="codepilot-sandbox-python:3.11",
        default_timeout_seconds=12,
        max_timeout_seconds=30,
        cpu_limit=0.5,
        memory_limit_mb=128,
        pids_limit=32,
        tmpfs_size_mb=32,
        sandbox_user="10001:10001",
    )
    executor = DockerSandboxExecutor(manager, config, runner=runner)

    result = await executor.execute(
        project_id="proj-1",
        runtime="python-3.11",
        execution_type=ExecutionType.APP_RUN,
        entrypoint="main.py",
        args=["--flag", "val"],
    )

    assert result.exit_code == 0
    assert result.stdout == "ok\n"
    assert result.timed_out is False
    assert result.command == "python3 -u main.py --flag val"
    assert len(runner.calls) == 1

    cmd = list(result.docker_args)
    joined = " ".join(cmd)
    assert "--privileged" not in cmd
    assert "docker.sock" not in joined
    assert "docker_engine" not in joined
    assert "--rm" in cmd
    assert "--init" in cmd
    assert "--network=none" in cmd
    assert "--cpus=0.5" in cmd
    assert "--memory=128m" in cmd
    assert "--memory-swap=128m" in cmd
    assert "--pids-limit=32" in cmd
    assert "--user=10001:10001" in cmd
    assert "--cap-drop=ALL" in cmd
    assert "--security-opt=no-new-privileges:true" in cmd
    assert "--read-only" in cmd
    assert "--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=32m" in cmd
    assert f"type=bind,src={project_ws},dst=/workspace" in cmd
    assert "-v" not in cmd
    assert "--volume" not in cmd
    assert cmd[-5:] == [
        "codepilot-sandbox-python:3.11",
        "python3",
        "-u",
        "main.py",
        "--flag",
    ] or cmd[-6:] == [
        "codepilot-sandbox-python:3.11",
        "python3",
        "-u",
        "main.py",
        "--flag",
        "val",
    ]


@pytest.mark.asyncio
async def test_sandbox_pytest_command_and_validation(tmp_path: Path) -> None:
    manager = WorkspaceManager(tmp_path / "workspaces")
    manager.create_file("proj-2", "tests/test_math.py", "def test_add():\n    assert 1 + 1 == 2\n")

    runner = RecordingDockerRunner(
        RawContainerResult(exit_code=0, stdout="1 passed", stderr="", timed_out=False, duration_ms=80)
    )
    executor = DockerSandboxExecutor(manager, SandboxConfig(), runner=runner)

    res = await executor.execute(
        project_id="proj-2",
        runtime="python-3.11",
        execution_type=ExecutionType.PYTEST,
        entrypoint="tests/test_math.py",
        args=["-q"],
    )
    assert res.command == "python3 -m pytest -o cache_dir=/tmp/pytest_cache tests/test_math.py -q"

    with pytest.raises(WorkspaceFileNotFoundError):
        await executor.execute(
            project_id="proj-2",
            runtime="python-3.11",
            execution_type=ExecutionType.APP_RUN,
            entrypoint="missing.py",
        )

    with pytest.raises(SandboxValidationError):
        await executor.execute(
            project_id="proj-2",
            runtime="python-3.11",
            execution_type=ExecutionType.APP_RUN,
            entrypoint="tests/test_math.py",
            timeout_seconds=999,
        )

    with pytest.raises(SandboxValidationError):
        await executor.execute(
            project_id="proj-2",
            runtime="node-20",
            execution_type=ExecutionType.APP_RUN,
        )


@pytest.mark.asyncio
async def test_sandbox_cli_args_module_mode_and_safe_argv_validation(tmp_path: Path) -> None:
    manager = WorkspaceManager(tmp_path / "workspaces")
    manager.create_file("proj-cli", "main.py", "import sys; print(sys.argv[1:])\n")
    manager.create_file("proj-cli", "pkg/calc.py", "print('module')\n")

    runner = RecordingDockerRunner(
        RawContainerResult(exit_code=0, stdout="8\n", stderr="", timed_out=False, duration_ms=15)
    )
    executor = DockerSandboxExecutor(manager, SandboxConfig(), runner=runner)

    cli_res = await executor.execute(
        project_id="proj-cli",
        runtime="python-3.11",
        execution_type=ExecutionType.APP_RUN,
        entrypoint="main.py",
        args=["add", "5", "3"],
        execution_mode="cli",
    )
    assert cli_res.command == "python3 -u main.py add 5 3"
    assert list(cli_res.docker_args)[-7:] == [
        "codepilot-sandbox-python:3.11",
        "python3",
        "-u",
        "main.py",
        "add",
        "5",
        "3",
    ]
    assert "/bin/sh" not in cli_res.docker_args
    assert "-c" not in cli_res.docker_args

    mod_res = await executor.execute(
        project_id="proj-cli",
        runtime="python-3.11",
        execution_type=ExecutionType.APP_RUN,
        entrypoint="pkg.calc",
        args=["add", "1", "2"],
        execution_mode="module",
    )
    assert mod_res.command == "python3 -m pkg.calc add 1 2"
    assert list(mod_res.docker_args)[-7:] == [
        "codepilot-sandbox-python:3.11",
        "python3",
        "-m",
        "pkg.calc",
        "add",
        "1",
        "2",
    ]

    # Reject invalid argv / control chars / excessive arg counts / invalid module names
    for bad_args in (["ok", "bad\x00arg"], ["bad\nline"], ["x" * 257], ["a"] * 21):
        with pytest.raises(SandboxValidationError):
            await executor.execute(
                project_id="proj-cli",
                runtime="python-3.11",
                execution_type=ExecutionType.APP_RUN,
                entrypoint="main.py",
                args=bad_args,
                execution_mode="cli",
            )

    with pytest.raises(SandboxValidationError):
        await executor.execute(
            project_id="proj-cli",
            runtime="python-3.11",
            execution_type=ExecutionType.APP_RUN,
            entrypoint="pkg;rm",
            execution_mode="module",
        )

    from app.services.workspace_manager import InvalidWorkspacePathError

    with pytest.raises(InvalidWorkspacePathError):
        await executor.execute(
            project_id="proj-cli",
            runtime="python-3.11",
            execution_type=ExecutionType.APP_RUN,
            entrypoint="pkg;rm -rf /",
            execution_mode="module",
        )


@pytest.mark.asyncio
async def test_sandbox_stdin_and_env_vars_configuration_and_runner(tmp_path: Path) -> None:
    manager = WorkspaceManager(tmp_path / "workspaces")
    manager.create_file("proj-env", "main.py", "import os, sys; print(os.getenv('APP_MODE'), sys.stdin.read())\n")

    class StdinCapturingRunner:
        def __init__(self) -> None:
            self.calls: list[dict[str, object]] = []

        async def run_container(
            self,
            docker_args: list[str],
            *,
            container_name: str,
            timeout_seconds: int,
            max_output_bytes: int,
            stdin_data: str | None = None,
        ) -> RawContainerResult:
            self.calls.append({"docker_args": docker_args, "stdin_data": stdin_data})
            return RawContainerResult(exit_code=0, stdout="prod hello\n", stderr="", timed_out=False, duration_ms=10)

    runner = StdinCapturingRunner()
    executor = DockerSandboxExecutor(manager, SandboxConfig(), runner=runner)

    res = await executor.execute(
        project_id="proj-env",
        runtime="python-3.11",
        execution_type=ExecutionType.APP_RUN,
        entrypoint="main.py",
        stdin_data="hello\n",
        env_vars={"APP_MODE": "prod", "DEBUG_LEVEL": "1"},
    )
    assert res.exit_code == 0
    cmd = list(res.docker_args)
    assert "-i" in cmd
    assert "APP_MODE=prod" in cmd
    assert "DEBUG_LEVEL=1" in cmd
    assert runner.calls[0]["stdin_data"] == "hello\n"

    # Reserved / dangerous env vars must be rejected
    for bad_env in ({"GEMINI_API_KEY": "x"}, {"LD_PRELOAD": "/evil.so"}, {"PATH": "/tmp"}, {"1BAD": "x"}):
        with pytest.raises(SandboxValidationError):
            await executor.execute(
                project_id="proj-env",
                runtime="python-3.11",
                execution_type=ExecutionType.APP_RUN,
                entrypoint="main.py",
                env_vars=bad_env,
            )

    # Real child process stdin forwarding via AsyncDockerSubprocessRunner
    py_runner = AsyncDockerSubprocessRunner(docker_bin=sys.executable)
    stdin_res = await py_runner.run_container(
        [sys.executable, "-c", "import sys; print('GOT:' + sys.stdin.read().strip())"],
        container_name="test-stdin",
        timeout_seconds=5,
        max_output_bytes=1024,
        stdin_data="line1\nline2",
    )
    assert stdin_res.exit_code == 0
    assert "GOT:line1\nline2" in stdin_res.stdout.replace("\r\n", "\n")


def test_assert_safe_docker_command_blocks_insecure_flags(tmp_path: Path) -> None:
    ws = (tmp_path / "ws").resolve()
    ws.mkdir()
    base = [
        "docker",
        "run",
        "--rm",
        "--network=none",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges:true",
        "--read-only",
        "--mount",
        f"type=bind,src={ws},dst=/workspace",
        "codepilot-sandbox-python:3.11",
        "python3",
        "main.py",
    ]
    _assert_safe_docker_command(base, ws)

    with pytest.raises(SandboxValidationError):
        _assert_safe_docker_command([*base, "--privileged"], ws)

    with pytest.raises(SandboxValidationError):
        _assert_safe_docker_command([*base, "-v", "/var/run/docker.sock:/var/run/docker.sock"], ws)

    no_net = [arg for arg in base if arg != "--network=none"]
    with pytest.raises(SandboxValidationError):
        _assert_safe_docker_command(no_net, ws)


@pytest.mark.asyncio
async def test_subprocess_runner_success_error_timeout_and_truncation() -> None:
    runner = AsyncDockerSubprocessRunner(docker_bin="nonexistent-docker-binary-xyz")
    with pytest.raises(SandboxUnavailableError):
        await runner.run_container(
            ["nonexistent-docker-binary-xyz", "run"],
            container_name="test-missing",
            timeout_seconds=5,
            max_output_bytes=1024,
        )

    # Use Python interpreter directly to test AsyncDockerSubprocessRunner's
    # stream capture, non-zero exit handling, timeout killing, and output capping.
    py_runner = AsyncDockerSubprocessRunner(docker_bin=sys.executable)

    ok_res = await py_runner.run_container(
        [sys.executable, "-c", "import sys; print('hello'); print('warn', file=sys.stderr)"],
        container_name="test-ok",
        timeout_seconds=5,
        max_output_bytes=4096,
    )
    assert ok_res.exit_code == 0
    assert ok_res.timed_out is False
    assert "hello" in ok_res.stdout
    assert "warn" in ok_res.stderr

    err_res = await py_runner.run_container(
        [sys.executable, "-c", "import sys; print('boom', file=sys.stderr); sys.exit(2)"],
        container_name="test-err",
        timeout_seconds=5,
        max_output_bytes=4096,
    )
    assert err_res.exit_code == 2
    assert err_res.timed_out is False
    assert "boom" in err_res.stderr

    timeout_res = await py_runner.run_container(
        [sys.executable, "-u", "-c", "import time; print('started'); time.sleep(5)"],
        container_name="test-timeout",
        timeout_seconds=1,
        max_output_bytes=4096,
    )
    assert timeout_res.timed_out is True
    assert timeout_res.exit_code is None
    assert "started" in timeout_res.stdout
    assert "timed out after 1s" in timeout_res.stderr

    trunc_res = await py_runner.run_container(
        [sys.executable, "-c", "print('X' * 10000)"],
        container_name="test-trunc",
        timeout_seconds=5,
        max_output_bytes=256,
    )
    assert trunc_res.exit_code == 0
    assert trunc_res.stdout_truncated is True
    assert "output truncated at 256 bytes" in trunc_res.stdout

    # Exit code 125 mimics Docker CLI daemon/startup failure
    with pytest.raises(SandboxUnavailableError):
        await py_runner.run_container(
            [sys.executable, "-c", "import sys; print('daemon down', file=sys.stderr); sys.exit(125)"],
            container_name="test-125",
            timeout_seconds=5,
            max_output_bytes=4096,
        )


@pytest.mark.asyncio
async def test_sandbox_dependency_install_caching_and_security(tmp_path: Path) -> None:
    manager = WorkspaceManager(tmp_path / "workspaces")
    manager.create_file("proj-deps", "app.py", "import httpx; print(httpx.__name__)\n")
    manager.create_file("proj-deps", "tests/test_app.py", "def test_ok():\n    assert True\n")
    manager.create_file(
        "proj-deps",
        "requirements.txt",
        "# web client\nhttpx==0.27.0  # pin\n\npydantic>=2.0\n",
    )

    class SequenceRunner:
        def __init__(self, outcomes: list[RawContainerResult]) -> None:
            self.outcomes = list(outcomes)
            self.calls: list[list[str]] = []

        async def run_container(
            self,
            docker_args: list[str],
            *,
            container_name: str,
            timeout_seconds: int,
            max_output_bytes: int,
        ) -> RawContainerResult:
            self.calls.append(docker_args)
            return self.outcomes.pop(0)

    runner = SequenceRunner(
        [
            # 1) pip install container
            RawContainerResult(
                exit_code=0,
                stdout="Successfully installed httpx-0.27.0 pydantic-2.9.0\n",
                stderr="",
                timed_out=False,
                duration_ms=410,
            ),
            # 2) app run container
            RawContainerResult(
                exit_code=0,
                stdout="httpx\n",
                stderr="",
                timed_out=False,
                duration_ms=25,
            ),
            # 3) pytest container (should hit cache -> NO pip install)
            RawContainerResult(
                exit_code=0,
                stdout="1 passed\n",
                stderr="",
                timed_out=False,
                duration_ms=30,
            ),
            # 4) incremental pip install after adding a package
            RawContainerResult(
                exit_code=0,
                stdout="Successfully installed click-8.1.7\n",
                stderr="",
                timed_out=False,
                duration_ms=200,
            ),
            # 5) app run after incremental update
            RawContainerResult(
                exit_code=0,
                stdout="httpx\n",
                stderr="",
                timed_out=False,
                duration_ms=20,
            ),
        ]
    )
    executor = DockerSandboxExecutor(manager, SandboxConfig(), runner=runner)

    res = await executor.execute(
        project_id="proj-deps",
        runtime="python-3.11",
        execution_type=ExecutionType.APP_RUN,
        entrypoint="app.py",
    )
    assert res.exit_code == 0
    assert res.stdout == "httpx\n"
    assert len(runner.calls) == 2

    install_cmd = runner.calls[0]
    assert "--network=bridge" in install_cmd
    assert "--network=none" not in install_cmd
    assert "--cap-drop=ALL" in install_cmd
    assert "--read-only" in install_cmd
    assert "--security-opt=no-new-privileges:true" in install_cmd
    assert "--target=/workspace/.codepilot_deps" in install_cmd
    assert "/workspace/requirements.txt" in install_cmd

    app_cmd = runner.calls[1]
    assert "--network=none" in app_cmd
    assert "PYTHONPATH=/workspace/.codepilot_deps" in app_cmd

    # .codepilot_deps is hidden from workspace file listings and blocked from direct file writes
    listed_paths = {item.path for item in manager.list_files("proj-deps")}
    assert "app.py" in listed_paths
    assert "requirements.txt" in listed_paths
    assert all(not p.startswith(".codepilot_deps") for p in listed_paths)
    with pytest.raises(InvalidWorkspacePathError):
        manager.create_file("proj-deps", ".codepilot_deps/evil.py", "print(1)")

    # Pytest run reuses cached environment without re-running pip
    pytest_res = await executor.execute(
        project_id="proj-deps",
        runtime="python-3.11",
        execution_type=ExecutionType.PYTEST,
    )
    assert pytest_res.exit_code == 0
    assert len(runner.calls) == 3
    pytest_cmd = runner.calls[2]
    assert "--network=none" in pytest_cmd
    assert "PYTHONPATH=/workspace/.codepilot_deps" in pytest_cmd

    # Adding another package incrementally triggers a fresh pip install and keeps existing cache dir
    deps_dir = manager.get_project_workspace("proj-deps") / ".codepilot_deps"
    marker_file = deps_dir / "existing_marker.txt"
    marker_file.write_text("keep", encoding="utf-8")
    manager.update_file(
        "proj-deps",
        "requirements.txt",
        "httpx==0.27.0\npydantic>=2.0\nclick>=8.1\n",
    )
    res2 = await executor.execute(
        project_id="proj-deps",
        runtime="python-3.11",
        execution_type=ExecutionType.APP_RUN,
        entrypoint="app.py",
    )
    assert res2.exit_code == 0
    assert len(runner.calls) == 5
    assert marker_file.exists()


@pytest.mark.asyncio
async def test_sandbox_dependency_install_failure_and_invalid_requirements(tmp_path: Path) -> None:
    manager = WorkspaceManager(tmp_path / "workspaces")
    manager.create_file("proj-bad", "main.py", "print('should not run')\n")
    manager.create_file("proj-bad", "requirements.txt", "nonexistent-pkg-xyz==9.9.9\n")

    runner = RecordingDockerRunner(
        RawContainerResult(
            exit_code=1,
            stdout="",
            stderr="ERROR: Could not find a version that satisfies the requirement nonexistent-pkg-xyz==9.9.9",
            timed_out=False,
            duration_ms=150,
        )
    )
    executor = DockerSandboxExecutor(manager, SandboxConfig(), runner=runner)

    res = await executor.execute(
        project_id="proj-bad",
        runtime="python-3.11",
        execution_type=ExecutionType.APP_RUN,
        entrypoint="main.py",
    )
    assert res.exit_code == 1
    assert res.command.startswith("pip install")
    assert "[Dependency installation failed]" in res.stderr
    assert "nonexistent-pkg-xyz" in res.stderr
    # App container must NEVER run after failed dependency install
    assert len(runner.calls) == 1
    # Cache state must not exist so retry runs pip again
    state_file = manager.get_project_workspace("proj-bad") / ".codepilot_deps" / ".install_state.json"
    assert not state_file.exists()

    # Unsafe pip options inside requirements.txt must fail before launching Docker
    manager.update_file("proj-bad", "requirements.txt", "--target=/etc flask\n")
    res_invalid = await executor.execute(
        project_id="proj-bad",
        runtime="python-3.11",
        execution_type=ExecutionType.APP_RUN,
        entrypoint="main.py",
    )
    assert res_invalid.exit_code == 1
    assert "Invalid requirements.txt" in res_invalid.stderr
    assert len(runner.calls) == 1


def test_assert_safe_deps_docker_command_blocks_insecure_flags(tmp_path: Path) -> None:
    ws = (tmp_path / "ws").resolve()
    ws.mkdir()
    executor = DockerSandboxExecutor(WorkspaceManager(tmp_path), SandboxConfig())
    valid = executor.build_deps_install_docker_command(workspace_dir=ws, container_name="deps-ok")
    _assert_safe_deps_docker_command(valid, ws, "codepilot-sandbox-python:3.11")

    with pytest.raises(SandboxValidationError):
        bad_net = [tok if tok != "--network=bridge" else "--network=host" for tok in valid]
        _assert_safe_deps_docker_command(bad_net, ws, "codepilot-sandbox-python:3.11")

    with pytest.raises(SandboxValidationError):
        bad_cmd = [*valid[:-3], "bash"]
        _assert_safe_deps_docker_command(bad_cmd, ws, "codepilot-sandbox-python:3.11")
