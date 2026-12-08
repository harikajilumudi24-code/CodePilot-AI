from __future__ import annotations

import asyncio
import shlex
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import cast

from app.schemas.execution import WebServerState
from app.services.sandbox_executor import (
    DEPS_DIR_NAME,
    DockerSandboxExecutor,
    SandboxValidationError,
    WebDockerRunner,
)

ReadinessProbe = Callable[[str, int, float], Awaitable[bool]]


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


async def probe_http_readiness(host: str, port: int, request_timeout: float = 1.5) -> bool:
    """Attempt a lightweight HTTP GET / against host:port; return True once an HTTP status line arrives."""
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(host, port),
            timeout=request_timeout,
        )
    except (OSError, asyncio.TimeoutError):
        return False

    try:
        request = f"GET / HTTP/1.1\r\nHost: {host}:{port}\r\nConnection: close\r\n\r\n"
        writer.write(request.encode("ascii"))
        await asyncio.wait_for(writer.drain(), timeout=request_timeout)
        first_chunk = await asyncio.wait_for(reader.read(64), timeout=request_timeout)
        return first_chunk.startswith(b"HTTP/")
    except (OSError, asyncio.TimeoutError):
        return False
    finally:
        try:
            writer.close()
            await writer.wait_closed()
        except Exception:
            pass


@dataclass(frozen=True)
class ManagedWebServerInfo:
    project_id: str
    status: WebServerState
    entrypoint: str | None = None
    command: str | None = None
    runtime: str = "python-3.11"
    container_name: str | None = None
    container_id: str | None = None
    container_port: int | None = None
    host_port: int | None = None
    preview_url: str | None = None
    exit_code: int | None = None
    timed_out: bool = False
    stdout: str = ""
    stderr: str = ""
    error_message: str | None = None
    started_at: datetime | None = None
    execution_log_id: str | None = None


@dataclass(frozen=True)
class WebServerStartResult:
    ready: bool
    info: ManagedWebServerInfo
    command: str
    docker_args: tuple[str, ...]
    exit_code: int | None
    stdout: str
    stderr: str
    timed_out: bool
    duration_ms: int


@dataclass
class _ManagedServerRecord:
    project_id: str
    status: WebServerState = "stopped"
    entrypoint: str | None = None
    command: str | None = None
    runtime: str = "python-3.11"
    container_name: str | None = None
    container_id: str | None = None
    container_port: int | None = None
    host_port: int | None = None
    preview_url: str | None = None
    args: list[str] = field(default_factory=list)
    env_vars: dict[str, str] = field(default_factory=dict)
    startup_timeout_seconds: int | None = None
    exit_code: int | None = None
    timed_out: bool = False
    stdout: str = ""
    stderr: str = ""
    error_message: str | None = None
    started_at: datetime | None = None
    execution_log_id: str | None = None

    def to_info(self) -> ManagedWebServerInfo:
        return ManagedWebServerInfo(
            project_id=self.project_id,
            status=self.status,
            entrypoint=self.entrypoint,
            command=self.command,
            runtime=self.runtime,
            container_name=self.container_name,
            container_id=self.container_id,
            container_port=self.container_port,
            host_port=self.host_port,
            preview_url=self.preview_url,
            exit_code=self.exit_code,
            timed_out=self.timed_out,
            stdout=self.stdout,
            stderr=self.stderr,
            error_message=self.error_message,
            started_at=self.started_at,
            execution_log_id=self.execution_log_id,
        )


