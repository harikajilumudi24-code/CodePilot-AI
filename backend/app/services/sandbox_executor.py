from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import shlex
import shutil
import time
import uuid
from collections.abc import Coroutine, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from app.core.config import Settings
from app.db.models.execution_log import ExecutionType
from app.schemas.execution import ExecutionMode, validate_argv_list, validate_env_vars_dict
from app.services.workspace_manager import (
    InvalidWorkspacePathError,
    WorkspaceFileNotFoundError,
    WorkspaceManager,
)

_MODULE_NAME_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*$")
DEPS_DIR_NAME = ".codepilot_deps"
DEPS_STATE_FILENAME = ".install_state.json"
_DISALLOWED_PIP_OPTION_PATTERN = re.compile(
    r"(?:^|\s)(?:-t|--target|--prefix|--root|--user|-e\s+/|file://)",
    re.IGNORECASE,
)


class SandboxError(Exception):
    """Base exception for Docker sandbox execution failures."""


class SandboxValidationError(SandboxError):
    """Raised when execution parameters fail validation."""


class SandboxUnavailableError(SandboxError):
    """Raised when the Docker daemon or sandbox image is unavailable."""


@dataclass(frozen=True)
class SandboxConfig:
    docker_bin: str = "docker"
    python_image: str = "codepilot-sandbox-python:3.11"
    default_timeout_seconds: int = 15
    max_timeout_seconds: int = 60
    cpu_limit: float = 1.0
    memory_limit_mb: int = 256
    pids_limit: int = 64
    tmpfs_size_mb: int = 64
    deps_timeout_seconds: int = 120
    deps_memory_limit_mb: int = 512
    deps_tmpfs_size_mb: int = 256
    max_output_bytes: int = 262_144
    sandbox_user: str = "10001:10001"
    web_port: int = 5000
    web_startup_timeout_seconds: int = 15
    web_readiness_poll_interval_seconds: float = 0.2

    @classmethod
    def from_settings(cls, settings: Settings) -> SandboxConfig:
        return cls(
            docker_bin=settings.sandbox_docker_bin,
            python_image=settings.sandbox_python_image,
            default_timeout_seconds=settings.sandbox_default_timeout_seconds,
            max_timeout_seconds=settings.sandbox_max_timeout_seconds,
            cpu_limit=settings.sandbox_cpu_limit,
            memory_limit_mb=settings.sandbox_memory_limit_mb,
            pids_limit=settings.sandbox_pids_limit,
            tmpfs_size_mb=settings.sandbox_tmpfs_size_mb,
            deps_timeout_seconds=settings.sandbox_deps_timeout_seconds,
            deps_memory_limit_mb=settings.sandbox_deps_memory_limit_mb,
            deps_tmpfs_size_mb=settings.sandbox_deps_tmpfs_size_mb,
            max_output_bytes=settings.sandbox_max_output_bytes,
            sandbox_user=settings.sandbox_user,
            web_port=settings.sandbox_web_port,
            web_startup_timeout_seconds=settings.sandbox_web_startup_timeout_seconds,
            web_readiness_poll_interval_seconds=settings.sandbox_web_readiness_poll_interval_seconds,
        )


@dataclass(frozen=True)
class RawContainerResult:
    exit_code: int | None
    stdout: str
    stderr: str
    timed_out: bool
    duration_ms: int
    stdout_truncated: bool = False
    stderr_truncated: bool = False


@dataclass(frozen=True)
class SandboxExecutionResult:
    command: str
    docker_args: tuple[str, ...]
    exit_code: int | None
    stdout: str
    stderr: str
    timed_out: bool
    duration_ms: int
    stdout_truncated: bool = False
    stderr_truncated: bool = False


@dataclass(frozen=True)
class DependencyInstallResult:
    """Outcome of inspecting requirements.txt and ensuring sandbox dependencies exist."""

    ran: bool
    cached: bool
    success: bool
    command: str
    docker_args: tuple[str, ...]
    exit_code: int | None
    stdout: str
    stderr: str
    timed_out: bool
    duration_ms: int
    requirements: tuple[str, ...] = ()


@dataclass(frozen=True)
class ContainerInspectState:
    exists: bool
    running: bool
    exit_code: int | None
    error: str = ""


@dataclass(frozen=True)
class ContainerLogsResult:
    stdout: str
    stderr: str
    stdout_truncated: bool = False
    stderr_truncated: bool = False


class DockerRunner(Protocol):
    """Abstraction over subprocess Docker execution to keep unit tests deterministic."""

    async def run_container(
        self,
        docker_args: list[str],
        *,
        container_name: str,
        timeout_seconds: int,
        max_output_bytes: int,
    ) -> RawContainerResult: ...


class WebDockerRunner(Protocol):
    """Abstraction over detached Docker container lifecycle for long-running web servers."""

    async def start_detached_container(
        self,
        docker_args: list[str],
        *,
        container_name: str,
    ) -> str: ...

    async def get_published_port(
        self,
        container_name: str,
        container_port: int,
    ) -> int | None: ...

    async def inspect_container(
        self,
        container_name: str,
    ) -> ContainerInspectState: ...

    async def get_container_logs(
        self,
        container_name: str,
        *,
        max_output_bytes: int,
    ) -> ContainerLogsResult: ...

    async def stop_and_remove_container(
        self,
        container_name: str,
        *,
        grace_seconds: int = 3,
    ) -> None: ...


async def _read_stream_bounded(
    stream: asyncio.StreamReader | None,
    max_bytes: int,
) -> tuple[str, bool]:
    """Read stream up to max_bytes while draining excess output to avoid pipe deadlock."""
    if stream is None:
        return "", False

    chunks: list[bytes] = []
    collected = 0
    truncated = False

    while True:
        data = await stream.read(8192)
        if not data:
            break
        remaining = max_bytes - collected
        if remaining > 0:
            take = data[:remaining]
            chunks.append(take)
            collected += len(take)
            if len(data) > remaining:
                truncated = True
        else:
            truncated = True

    text = b"".join(chunks).decode("utf-8", errors="replace")
    if truncated:
        text = f"{text}\n...[output truncated at {max_bytes} bytes]"
    return text, truncated


