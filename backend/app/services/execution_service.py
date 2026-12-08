from __future__ import annotations

from dataclasses import replace

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.execution_log import ExecutionLog, ExecutionType
from app.db.repositories.execution_repository import ExecutionRepository
from app.schemas.execution import ExecutionCreateRequest, WebServerStartRequest
from app.services.project_service import ProjectService
from app.services.pytest_parser import ParsedPytestReport, parse_pytest_output
from app.services.sandbox_executor import DockerSandboxExecutor, SandboxValidationError
from app.services.web_server_manager import ManagedWebServerInfo, WebServerManager
from app.services.workspace_manager import WorkspaceManager


class ExecutionNotFoundError(Exception):
    """Raised when a requested execution log ID does not exist for a project."""

    def __init__(self, project_id: str, execution_id: str) -> None:
        self.project_id = project_id
        self.execution_id = execution_id
        super().__init__(
            f"Execution log '{execution_id}' not found for project '{project_id}'."
        )


class ExecutionService:
    """Coordinates isolated sandbox execution and MySQL execution history persistence."""

    def __init__(
        self,
        session: AsyncSession,
        *,
        workspace_manager: WorkspaceManager,
        sandbox_executor: DockerSandboxExecutor,
        web_server_manager: WebServerManager | None = None,
    ) -> None:
        self._project_service = ProjectService(session, workspace_manager=workspace_manager)
        self._execution_repo = ExecutionRepository(session)
        self._sandbox_executor = sandbox_executor
        self._web_server_manager = web_server_manager or WebServerManager()

    async def execute_project_code(
        self,
        project_id: str,
        payload: ExecutionCreateRequest,
        *,
        run_id: str | None = None,
        iteration: int = 0,
    ) -> ExecutionLog:
        record, _ = await self.execute_project_code_with_web_info(
            project_id,
            payload,
            run_id=run_id,
            iteration=iteration,
        )
        return record

    async def execute_project_code_with_web_info(
        self,
        project_id: str,
        payload: ExecutionCreateRequest,
        *,
        run_id: str | None = None,
        iteration: int = 0,
    ) -> tuple[ExecutionLog, ManagedWebServerInfo | None]:
        if payload.execution_mode == "web":
            if payload.execution_type != ExecutionType.APP_RUN:
                raise SandboxValidationError(
                    "execution_mode='web' is only supported for application runs, not pytest."
                )
            record, info = await self.start_web_server(
                project_id,
                WebServerStartRequest(
                    entrypoint=payload.entrypoint,
                    args=payload.args,
                    env_vars=payload.env_vars,
                    timeout_seconds=payload.timeout_seconds,
                ),
                run_id=run_id,
                iteration=iteration,
            )
            return record, info

        record, _ = await self._execute_and_persist(
            project_id,
            payload,
            run_id=run_id,
            iteration=iteration,
            structured_pytest=False,
        )
        return record, None

    async def start_web_server(
        self,
        project_id: str,
        payload: WebServerStartRequest,
        *,
        run_id: str | None = None,
        iteration: int = 0,
    ) -> tuple[ExecutionLog, ManagedWebServerInfo]:
        project = await self._project_service.get_project(project_id)

        # Validate entrypoint and port before running dependency installation
        resolved_entrypoint = self._sandbox_executor.resolve_web_entrypoint(
            project.id, payload.entrypoint
        )
        self._sandbox_executor.resolve_web_port(payload.env_vars)

        deps_result = await self._sandbox_executor.ensure_dependencies_installed(
            project_id=project.id,
            runtime=project.runtime,
        )
        if deps_result.ran:
            deps_record = await self._execution_repo.create(
                project_id=project.id,
                run_id=run_id,
                iteration=iteration,
                execution_type=ExecutionType.APP_RUN,
                runtime=project.runtime,
                command=deps_result.command,
                exit_code=deps_result.exit_code,
                stdout=deps_result.stdout,
                stderr=deps_result.stderr,
                timed_out=deps_result.timed_out,
                duration_ms=deps_result.duration_ms,
            )
            if not deps_result.success:
                failed_info = self._web_server_manager.record_dependency_failure(
                    project_id=project.id,
                    runtime=project.runtime,
                    entrypoint=resolved_entrypoint,
                    command=deps_result.command,
                    exit_code=deps_result.exit_code,
                    stdout=deps_result.stdout,
                    stderr=deps_result.stderr,
                    timed_out=deps_result.timed_out,
                    execution_log_id=deps_record.id,
                )
                return deps_record, failed_info

        start_res = await self._web_server_manager.start_server(
            project_id=project.id,
            runtime=project.runtime,
            sandbox_executor=self._sandbox_executor,
            entrypoint=resolved_entrypoint,
            args=payload.args,
            env_vars=payload.env_vars,
            timeout_seconds=payload.timeout_seconds,
        )
        record = await self._execution_repo.create(
            project_id=project.id,
            run_id=run_id,
            iteration=iteration,
            execution_type=ExecutionType.APP_RUN,
            runtime=project.runtime,
            command=start_res.command,
            exit_code=start_res.exit_code,
            stdout=start_res.stdout,
            stderr=start_res.stderr,
            timed_out=start_res.timed_out,
            duration_ms=start_res.duration_ms,
        )
        self._web_server_manager.set_execution_log_id(project.id, record.id)
        return record, replace(start_res.info, execution_log_id=record.id)

    async def restart_web_server(
        self,
        project_id: str,
        payload: WebServerStartRequest | None = None,
    ) -> tuple[ExecutionLog, ManagedWebServerInfo]:
        project = await self._project_service.get_project(project_id)
        prev = await self._web_server_manager.get_status(
            project.id,
            sandbox_executor=self._sandbox_executor,
        )
        effective_entrypoint = (
            payload.entrypoint
            if payload is not None and payload.entrypoint is not None
            else prev.entrypoint
        )
        resolved_entrypoint = self._sandbox_executor.resolve_web_entrypoint(
            project.id, effective_entrypoint
        )
        if payload is not None and payload.env_vars:
            self._sandbox_executor.resolve_web_port(payload.env_vars)

        deps_result = await self._sandbox_executor.ensure_dependencies_installed(
            project_id=project.id,
            runtime=project.runtime,
        )
        if deps_result.ran:
            deps_record = await self._execution_repo.create(
                project_id=project.id,
                run_id=None,
                iteration=0,
                execution_type=ExecutionType.APP_RUN,
                runtime=project.runtime,
                command=deps_result.command,
                exit_code=deps_result.exit_code,
                stdout=deps_result.stdout,
                stderr=deps_result.stderr,
                timed_out=deps_result.timed_out,
                duration_ms=deps_result.duration_ms,
            )
            if not deps_result.success:
                failed_info = self._web_server_manager.record_dependency_failure(
                    project_id=project.id,
                    runtime=project.runtime,
                    entrypoint=resolved_entrypoint,
                    command=deps_result.command,
                    exit_code=deps_result.exit_code,
                    stdout=deps_result.stdout,
                    stderr=deps_result.stderr,
                    timed_out=deps_result.timed_out,
                    execution_log_id=deps_record.id,
                )
                return deps_record, failed_info

        start_res = await self._web_server_manager.restart_server(
            project_id=project.id,
            runtime=project.runtime,
            sandbox_executor=self._sandbox_executor,
            entrypoint=resolved_entrypoint,
            args=payload.args if payload is not None and payload.args else None,
            env_vars=payload.env_vars if payload is not None and payload.env_vars else None,
            timeout_seconds=payload.timeout_seconds if payload is not None else None,
        )
        record = await self._execution_repo.create(
            project_id=project.id,
            run_id=None,
            iteration=0,
            execution_type=ExecutionType.APP_RUN,
            runtime=project.runtime,
            command=start_res.command,
            exit_code=start_res.exit_code,
            stdout=start_res.stdout,
            stderr=start_res.stderr,
            timed_out=start_res.timed_out,
            duration_ms=start_res.duration_ms,
        )
        self._web_server_manager.set_execution_log_id(project.id, record.id)
        return record, replace(start_res.info, execution_log_id=record.id)

    async def stop_web_server(self, project_id: str) -> ManagedWebServerInfo:
        project = await self._project_service.get_project(project_id)
        return await self._web_server_manager.stop_server(
            project.id,
            sandbox_executor=self._sandbox_executor,
        )

    async def get_web_server_status(self, project_id: str) -> ManagedWebServerInfo:
        project = await self._project_service.get_project(project_id)
        return await self._web_server_manager.get_status(
            project.id,
            sandbox_executor=self._sandbox_executor,
        )

    async def get_web_server_logs(self, project_id: str) -> ManagedWebServerInfo:
        project = await self._project_service.get_project(project_id)
        return await self._web_server_manager.get_logs(
            project.id,
            sandbox_executor=self._sandbox_executor,
        )

    async def execute_project_tests_structured(
        self,
        project_id: str,
        payload: ExecutionCreateRequest,
        *,
        run_id: str | None = None,
        iteration: int = 0,
    ) -> tuple[ExecutionLog, ParsedPytestReport]:
        record, parsed = await self._execute_and_persist(
            project_id,
            payload,
            run_id=run_id,
            iteration=iteration,
            structured_pytest=True,
        )
        assert parsed is not None
        return record, parsed

    async def _execute_and_persist(
        self,
        project_id: str,
        payload: ExecutionCreateRequest,
        *,
        run_id: str | None,
        iteration: int,
        structured_pytest: bool,
    ) -> tuple[ExecutionLog, ParsedPytestReport | None]:
        project = await self._project_service.get_project(project_id)

        deps_result = await self._sandbox_executor.ensure_dependencies_installed(
            project_id=project.id,
            runtime=project.runtime,
        )
        if deps_result.ran:
            deps_record = await self._execution_repo.create(
                project_id=project.id,
                run_id=run_id,
                iteration=iteration,
                execution_type=payload.execution_type,
                runtime=project.runtime,
                command=deps_result.command,
                exit_code=deps_result.exit_code,
                stdout=deps_result.stdout,
                stderr=deps_result.stderr,
                timed_out=deps_result.timed_out,
                duration_ms=deps_result.duration_ms,
            )
            if not deps_result.success:
                if structured_pytest:
                    failed_report = ParsedPytestReport(
                        total_tests=0,
                        passed_tests=0,
                        failed_tests=0,
                        skipped_tests=0,
                        error_tests=1,
                        cases=[],
                        collection_error=True,
                        zero_tests_collected=False,
                        timed_out=deps_result.timed_out,
                        passed_all=False,
                        clean_stdout=deps_result.stdout,
                    )
                    return deps_record, failed_report
                return deps_record, None

        result = await self._sandbox_executor.execute(
            project_id=project.id,
            runtime=project.runtime,
            execution_type=payload.execution_type,
            entrypoint=payload.entrypoint,
            args=payload.args,
            stdin_data=payload.stdin_data,
            env_vars=payload.env_vars,
            execution_mode=payload.execution_mode,
            timeout_seconds=payload.timeout_seconds,
            structured_pytest=structured_pytest,
            ensure_dependencies=False,
        )
        parsed: ParsedPytestReport | None = None
        stdout_to_store = result.stdout
        if structured_pytest:
            parsed = parse_pytest_output(
                stdout=result.stdout,
                stderr=result.stderr,
                exit_code=result.exit_code,
                timed_out=result.timed_out,
            )
            stdout_to_store = parsed.clean_stdout

        record = await self._execution_repo.create(
            project_id=project.id,
            run_id=run_id,
            iteration=iteration,
            execution_type=payload.execution_type,
            runtime=project.runtime,
            command=result.command,
            exit_code=result.exit_code,
            stdout=stdout_to_store,
            stderr=result.stderr,
            timed_out=result.timed_out,
            duration_ms=result.duration_ms,
        )
        return record, parsed

    async def list_executions(
        self,
        project_id: str,
        *,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[ExecutionLog], int]:
        await self._project_service.get_project(project_id)
        return await self._execution_repo.list_by_project(
            project_id,
            limit=limit,
            offset=offset,
        )

    async def get_execution(self, project_id: str, execution_id: str) -> ExecutionLog:
        await self._project_service.get_project(project_id)
        record = await self._execution_repo.get_by_id(project_id, execution_id)
        if record is None:
            raise ExecutionNotFoundError(project_id, execution_id)
        return record