class WebServerManager:
    """Manages per-project background Docker web server containers and readiness checks."""

    def __init__(self, *, readiness_probe: ReadinessProbe | None = None) -> None:
        self._readiness_probe: ReadinessProbe = readiness_probe or probe_http_readiness
        self._locks: dict[str, asyncio.Lock] = {}
        self._servers: dict[str, _ManagedServerRecord] = {}
        self._executors: dict[str, DockerSandboxExecutor] = {}

    def _get_lock(self, project_id: str) -> asyncio.Lock:
        lock = self._locks.get(project_id)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[project_id] = lock
        return lock

    @staticmethod
    def _as_web_runner(sandbox_executor: DockerSandboxExecutor) -> WebDockerRunner:
        runner = sandbox_executor.runner
        required = (
            "start_detached_container",
            "get_published_port",
            "inspect_container",
            "get_container_logs",
            "stop_and_remove_container",
        )
        for attr in required:
            if not callable(getattr(runner, attr, None)):
                raise SandboxValidationError(
                    f"Configured Docker runner does not implement '{attr}' for web execution mode."
                )
        return cast(WebDockerRunner, runner)

    @staticmethod
    def _resolve_startup_timeout(
        sandbox_executor: DockerSandboxExecutor,
        timeout_seconds: int | None,
    ) -> int:
        cfg = sandbox_executor.config
        timeout = cfg.web_startup_timeout_seconds if timeout_seconds is None else timeout_seconds
        if timeout < 1 or timeout > cfg.max_timeout_seconds:
            raise SandboxValidationError(
                f"timeout_seconds must be between 1 and {cfg.max_timeout_seconds}."
            )
        return timeout

    async def _stop_locked(
        self,
        project_id: str,
        *,
        sandbox_executor: DockerSandboxExecutor | None = None,
    ) -> ManagedWebServerInfo:
        record = self._servers.get(project_id)
        if record is None:
            return ManagedWebServerInfo(project_id=project_id, status="stopped")

        executor = sandbox_executor or self._executors.get(project_id)
        container_name = record.container_name
        if container_name and executor is not None:
            runner = self._as_web_runner(executor)
            try:
                logs = await runner.get_container_logs(
                    container_name,
                    max_output_bytes=executor.config.max_output_bytes,
                )
                record.stdout = logs.stdout
                record.stderr = logs.stderr
            except Exception:
                pass
            try:
                await runner.stop_and_remove_container(container_name)
            except Exception:
                pass

        record.status = "stopped"
        record.container_name = None
        record.container_id = None
        record.host_port = None
        record.preview_url = None
        record.timed_out = False
        record.error_message = None
        return record.to_info()

    async def start_server(
        self,
        *,
        project_id: str,
        runtime: str,
        sandbox_executor: DockerSandboxExecutor,
        entrypoint: str | None = None,
        args: list[str] | None = None,
        env_vars: dict[str, str] | None = None,
        timeout_seconds: int | None = None,
    ) -> WebServerStartResult:
        """Start a managed web server container and wait until its HTTP endpoint responds."""
        runner = self._as_web_runner(sandbox_executor)
        startup_timeout = self._resolve_startup_timeout(sandbox_executor, timeout_seconds)
        container_port = sandbox_executor.resolve_web_port(env_vars)
        arg_list = list(args or [])
        env_dict = dict(env_vars or {})

        inner_cmd, display_cmd_parts, normalized_entrypoint = (
            sandbox_executor.build_web_inner_command(
                project_id=project_id,
                runtime=runtime,
                entrypoint=entrypoint,
                args=arg_list,
                container_port=container_port,
            )
        )
        display_command = shlex.join(display_cmd_parts)[:512]
        workspace_dir = sandbox_executor.workspace_manager.ensure_project_workspace(project_id)
        inject_deps_env = (workspace_dir / DEPS_DIR_NAME).is_dir()
        container_name = f"codepilot-web-{uuid.uuid4().hex[:12]}"
        docker_cmd = sandbox_executor.build_web_docker_command(
            workspace_dir=workspace_dir,
            container_name=container_name,
            inner_command=inner_cmd,
            container_port=container_port,
            env_vars=env_dict,
            inject_deps_env=inject_deps_env,
        )

        lock = self._get_lock(project_id)
        async with lock:
            await self._stop_locked(project_id, sandbox_executor=sandbox_executor)
            self._executors[project_id] = sandbox_executor

            record = _ManagedServerRecord(
                project_id=project_id,
                status="starting",
                entrypoint=normalized_entrypoint,
                command=display_command,
                runtime=runtime,
                container_name=container_name,
                container_port=container_port,
                args=arg_list,
                env_vars=env_dict,
                startup_timeout_seconds=timeout_seconds,
            )
            self._servers[project_id] = record

            started_mono = time.monotonic()
            container_id = await runner.start_detached_container(
                docker_cmd,
                container_name=container_name,
            )
            record.container_id = container_id

            host_port: int | None = None
            deadline = started_mono + float(startup_timeout)
            poll_interval = sandbox_executor.config.web_readiness_poll_interval_seconds
            max_output_bytes = sandbox_executor.config.max_output_bytes

            try:
                while True:
                    inspect_state = await runner.inspect_container(container_name)
                    if not inspect_state.exists or not inspect_state.running:
                        logs = await runner.get_container_logs(
                            container_name,
                            max_output_bytes=max_output_bytes,
                        )
                        await runner.stop_and_remove_container(container_name)
                        duration_ms = int((time.monotonic() - started_mono) * 1000)

                        if inspect_state.exit_code == 0:
                            note = (
                                f"Web server process exited with code 0 before listening "
                                f"on port {container_port}."
                            )
                            effective_exit = 1
                        else:
                            detail = inspect_state.error.strip()
                            note = detail or (
                                f"Web server failed during startup with exit code "
                                f"{inspect_state.exit_code}."
                            )
                            effective_exit = (
                                inspect_state.exit_code
                                if inspect_state.exit_code is not None
                                else 1
                            )

                        combined_stderr = (
                            f"{logs.stderr}\n{note}".strip() if logs.stderr.strip() else note
                        )
                        record.status = "error"
                        record.container_name = None
                        record.container_id = None
                        record.host_port = None
                        record.preview_url = None
                        record.exit_code = effective_exit
                        record.timed_out = False
                        record.stdout = logs.stdout
                        record.stderr = combined_stderr
                        record.error_message = note

                        return WebServerStartResult(
                            ready=False,
                            info=record.to_info(),
                            command=display_command,
                            docker_args=tuple(docker_cmd),
                            exit_code=effective_exit,
                            stdout=logs.stdout,
                            stderr=combined_stderr,
                            timed_out=False,
                            duration_ms=duration_ms,
                        )

                    if host_port is None:
                        host_port = await runner.get_published_port(
                            container_name, container_port
                        )
                        if host_port is not None:
                            record.host_port = host_port

                    remaining = deadline - time.monotonic()
                    if host_port is not None:
                        probe_timeout = min(1.5, max(0.2, remaining))
                        if await self._readiness_probe("127.0.0.1", host_port, probe_timeout):
                            logs = await runner.get_container_logs(
                                container_name,
                                max_output_bytes=max_output_bytes,
                            )
                            duration_ms = int((time.monotonic() - started_mono) * 1000)
                            preview_url = f"http://127.0.0.1:{host_port}"
                            ready_banner = f"[CodePilot] Web server ready at {preview_url}"
                            stdout_out = (
                                f"{logs.stdout.rstrip()}\n{ready_banner}".strip()
                                if logs.stdout.strip()
                                else ready_banner
                            )

                            record.status = "running"
                            record.host_port = host_port
                            record.preview_url = preview_url
                            record.exit_code = 0
                            record.timed_out = False
                            record.stdout = stdout_out
                            record.stderr = logs.stderr
                            record.error_message = None
                            record.started_at = _utcnow()

                            return WebServerStartResult(
                                ready=True,
                                info=record.to_info(),
                                command=display_command,
                                docker_args=tuple(docker_cmd),
                                exit_code=0,
                                stdout=stdout_out,
                                stderr=logs.stderr,
                                timed_out=False,
                                duration_ms=duration_ms,
                            )

                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        break
                    await asyncio.sleep(min(poll_interval, remaining))

                # Startup/readiness timeout expired while container never served HTTP
                logs = await runner.get_container_logs(
                    container_name,
                    max_output_bytes=max_output_bytes,
                )
                await runner.stop_and_remove_container(container_name)
                duration_ms = int((time.monotonic() - started_mono) * 1000)
                timeout_note = (
                    f"Web server startup timed out after {startup_timeout}s "
                    f"waiting for HTTP readiness on port {container_port}."
                )
                combined_stderr = (
                    f"{logs.stderr}\n{timeout_note}".strip()
                    if logs.stderr.strip()
                    else timeout_note
                )

                record.status = "error"
                record.container_name = None
                record.container_id = None
                record.host_port = None
                record.preview_url = None
                record.exit_code = None
                record.timed_out = True
                record.stdout = logs.stdout
                record.stderr = combined_stderr
                record.error_message = timeout_note

                return WebServerStartResult(
                    ready=False,
                    info=record.to_info(),
                    command=display_command,
                    docker_args=tuple(docker_cmd),
                    exit_code=None,
                    stdout=logs.stdout,
                    stderr=combined_stderr,
                    timed_out=True,
                    duration_ms=duration_ms,
                )
            except BaseException:
                # Ensure no orphaned container remains on cancellation or unexpected error
                cleanup = asyncio.create_task(runner.stop_and_remove_container(container_name))
                while not cleanup.done():
                    try:
                        await asyncio.shield(cleanup)
                    except asyncio.CancelledError:
                        pass
                record.status = "stopped"
                record.container_name = None
                record.container_id = None
                record.host_port = None
                record.preview_url = None
                raise

    async def restart_server(
        self,
        *,
        project_id: str,
        runtime: str,
        sandbox_executor: DockerSandboxExecutor,
        entrypoint: str | None = None,
        args: list[str] | None = None,
        env_vars: dict[str, str] | None = None,
        timeout_seconds: int | None = None,
    ) -> WebServerStartResult:
        """Restart the managed web server using explicit or previously configured settings."""
        previous = self._servers.get(project_id)
        effective_entrypoint = entrypoint if entrypoint is not None else (
            previous.entrypoint if previous is not None else None
        )
        effective_args = (
            args
            if args is not None
            else (list(previous.args) if previous is not None else [])
        )
        effective_env = (
            env_vars
            if env_vars is not None
            else (dict(previous.env_vars) if previous is not None else {})
        )
        effective_timeout = (
            timeout_seconds
            if timeout_seconds is not None
            else (previous.startup_timeout_seconds if previous is not None else None)
        )
        return await self.start_server(
            project_id=project_id,
            runtime=runtime,
            sandbox_executor=sandbox_executor,
            entrypoint=effective_entrypoint,
            args=effective_args,
            env_vars=effective_env,
            timeout_seconds=effective_timeout,
        )

    async def stop_server(
        self,
        project_id: str,
        *,
        sandbox_executor: DockerSandboxExecutor | None = None,
    ) -> ManagedWebServerInfo:
        """Stop and remove the running web server container for a project."""
        lock = self._get_lock(project_id)
        async with lock:
            return await self._stop_locked(project_id, sandbox_executor=sandbox_executor)

    async def get_status(
        self,
        project_id: str,
        *,
        sandbox_executor: DockerSandboxExecutor | None = None,
    ) -> ManagedWebServerInfo:
        """Return live status for a project's web server, reconciling unexpected container exits."""
        lock = self._get_lock(project_id)
        async with lock:
            record = self._servers.get(project_id)
            if record is None:
                return ManagedWebServerInfo(project_id=project_id, status="stopped")

            executor = sandbox_executor or self._executors.get(project_id)
            if record.status == "running" and record.container_name and executor is not None:
                runner = self._as_web_runner(executor)
                try:
                    inspect_state = await runner.inspect_container(record.container_name)
                except Exception:
                    return record.to_info()

                if not inspect_state.exists or not inspect_state.running:
                    try:
                        logs = await runner.get_container_logs(
                            record.container_name,
                            max_output_bytes=executor.config.max_output_bytes,
                        )
                        record.stdout = logs.stdout
                        record.stderr = logs.stderr
                    except Exception:
                        pass
                    try:
                        await runner.stop_and_remove_container(record.container_name)
                    except Exception:
                        pass

                    note = (
                        f"Web server container exited unexpectedly with code "
                        f"{inspect_state.exit_code}."
                    )
                    if record.stderr.strip():
                        record.stderr = f"{record.stderr}\n{note}"
                    else:
                        record.stderr = note
                    record.status = "error"
                    record.container_name = None
                    record.container_id = None
                    record.host_port = None
                    record.preview_url = None
                    record.exit_code = inspect_state.exit_code
                    record.error_message = note

            return record.to_info()

    async def get_logs(
        self,
        project_id: str,
        *,
        sandbox_executor: DockerSandboxExecutor | None = None,
    ) -> ManagedWebServerInfo:
        """Fetch the latest stdout/stderr logs for a project's managed web server."""
        info = await self.get_status(project_id, sandbox_executor=sandbox_executor)
        lock = self._get_lock(project_id)
        async with lock:
            record = self._servers.get(project_id)
            if record is None:
                return info
            executor = sandbox_executor or self._executors.get(project_id)
            if record.status == "running" and record.container_name and executor is not None:
                runner = self._as_web_runner(executor)
                try:
                    logs = await runner.get_container_logs(
                        record.container_name,
                        max_output_bytes=executor.config.max_output_bytes,
                    )
                    record.stdout = logs.stdout
                    record.stderr = logs.stderr
                except Exception:
                    pass
            return record.to_info()

    def record_dependency_failure(
        self,
        *,
        project_id: str,
        runtime: str,
        entrypoint: str | None,
        command: str,
        exit_code: int | None,
        stdout: str,
        stderr: str,
        timed_out: bool,
        execution_log_id: str | None = None,
    ) -> ManagedWebServerInfo:
        record = self._servers.get(project_id) or _ManagedServerRecord(project_id=project_id)
        record.status = "error"
        record.runtime = runtime
        record.entrypoint = entrypoint or record.entrypoint
        record.command = command
        record.container_name = None
        record.container_id = None
        record.host_port = None
        record.preview_url = None
        record.exit_code = exit_code
        record.timed_out = timed_out
        record.stdout = stdout
        record.stderr = stderr
        record.error_message = stderr.strip() or "Dependency installation failed."
        record.execution_log_id = execution_log_id
        self._servers[project_id] = record
        return record.to_info()

    def set_execution_log_id(self, project_id: str, execution_log_id: str) -> None:
        record = self._servers.get(project_id)
        if record is not None:
            record.execution_log_id = execution_log_id

    async def shutdown(self) -> None:
        """Stop and remove all active managed web server containers."""
        project_ids = list(self._servers.keys())
        if not project_ids:
            return
        await asyncio.gather(
            *(self.stop_server(pid) for pid in project_ids),
            return_exceptions=True,
        )