PYTEST_REPORT_MARKER = "__CODEPILOT_PYTEST_REPORT__="

_STRUCTURED_PYTEST_SCRIPT = (
    "import json, os, pathlib, sys, xml.etree.ElementTree as ET, pytest; "
    "junit = pathlib.Path('/tmp/codepilot_junit.xml'); "
    "junit.unlink(missing_ok=True); "
    "extra_args = ['--ignore=/workspace/.codepilot_deps'] if os.path.isdir('/workspace/.codepilot_deps') else []; "
    "rc = int(pytest.main(['-v', '--tb=short', '-o', 'cache_dir=/tmp/pytest_cache', *extra_args, f'--junitxml={junit}', *sys.argv[1:]])); "
    "suites = []; "
    "cases = []; "
    "\nif junit.exists():\n"
    "    try:\n"
    "        root = ET.fromstring(junit.read_text(encoding='utf-8', errors='replace'))\n"
    "        suite_elems = [root] if root.tag == 'testsuite' else list(root.findall('.//testsuite'))\n"
    "        for s in suite_elems:\n"
    "            suites.append({'tests': int(s.attrib.get('tests', 0)), 'failures': int(s.attrib.get('failures', 0)), 'errors': int(s.attrib.get('errors', 0)), 'skipped': int(s.attrib.get('skipped', 0))})\n"
    "        for tc in root.findall('.//testcase'):\n"
    "            status = 'passed'\n"
    "            message = ''\n"
    "            for tag, mapped in (('failure', 'failed'), ('error', 'error'), ('skipped', 'skipped')):\n"
    "                el = tc.find(tag)\n"
    "                if el is not None:\n"
    "                    status = mapped\n"
    "                    message = (el.attrib.get('message') or (el.text or '').strip())[:500]\n"
    "                    break\n"
    "            cases.append({'classname': tc.attrib.get('classname', ''), 'name': tc.attrib.get('name', ''), 'status': status, 'duration': tc.attrib.get('time', '0'), 'message': message})\n"
    "    except Exception as exc:\n"
    "        suites.append({'parse_error': str(exc)})\n"
    f"print('\\n{PYTEST_REPORT_MARKER}' + json.dumps({{'exit_code': rc, 'xml_present': junit.exists(), 'suites': suites, 'cases': cases}}, separators=(',', ':')), flush=True); "
    "sys.exit(rc)"
)

_WEB_RUNNER_SCRIPT = (
    "import os, runpy, sys; "
    "target_port = int(sys.argv[1]); "
    "entrypoint = sys.argv[2]; "
    "sys.argv = [entrypoint, *sys.argv[3:]]; "
    "entry_dir = os.path.dirname(os.path.abspath(entrypoint)) or '/workspace'; "
    "sys.path.insert(0, entry_dir) if entry_dir not in sys.path else None; "
    "\ntry:\n"
    "    import flask\n"
    "    _orig_flask_run = flask.Flask.run\n"
    "    def _codepilot_flask_run(self, host=None, port=None, debug=None, load_dotenv=True, **options):\n"
    "        if host in (None, '', '127.0.0.1', 'localhost', '::1'):\n"
    "            host = '0.0.0.0'\n"
    "        options['use_reloader'] = False\n"
    "        return _orig_flask_run(self, host=host, port=target_port, debug=debug, load_dotenv=load_dotenv, **options)\n"
    "    flask.Flask.run = _codepilot_flask_run\n"
    "except Exception:\n"
    "    pass\n"
    "\ntry:\n"
    "    import werkzeug.serving as _ws\n"
    "    _orig_run_simple = _ws.run_simple\n"
    "    def _codepilot_run_simple(hostname, port, application, *args, **kwargs):\n"
    "        if hostname in (None, '', '127.0.0.1', 'localhost', '::1'):\n"
    "            hostname = '0.0.0.0'\n"
    "        kwargs['use_reloader'] = False\n"
    "        return _orig_run_simple(hostname, target_port, application, *args, **kwargs)\n"
    "    _ws.run_simple = _codepilot_run_simple\n"
    "except Exception:\n"
    "    pass\n"
    "runpy.run_path(entrypoint, run_name='__main__')"
)


