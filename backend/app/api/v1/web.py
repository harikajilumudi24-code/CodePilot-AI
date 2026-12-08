from fastapi import APIRouter, Body, Depends, HTTPException, status

from app.api.dependencies import get_execution_service
from app.schemas.execution import (
    WebServerLogsResponse,
    WebServerStartRequest,
    WebServerStatusResponse,
)
from app.services.execution_service import ExecutionService
from app.services.project_service import ProjectNotFoundError
from app.services.sandbox_executor import (
    SandboxUnavailableError,
    SandboxValidationError,
)
from app.services.web_server_manager import ManagedWebServerInfo
from app.services.workspace_manager import (
    InvalidWorkspacePathError,
    WorkspaceFileNotFoundError,
)

router = APIRouter(prefix="/projects/{project_id}/web", tags=["Web Preview"])


def _raise_web_http_error(exc: Exception) -> None:
    if isinstance(exc, (ProjectNotFoundError, WorkspaceFileNotFoundError)):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    if isinstance(exc, (InvalidWorkspacePathError, SandboxValidationError)):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    if isinstance(exc, SandboxUnavailableError):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    raise exc


def _to_status_response(info: ManagedWebServerInfo) -> WebServerStatusResponse:
    return WebServerStatusResponse(
        project_id=info.project_id,
        status=info.status,
        entrypoint=info.entrypoint,
        command=info.command,
        runtime=info.runtime,
        container_name=info.container_name,
        container_id=info.container_id,
        container_port=info.container_port,
        host_port=info.host_port,
        preview_url=info.preview_url,
        exit_code=info.exit_code,
        timed_out=info.timed_out,
        stdout=info.stdout,
        stderr=info.stderr,
        error_message=info.error_message,
        started_at=info.started_at,
        execution_log_id=info.execution_log_id,
    )


@router.post("/start", response_model=WebServerStatusResponse)
async def start_web_server(
    project_id: str,
    payload: WebServerStartRequest = Body(default_factory=WebServerStartRequest),
    service: ExecutionService = Depends(get_execution_service),
) -> WebServerStatusResponse:
    """Start a project's web application in a managed Docker container and wait for readiness."""
    try:
        _, info = await service.start_web_server(project_id, payload)
    except Exception as exc:
        _raise_web_http_error(exc)
    return _to_status_response(info)


@router.post("/stop", response_model=WebServerStatusResponse)
async def stop_web_server(
    project_id: str,
    service: ExecutionService = Depends(get_execution_service),
) -> WebServerStatusResponse:
    """Stop and remove the running web server container for a project."""
    try:
        info = await service.stop_web_server(project_id)
    except Exception as exc:
        _raise_web_http_error(exc)
    return _to_status_response(info)


@router.post("/restart", response_model=WebServerStatusResponse)
async def restart_web_server(
    project_id: str,
    payload: WebServerStartRequest | None = Body(default=None),
    service: ExecutionService = Depends(get_execution_service),
) -> WebServerStatusResponse:
    """Restart a project's managed web server container."""
    try:
        _, info = await service.restart_web_server(project_id, payload)
    except Exception as exc:
        _raise_web_http_error(exc)
    return _to_status_response(info)


@router.get("/status", response_model=WebServerStatusResponse)
async def get_web_server_status(
    project_id: str,
    service: ExecutionService = Depends(get_execution_service),
) -> WebServerStatusResponse:
    """Inspect the current managed web server status and preview URL for a project."""
    try:
        info = await service.get_web_server_status(project_id)
    except Exception as exc:
        _raise_web_http_error(exc)
    return _to_status_response(info)


@router.get("/logs", response_model=WebServerLogsResponse)
async def get_web_server_logs(
    project_id: str,
    service: ExecutionService = Depends(get_execution_service),
) -> WebServerLogsResponse:
    """Fetch bounded stdout/stderr logs for a project's managed web server."""
    try:
        info = await service.get_web_server_logs(project_id)
    except Exception as exc:
        _raise_web_http_error(exc)
    return WebServerLogsResponse(
        project_id=info.project_id,
        status=info.status,
        container_name=info.container_name,
        preview_url=info.preview_url,
        stdout=info.stdout,
        stderr=info.stderr,
        error_message=info.error_message,
    )