class AsyncDockerSubprocessRunner:
    """Executes hardened `docker run` commands via asyncio subprocesses."""

    def __init__(self, docker_bin: str = "docker") -> None:
        self._docker_bin = docker_bin

    async def _force_remove_container(self, container_name: str) -> None:
        try:
            cleanup = await asyncio.create_subprocess_exec(
                self._docker_bin,
                "rm",
                "-f",
                container_name,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            await asyncio.wait_for(cleanup.wait(), timeout=5.0)
        except Exception:
            pass

    async def _cleanup_process_and_container(
        self,
        proc: asyncio.subprocess.Process,
        container_name: str,
        *,
        stream_tasks: tuple[asyncio.Task[tuple[str, bool]], ...] = (),
    ) -> None:
        if proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
        await self._force_remove_container(container_name)
        if proc.returncode is None:
            try:
                await asyncio.wait_for(proc.wait(), timeout=2.0)
            except Exception:
                pass
        for task in stream_tasks:
            if not task.done():
                task.cancel()
        if stream_tasks:
            try:
                await asyncio.wait_for(
                    asyncio.gather(*stream_tasks, return_exceptions=True),
                    timeout=1.0,
                )
            except Exception:
                pass

    async def _await_retained_cleanup(self, coro: Coroutine[Any, Any, None]) -> None:
        """Retain and await cleanup task via asyncio.shield even under repeated cancellation."""
        cleanup_task = asyncio.create_task(coro)
        while not cleanup_task.done():
            try:
                await asyncio.shield(cleanup_task)
            except asyncio.CancelledError:
                pass
        await cleanup_task

    async def run_container(
        self,
        docker_args: list[str],
        *,
        container_name: str,
        timeout_seconds: int,
        max_output_bytes: int,
        stdin_data: str | None = None,
    ) -> RawContainerResult:
        started = time.monotonic()
        try:
            proc = await asyncio.create_subprocess_exec(
                *docker_args,
                stdin=asyncio.subprocess.PIPE if stdin_data is not None else asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except FileNotFoundError as exc:
            raise SandboxUnavailableError(
                f"Docker CLI '{self._docker_bin}' is not installed or not on PATH."
            ) from exc

        if stdin_data is not None and proc.stdin is not None:
            try:
                proc.stdin.write(stdin_data.encode("utf-8"))
                await proc.stdin.drain()
            except (BrokenPipeError, ConnectionResetError):
                pass
            finally:
                try:
                    proc.stdin.close()
                except Exception:
                    pass

        stdout_task = asyncio.create_task(_read_stream_bounded(proc.stdout, max_output_bytes))
        stderr_task = asyncio.create_task(_read_stream_bounded(proc.stderr, max_output_bytes))

        timed_out = False
        exit_code: int | None = None
        cleanup_done = False

        try:
            try:
                exit_code = await asyncio.wait_for(proc.wait(), timeout=float(timeout_seconds))
                cleanup_done = True
            except asyncio.TimeoutError:
                timed_out = True
                exit_code = None
                await self._await_retained_cleanup(
                    self._cleanup_process_and_container(proc, container_name)
                )
                cleanup_done = True
        except BaseException:
            if not cleanup_done:
                await self._await_retained_cleanup(
                    self._cleanup_process_and_container(
                        proc,
                        container_name,
                        stream_tasks=(stdout_task, stderr_task),
                    )
                )
                cleanup_done = True
            raise

        stdout_text, stdout_truncated = await self._gather_stream(stdout_task)
        stderr_text, stderr_truncated = await self._gather_stream(stderr_task)
        duration_ms = int((time.monotonic() - started) * 1000)

        if timed_out:
            timeout_note = f"Execution timed out after {timeout_seconds}s."
            stderr_text = f"{stderr_text}\n{timeout_note}".strip() if stderr_text else timeout_note
        elif exit_code == 125:
            detail = stderr_text.strip() or "Docker daemon rejected or could not start container."
            raise SandboxUnavailableError(f"Docker sandbox unavailable: {detail}")

        return RawContainerResult(
            exit_code=exit_code,
            stdout=stdout_text,
            stderr=stderr_text,
            timed_out=timed_out,
            duration_ms=duration_ms,
            stdout_truncated=stdout_truncated,
            stderr_truncated=stderr_truncated,
        )

    @staticmethod
    async def _gather_stream(task: asyncio.Task[tuple[str, bool]]) -> tuple[str, bool]:
        try:
            return await asyncio.wait_for(task, timeout=1.0)
        except asyncio.TimeoutError:
            task.cancel()
            return "", False

    async def start_detached_container(
        self,
        docker_args: list[str],
        *,
        container_name: str,
    ) -> str:
        """Start a detached container (`docker run -d ...`) and return its container ID."""
        try:
            proc = await asyncio.create_subprocess_exec(
                *docker_args,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except FileNotFoundError as exc:
            raise SandboxUnavailableError(
                f"Docker CLI '{self._docker_bin}' is not installed or not on PATH."
            ) from exc

        stdout_task = asyncio.create_task(_read_stream_bounded(proc.stdout, 16384))
        stderr_task = asyncio.create_task(_read_stream_bounded(proc.stderr, 16384))
        try:
            exit_code = await asyncio.wait_for(proc.wait(), timeout=15.0)
        except asyncio.TimeoutError as exc:
            await self._await_retained_cleanup(
                self._cleanup_process_and_container(
                    proc,
                    container_name,
                    stream_tasks=(stdout_task, stderr_task),
                )
            )
            raise SandboxUnavailableError(
                "Docker daemon timed out while starting web sandbox container."
            ) from exc
        except BaseException:
            await self._await_retained_cleanup(
                self._cleanup_process_and_container(
                    proc,
                    container_name,
                    stream_tasks=(stdout_task, stderr_task),
                )
            )
            raise

        stdout_text, _ = await self._gather_stream(stdout_task)
        stderr_text, _ = await self._gather_stream(stderr_task)
        if exit_code != 0:
            await self._force_remove_container(container_name)
            detail = stderr_text.strip() or stdout_text.strip() or f"docker run -d exited with code {exit_code}."
            raise SandboxUnavailableError(f"Docker sandbox unavailable: {detail}")

        container_id = stdout_text.strip().splitlines()[-1].strip() if stdout_text.strip() else container_name
        return container_id

    async def get_published_port(
        self,
        container_name: str,
        container_port: int,
    ) -> int | None:
        """Return the host port mapped to container_port via `docker port`."""
        try:
            proc = await asyncio.create_subprocess_exec(
                self._docker_bin,
                "port",
                container_name,
                str(container_port),
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except FileNotFoundError as exc:
            raise SandboxUnavailableError(
                f"Docker CLI '{self._docker_bin}' is not installed or not on PATH."
            ) from exc

        stdout_b, _ = await asyncio.wait_for(proc.communicate(), timeout=5.0)
        if proc.returncode != 0:
            return None
        output = stdout_b.decode("utf-8", errors="replace")
        for line in output.splitlines():
            match = re.search(r":(\d+)\s*$", line.strip())
            if match:
                return int(match.group(1))
        return None

    async def inspect_container(self, container_name: str) -> ContainerInspectState:
        """Inspect a container's running state and exit code via `docker inspect`."""
        try:
            proc = await asyncio.create_subprocess_exec(
                self._docker_bin,
                "inspect",
                "--format",
                "{{.State.Running}}|{{.State.ExitCode}}|{{.State.Error}}",
                container_name,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except FileNotFoundError as exc:
            raise SandboxUnavailableError(
                f"Docker CLI '{self._docker_bin}' is not installed or not on PATH."
            ) from exc

        stdout_b, _ = await asyncio.wait_for(proc.communicate(), timeout=5.0)
        if proc.returncode != 0:
            return ContainerInspectState(exists=False, running=False, exit_code=None)
        raw = stdout_b.decode("utf-8", errors="replace").strip()
        parts = raw.split("|", 2)
        if len(parts) < 2:
            return ContainerInspectState(exists=True, running=False, exit_code=None)
        running = parts[0].strip().lower() == "true"
        try:
            exit_code: int | None = int(parts[1].strip())
        except ValueError:
            exit_code = None
        err = parts[2].strip() if len(parts) > 2 else ""
        return ContainerInspectState(exists=True, running=running, exit_code=exit_code, error=err)

    async def get_container_logs(
        self,
        container_name: str,
        *,
        max_output_bytes: int,
    ) -> ContainerLogsResult:
        """Capture bounded stdout/stderr from a container via `docker logs`."""
        try:
            proc = await asyncio.create_subprocess_exec(
                self._docker_bin,
                "logs",
                container_name,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except FileNotFoundError as exc:
            raise SandboxUnavailableError(
                f"Docker CLI '{self._docker_bin}' is not installed or not on PATH."
            ) from exc

        stdout_task = asyncio.create_task(_read_stream_bounded(proc.stdout, max_output_bytes))
        stderr_task = asyncio.create_task(_read_stream_bounded(proc.stderr, max_output_bytes))
        try:
            await asyncio.wait_for(proc.wait(), timeout=5.0)
        except asyncio.TimeoutError:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
        stdout_text, stdout_truncated = await self._gather_stream(stdout_task)
        stderr_text, stderr_truncated = await self._gather_stream(stderr_task)
        return ContainerLogsResult(
            stdout=stdout_text,
            stderr=stderr_text,
            stdout_truncated=stdout_truncated,
            stderr_truncated=stderr_truncated,
        )

    async def stop_and_remove_container(
        self,
        container_name: str,
        *,
        grace_seconds: int = 3,
    ) -> None:
        """Gracefully stop and remove a managed web container."""
        try:
            stop_proc = await asyncio.create_subprocess_exec(
                self._docker_bin,
                "stop",
                "-t",
                str(max(1, grace_seconds)),
                container_name,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            await asyncio.wait_for(stop_proc.wait(), timeout=float(grace_seconds + 5))
        except Exception:
            pass
        await self._force_remove_container(container_name)


def parse_requirements_txt(content: str) -> list[str]:
    """Parse and validate non-comment requirement entries from requirements.txt."""
    if "\x00" in content:
        raise SandboxValidationError("requirements.txt cannot contain null bytes.")

    requirements: list[str] = []
    for raw_line in content.splitlines():
        if any(ord(ch) < 32 and ch not in {"\t"} for ch in raw_line):
            raise SandboxValidationError("requirements.txt contains invalid control characters.")
        stripped = re.split(r"\s+#", raw_line, maxsplit=1)[0].strip()
        if not stripped or stripped.startswith("#"):
            continue
        if _DISALLOWED_PIP_OPTION_PATTERN.search(stripped):
            raise SandboxValidationError(
                f"Disallowed pip option or path in requirements.txt: '{stripped}'"
            )
        requirements.append(stripped)
    return requirements


def compute_requirements_signature(requirements: Sequence[str], runtime: str) -> str:
    """Compute a deterministic cache key for a parsed list of requirements and runtime."""
    payload = json.dumps(
        {"runtime": runtime, "requirements": list(requirements)},
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _assert_safe_deps_docker_command(
    cmd: list[str],
    workspace_dir: Path,
    python_image: str,
) -> None:
    """Verify container hardening for the controlled dependency installation step."""
    joined = " ".join(cmd)
    if "--privileged" in cmd:
        raise SandboxValidationError("Privileged containers are strictly forbidden.")
    if "docker.sock" in joined or "docker_engine" in joined:
        raise SandboxValidationError("Exposing the Docker socket to containers is forbidden.")
    if "--network=host" in cmd:
        raise SandboxValidationError("Host networking is forbidden even during dependency install.")

    required_flags = {
        "--network=bridge",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges:true",
        "--read-only",
        "--rm",
    }
    missing = required_flags - set(cmd)
    if missing:
        raise SandboxValidationError(
            f"Missing required dependency install sandbox flags: {sorted(missing)}"
        )

    mount_values = [cmd[idx + 1] for idx, token in enumerate(cmd[:-1]) if token == "--mount"]
    expected_mount = f"type=bind,src={workspace_dir},dst=/workspace"
    if mount_values != [expected_mount]:
        raise SandboxValidationError("Container must mount only the target project workspace.")
    if any(token in {"-v", "--volume"} for token in cmd):
        raise SandboxValidationError("Unexpected volume flag in dependency install command.")

    if python_image not in cmd:
        raise SandboxValidationError("Expected sandbox image missing from dependency install command.")
    img_idx = cmd.index(python_image)
    inner = cmd[img_idx + 1 :]
    expected_prefix = [
        "python3",
        "-m",
        "pip",
        "install",
        "--no-cache-dir",
        "--disable-pip-version-check",
        f"--target=/workspace/{DEPS_DIR_NAME}",
        "-r",
        "/workspace/requirements.txt",
    ]
    if inner != expected_prefix:
        raise SandboxValidationError("Dependency install container may only run fixed pip install command.")


def _assert_safe_docker_command(cmd: list[str], workspace_dir: Path) -> None:
    """Defense-in-depth verification of container isolation flags before execution."""
    joined = " ".join(cmd)
    if "--privileged" in cmd:
        raise SandboxValidationError("Privileged containers are strictly forbidden.")
    if "docker.sock" in joined or "docker_engine" in joined:
        raise SandboxValidationError("Exposing the Docker socket to containers is forbidden.")

    required_flags = {
        "--network=none",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges:true",
        "--read-only",
        "--rm",
    }
    missing = required_flags - set(cmd)
    if missing:
        raise SandboxValidationError(f"Missing required sandbox security flags: {sorted(missing)}")

    mount_values = [cmd[idx + 1] for idx, token in enumerate(cmd[:-1]) if token == "--mount"]
    expected_mount = f"type=bind,src={workspace_dir},dst=/workspace"
    if mount_values != [expected_mount]:
        raise SandboxValidationError("Container must mount only the target project workspace.")
    if any(token in {"-v", "--volume"} for token in cmd):
        raise SandboxValidationError("Unexpected volume flag in sandbox command.")


def _assert_safe_web_docker_command(cmd: list[str], workspace_dir: Path) -> None:
    """Defense-in-depth verification of isolation and localhost-only port binding for web containers."""
    joined = " ".join(cmd)
    if "--privileged" in cmd:
        raise SandboxValidationError("Privileged containers are strictly forbidden.")
    if "docker.sock" in joined or "docker_engine" in joined:
        raise SandboxValidationError("Exposing the Docker socket to containers is forbidden.")
    if "--network=host" in cmd:
        raise SandboxValidationError("Host networking is forbidden for web sandbox containers.")

    required_flags = {
        "-d",
        "--init",
        "--network=bridge",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges:true",
        "--read-only",
    }
    missing = required_flags - set(cmd)
    if missing:
        raise SandboxValidationError(f"Missing required web sandbox security flags: {sorted(missing)}")

    port_values = [cmd[idx + 1] for idx, token in enumerate(cmd[:-1]) if token == "-p"]
    if len(port_values) != 1 or not port_values[0].startswith("127.0.0.1:"):
        raise SandboxValidationError("Web sandbox container must publish exactly one 127.0.0.1 loopback port.")

    mount_values = [cmd[idx + 1] for idx, token in enumerate(cmd[:-1]) if token == "--mount"]
    expected_mount = f"type=bind,src={workspace_dir},dst=/workspace"
    if mount_values != [expected_mount]:
        raise SandboxValidationError("Container must mount only the target project workspace.")
    if any(token in {"-v", "--volume"} for token in cmd):
        raise SandboxValidationError("Unexpected volume flag in web sandbox command.")


class DockerSandboxExecutor:
    """Runs Python 3.11 code and pytest suites inside hardened, ephemeral Docker containers."""

    def __init__(
        self,
        workspace_manager: WorkspaceManager,
        config: SandboxConfig,
        *,
        runner: DockerRunner | None = None,
    ) -> None:
        self._workspace_manager = workspace_manager
        self._config = config
        self._runner = runner or AsyncDockerSubprocessRunner(docker_bin=config.docker_bin)

    @classmethod
    def from_settings(
        cls,
        settings: Settings,
        workspace_manager: WorkspaceManager,
        *,
        runner: DockerRunner | None = None,
    ) -> DockerSandboxExecutor:
        return cls(
            workspace_manager=workspace_manager,
            config=SandboxConfig.from_settings(settings),
            runner=runner,
        )

    def _resolve_timeout(self, timeout_seconds: int | None) -> int:
        timeout = (
            self._config.default_timeout_seconds
            if timeout_seconds is None
            else timeout_seconds
        )
        if timeout < 1 or timeout > self._config.max_timeout_seconds:
            raise SandboxValidationError(
                f"timeout_seconds must be between 1 and {self._config.max_timeout_seconds}."
            )
        return timeout

    def _resolve_module_name(self, project_id: str, raw_entrypoint: str) -> str:
        candidate = raw_entrypoint.strip()
        if candidate.endswith(".py") or "/" in candidate:
            resolved, normalized = self._workspace_manager.resolve_file_path(project_id, candidate)
            if not resolved.exists() or not resolved.is_file():
                raise WorkspaceFileNotFoundError(
                    f"Module file '{normalized}' not found in workspace."
                )
            if normalized.endswith("/__init__.py") or normalized == "__init__.py":
                raise SandboxValidationError("Cannot execute package __init__.py directly as module.")
            module_name = normalized[:-3].replace("/", ".") if normalized.endswith(".py") else normalized.replace("/", ".")
            if module_name.endswith(".__main__"):
                module_name = module_name[: -len(".__main__")]
        else:
            module_name = candidate

        if not _MODULE_NAME_PATTERN.match(module_name):
            raise SandboxValidationError(f"Invalid Python module name '{raw_entrypoint}'.")

        rel_py = f"{module_name.replace('.', '/')}.py"
        rel_pkg_main = f"{module_name.replace('.', '/')}/__main__.py"
        resolved_py, _ = self._workspace_manager.resolve_file_path(project_id, rel_py)
        resolved_pkg, _ = self._workspace_manager.resolve_file_path(project_id, rel_pkg_main)
        if not (resolved_py.exists() and resolved_py.is_file()) and not (
            resolved_pkg.exists() and resolved_pkg.is_file()
        ):
            raise WorkspaceFileNotFoundError(
                f"Module '{module_name}' not found in workspace."
            )
        return module_name

    def _build_inner_command(
        self,
        *,
        project_id: str,
        runtime: str,
        execution_type: ExecutionType,
        entrypoint: str | None,
        args: list[str],
        execution_mode: ExecutionMode = "script",
        structured_pytest: bool = False,
    ) -> tuple[list[str], list[str]]:
        if runtime != "python-3.11":
            raise SandboxValidationError(f"Unsupported sandbox runtime '{runtime}'.")

        try:
            validated_args = validate_argv_list(args)
        except ValueError as exc:
            raise SandboxValidationError(str(exc)) from exc

        if execution_type == ExecutionType.APP_RUN:
            if entrypoint and entrypoint.strip():
                target = entrypoint.strip()
            else:
                target = "main.py"
                for candidate in ("main.py", "app.py", "server.py"):
                    cand_path, _ = self._workspace_manager.resolve_file_path(
                        project_id, candidate
                    )
                    if cand_path.exists() and cand_path.is_file():
                        target = candidate
                        break
            if execution_mode == "module":
                module_name = self._resolve_module_name(project_id, target)
                cmd = ["python3", "-m", module_name, *validated_args]
                return cmd, cmd
            if execution_mode not in {"script", "cli"}:
                raise SandboxValidationError(f"Unsupported execution mode '{execution_mode}'.")

            resolved, normalized = self._workspace_manager.resolve_file_path(project_id, target)
            if not resolved.exists() or not resolved.is_file():
                raise WorkspaceFileNotFoundError(
                    f"Entrypoint '{normalized}' not found in workspace."
                )
            cmd = ["python3", "-u", normalized, *validated_args]
            return cmd, cmd

        if execution_type == ExecutionType.PYTEST:
            target_args: list[str] = []
            if entrypoint:
                resolved, normalized = self._workspace_manager.resolve_file_path(
                    project_id, entrypoint
                )
                if not resolved.exists():
                    raise WorkspaceFileNotFoundError(
                        f"Test target '{normalized}' not found in workspace."
                    )
                target_args.append(normalized)
            target_args.extend(validated_args)
            if structured_pytest:
                display_cmd = [
                    "python3",
                    "-m",
                    "pytest",
                    "-v",
                    "--tb=short",
                    "-o",
                    "cache_dir=/tmp/pytest_cache",
                    *target_args,
                ]
                inner_cmd = ["python3", "-c", _STRUCTURED_PYTEST_SCRIPT, *target_args]
                return inner_cmd, display_cmd

            cmd = [
                "python3",
                "-m",
                "pytest",
                "-o",
                "cache_dir=/tmp/pytest_cache",
                *target_args,
            ]
            return cmd, cmd

        raise SandboxValidationError(f"Unsupported execution type '{execution_type}'.")

    def build_deps_install_docker_command(
        self,
        *,
        workspace_dir: Path,
        container_name: str,
    ) -> list[str]:
        workspace_str = str(workspace_dir.resolve())
        if "," in workspace_str:
            raise InvalidWorkspacePathError(
                "Workspace directory path cannot contain ',' characters for Docker bind mount."
            )

        cmd = [
            self._config.docker_bin,
            "run",
            "--rm",
            "--init",
            "--name",
            container_name,
            "--network=bridge",
            f"--cpus={self._config.cpu_limit}",
            f"--memory={self._config.deps_memory_limit_mb}m",
            f"--memory-swap={self._config.deps_memory_limit_mb}m",
            f"--pids-limit={self._config.pids_limit}",
            f"--user={self._config.sandbox_user}",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges:true",
            "--read-only",
            f"--tmpfs=/tmp:rw,noexec,nosuid,nodev,size={self._config.deps_tmpfs_size_mb}m",
            "--mount",
            f"type=bind,src={workspace_str},dst=/workspace",
            "-w",
            "/workspace",
            "-e",
            "PYTHONDONTWRITEBYTECODE=1",
            "-e",
            "PYTHONUNBUFFERED=1",
            "-e",
            "HOME=/tmp",
            "-e",
            "TMPDIR=/tmp",
            "-e",
            "PIP_CACHE_DIR=/tmp/pip-cache",
            self._config.python_image,
            "python3",
            "-m",
            "pip",
            "install",
            "--no-cache-dir",
            "--disable-pip-version-check",
            f"--target=/workspace/{DEPS_DIR_NAME}",
            "-r",
            "/workspace/requirements.txt",
        ]
        _assert_safe_deps_docker_command(cmd, workspace_dir.resolve(), self._config.python_image)
        return cmd

    async def ensure_dependencies_installed(
        self,
        *,
        project_id: str,
        runtime: str,
        timeout_seconds: int | None = None,
    ) -> DependencyInstallResult:
        """Inspect requirements.txt and install/cache packages inside isolated Docker when needed."""
        if runtime != "python-3.11":
            raise SandboxValidationError(f"Unsupported sandbox runtime '{runtime}'.")

        workspace_dir = self._workspace_manager.ensure_project_workspace(project_id)
        req_path = workspace_dir / "requirements.txt"
        display_cmd = (
            f"pip install --no-cache-dir --target=/workspace/{DEPS_DIR_NAME} -r requirements.txt"
        )

        if not req_path.exists() or not req_path.is_file():
            return DependencyInstallResult(
                ran=False,
                cached=False,
                success=True,
                command=display_cmd,
                docker_args=(),
                exit_code=0,
                stdout="",
                stderr="",
                timed_out=False,
                duration_ms=0,
            )

        try:
            raw_content = req_path.read_text(encoding="utf-8")
            requirements = parse_requirements_txt(raw_content)
        except (UnicodeDecodeError, OSError, SandboxValidationError) as exc:
            return DependencyInstallResult(
                ran=True,
                cached=False,
                success=False,
                command=display_cmd,
                docker_args=(),
                exit_code=1,
                stdout="",
                stderr=f"Invalid requirements.txt: {exc}",
                timed_out=False,
                duration_ms=0,
            )

        if not requirements:
            return DependencyInstallResult(
                ran=False,
                cached=False,
                success=True,
                command=display_cmd,
                docker_args=(),
                exit_code=0,
                stdout="",
                stderr="",
                timed_out=False,
                duration_ms=0,
            )

        signature = compute_requirements_signature(requirements, runtime)
        deps_dir = workspace_dir / DEPS_DIR_NAME
        state_path = deps_dir / DEPS_STATE_FILENAME

        previous_state: dict[str, Any] | None = None
        if state_path.exists() and state_path.is_file():
            try:
                loaded = json.loads(state_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    previous_state = loaded
            except Exception:
                previous_state = None

        if (
            deps_dir.is_dir()
            and previous_state is not None
            and previous_state.get("sha256") == signature
            and previous_state.get("runtime") == runtime
        ):
            return DependencyInstallResult(
                ran=False,
                cached=True,
                success=True,
                command=display_cmd,
                docker_args=(),
                exit_code=0,
                stdout="",
                stderr="",
                timed_out=False,
                duration_ms=0,
                requirements=tuple(requirements),
            )

        # Rebuild clean dependency target if previously valid dependencies were removed/changed
        if previous_state is not None:
            prev_reqs = set(str(item) for item in (previous_state.get("requirements") or []))
            if not prev_reqs.issubset(set(requirements)):
                shutil.rmtree(deps_dir, ignore_errors=True)
        elif deps_dir.exists() and not state_path.exists():
            shutil.rmtree(deps_dir, ignore_errors=True)

        state_path.unlink(missing_ok=True)
        deps_dir.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(deps_dir, 0o777)
        except OSError:
            pass

        install_timeout = (
            self._config.deps_timeout_seconds if timeout_seconds is None else timeout_seconds
        )
        container_name = f"codepilot-deps-{uuid.uuid4().hex[:12]}"
        docker_cmd = self.build_deps_install_docker_command(
            workspace_dir=workspace_dir,
            container_name=container_name,
        )

        raw = await self._runner.run_container(
            docker_cmd,
            container_name=container_name,
            timeout_seconds=install_timeout,
            max_output_bytes=self._config.max_output_bytes,
        )
        success = raw.exit_code == 0 and not raw.timed_out
        if success:
            state_payload = json.dumps(
                {
                    "sha256": signature,
                    "runtime": runtime,
                    "requirements": requirements,
                },
                indent=2,
            )
            state_path.write_text(state_payload, encoding="utf-8")
            stderr_out = raw.stderr
        else:
            state_path.unlink(missing_ok=True)
            err_detail = raw.stderr.strip() or raw.stdout.strip() or "pip exited with non-zero status."
            if raw.timed_out:
                err_detail = f"Dependency installation timed out after {install_timeout}s.\n{err_detail}".strip()
            stderr_out = f"[Dependency installation failed]\n{err_detail}"

        return DependencyInstallResult(
            ran=True,
            cached=False,
            success=success,
            command=display_cmd,
            docker_args=tuple(docker_cmd),
            exit_code=raw.exit_code if raw.exit_code is not None else (1 if not success else 0),
            stdout=raw.stdout,
            stderr=stderr_out,
            timed_out=raw.timed_out,
            duration_ms=raw.duration_ms,
            requirements=tuple(requirements),
        )

    def build_docker_command(
        self,
        *,
        workspace_dir: Path,
        container_name: str,
        inner_command: list[str],
        env_vars: dict[str, str] | None = None,
        enable_stdin: bool = False,
        inject_deps_env: bool = False,
    ) -> list[str]:
        workspace_str = str(workspace_dir.resolve())
        if "," in workspace_str:
            raise InvalidWorkspacePathError(
                "Workspace directory path cannot contain ',' characters for Docker bind mount."
            )

        try:
            validated_env = validate_env_vars_dict(env_vars or {})
        except ValueError as exc:
            raise SandboxValidationError(str(exc)) from exc

        cmd = [
            self._config.docker_bin,
            "run",
            "--rm",
            "--init",
            "--name",
            container_name,
        ]
        if enable_stdin:
            cmd.append("-i")

        cmd.extend(
            [
                "--network=none",
                f"--cpus={self._config.cpu_limit}",
                f"--memory={self._config.memory_limit_mb}m",
                f"--memory-swap={self._config.memory_limit_mb}m",
                f"--pids-limit={self._config.pids_limit}",
                f"--user={self._config.sandbox_user}",
                "--cap-drop=ALL",
                "--security-opt=no-new-privileges:true",
                "--read-only",
                f"--tmpfs=/tmp:rw,noexec,nosuid,nodev,size={self._config.tmpfs_size_mb}m",
                "--mount",
                f"type=bind,src={workspace_str},dst=/workspace",
                "-w",
                "/workspace",
                "-e",
                "PYTHONDONTWRITEBYTECODE=1",
                "-e",
                "PYTHONUNBUFFERED=1",
                "-e",
                "HOME=/tmp",
            ]
        )
        for key, value in sorted(validated_env.items()):
            cmd.extend(["-e", f"{key}={value}"])
        if inject_deps_env:
            cmd.extend(
                [
                    "-e",
                    f"PYTHONPATH=/workspace/{DEPS_DIR_NAME}",
                    "-e",
                    f"PATH=/workspace/{DEPS_DIR_NAME}/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
                ]
            )

        cmd.extend([self._config.python_image, *inner_command])
        _assert_safe_docker_command(cmd, workspace_dir.resolve())
        return cmd

    @property
    def config(self) -> SandboxConfig:
        return self._config

    @property
    def runner(self) -> DockerRunner:
        return self._runner

    @property
    def workspace_manager(self) -> WorkspaceManager:
        return self._workspace_manager

    def resolve_web_entrypoint(self, project_id: str, entrypoint: str | None) -> str:
        """Resolve and validate the workspace Python entrypoint for web mode."""
        if entrypoint and entrypoint.strip():
            resolved, normalized = self._workspace_manager.resolve_file_path(
                project_id, entrypoint.strip()
            )
            if not resolved.exists() or not resolved.is_file():
                raise WorkspaceFileNotFoundError(
                    f"Entrypoint '{normalized}' not found in workspace."
                )
            return normalized

        for candidate in ("app.py", "main.py", "server.py"):
            resolved, normalized = self._workspace_manager.resolve_file_path(project_id, candidate)
            if resolved.exists() and resolved.is_file():
                return normalized
        raise WorkspaceFileNotFoundError(
            "No web entrypoint found in workspace (checked app.py, main.py, server.py)."
        )

    def resolve_web_port(self, env_vars: dict[str, str] | None = None) -> int:
        """Resolve and validate the container listening port for web mode."""
        validated_env = validate_env_vars_dict(env_vars or {})
        raw_port = validated_env.get("PORT") or validated_env.get("FLASK_RUN_PORT")
        if raw_port is None:
            return self._config.web_port
        try:
            port = int(raw_port)
        except ValueError as exc:
            raise SandboxValidationError(
                f"Invalid web port '{raw_port}': must be an integer between 1024 and 65535."
            ) from exc
        if port < 1024 or port > 65535:
            raise SandboxValidationError(
                f"Invalid web port {port}: must be between 1024 and 65535."
            )
        return port

    def build_web_inner_command(
        self,
        *,
        project_id: str,
        runtime: str,
        entrypoint: str | None,
        args: list[str] | None = None,
        container_port: int,
    ) -> tuple[list[str], list[str], str]:
        if runtime != "python-3.11":
            raise SandboxValidationError(f"Unsupported sandbox runtime '{runtime}'.")
        try:
            validated_args = validate_argv_list(args or [])
        except ValueError as exc:
            raise SandboxValidationError(str(exc)) from exc

        normalized = self.resolve_web_entrypoint(project_id, entrypoint)
        inner_cmd = [
            "python3",
            "-u",
            "-c",
            _WEB_RUNNER_SCRIPT,
            str(container_port),
            normalized,
            *validated_args,
        ]
        display_cmd = ["python3", "-u", normalized, *validated_args]
        return inner_cmd, display_cmd, normalized

    def build_web_docker_command(
        self,
        *,
        workspace_dir: Path,
        container_name: str,
        inner_command: list[str],
        container_port: int,
        env_vars: dict[str, str] | None = None,
        inject_deps_env: bool = False,
    ) -> list[str]:
        workspace_str = str(workspace_dir.resolve())
        if "," in workspace_str:
            raise InvalidWorkspacePathError(
                "Workspace directory path cannot contain ',' characters for Docker bind mount."
            )

        try:
            validated_env = validate_env_vars_dict(env_vars or {})
        except ValueError as exc:
            raise SandboxValidationError(str(exc)) from exc

        effective_env = {
            "FLASK_RUN_HOST": "0.0.0.0",
            "FLASK_RUN_PORT": str(container_port),
            "HOST": "0.0.0.0",
            "PORT": str(container_port),
            **validated_env,
        }

        cmd = [
            self._config.docker_bin,
            "run",
            "-d",
            "--init",
            "--name",
            container_name,
            "--network=bridge",
            "-p",
            f"127.0.0.1:0:{container_port}",
            f"--cpus={self._config.cpu_limit}",
            f"--memory={self._config.memory_limit_mb}m",
            f"--memory-swap={self._config.memory_limit_mb}m",
            f"--pids-limit={self._config.pids_limit}",
            f"--user={self._config.sandbox_user}",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges:true",
            "--read-only",
            f"--tmpfs=/tmp:rw,noexec,nosuid,nodev,size={self._config.tmpfs_size_mb}m",
            "--mount",
            f"type=bind,src={workspace_str},dst=/workspace",
            "-w",
            "/workspace",
            "-e",
            "PYTHONDONTWRITEBYTECODE=1",
            "-e",
            "PYTHONUNBUFFERED=1",
            "-e",
            "HOME=/tmp",
        ]
        for key, value in sorted(effective_env.items()):
            cmd.extend(["-e", f"{key}={value}"])
        if inject_deps_env:
            cmd.extend(
                [
                    "-e",
                    f"PYTHONPATH=/workspace/{DEPS_DIR_NAME}",
                    "-e",
                    f"PATH=/workspace/{DEPS_DIR_NAME}/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
                ]
            )

        cmd.extend([self._config.python_image, *inner_command])
        _assert_safe_web_docker_command(cmd, workspace_dir.resolve())
        return cmd

    async def execute(
        self,
        *,
        project_id: str,
        runtime: str,
        execution_type: ExecutionType,
        entrypoint: str | None = None,
        args: list[str] | None = None,
        stdin_data: str | None = None,
        env_vars: dict[str, str] | None = None,
        execution_mode: ExecutionMode = "script",
        timeout_seconds: int | None = None,
        structured_pytest: bool = False,
        ensure_dependencies: bool = True,
    ) -> SandboxExecutionResult:
        if execution_mode == "web":
            raise SandboxValidationError(
                "execution_mode='web' must be executed via WebServerManager."
            )
        if stdin_data is not None and "\x00" in stdin_data:
            raise SandboxValidationError("stdin_data cannot contain null bytes.")
        if stdin_data is not None and len(stdin_data) > 65536:
            raise SandboxValidationError("stdin_data exceeds maximum size of 65536 characters.")

        timeout = self._resolve_timeout(timeout_seconds)
        workspace_dir = self._workspace_manager.ensure_project_workspace(project_id)

        if ensure_dependencies:
            deps_result = await self.ensure_dependencies_installed(
                project_id=project_id,
                runtime=runtime,
            )
            if deps_result.ran and not deps_result.success:
                return SandboxExecutionResult(
                    command=deps_result.command,
                    docker_args=deps_result.docker_args,
                    exit_code=deps_result.exit_code,
                    stdout=deps_result.stdout,
                    stderr=deps_result.stderr,
                    timed_out=deps_result.timed_out,
                    duration_ms=deps_result.duration_ms,
                )

        inner_command, display_command_parts = self._build_inner_command(
            project_id=project_id,
            runtime=runtime,
            execution_type=execution_type,
            entrypoint=entrypoint,
            args=args or [],
            execution_mode=execution_mode,
            structured_pytest=structured_pytest,
        )
        inject_deps_env = (workspace_dir / DEPS_DIR_NAME).is_dir()
        container_name = f"codepilot-exec-{uuid.uuid4().hex[:12]}"
        docker_cmd = self.build_docker_command(
            workspace_dir=workspace_dir,
            container_name=container_name,
            inner_command=inner_command,
            env_vars=env_vars,
            enable_stdin=stdin_data is not None,
            inject_deps_env=inject_deps_env,
        )

        if stdin_data is not None:
            raw = await self._runner.run_container(
                docker_cmd,
                container_name=container_name,
                timeout_seconds=timeout,
                max_output_bytes=self._config.max_output_bytes,
                stdin_data=stdin_data,
            )
        else:
            raw = await self._runner.run_container(
                docker_cmd,
                container_name=container_name,
                timeout_seconds=timeout,
                max_output_bytes=self._config.max_output_bytes,
            )
        display_command = shlex.join(display_command_parts)[:512]
        return SandboxExecutionResult(
            command=display_command,
            docker_args=tuple(docker_cmd),
            exit_code=raw.exit_code,
            stdout=raw.stdout,
            stderr=raw.stderr,
            timed_out=raw.timed_out,
            duration_ms=raw.duration_ms,
            stdout_truncated=raw.stdout_truncated,
            stderr_truncated=raw.stderr_truncated,
        )
