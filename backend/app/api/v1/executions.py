from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.dependencies import get_execution_service
from app.schemas.execution import (
    ExecutionCreateRequest,
    ExecutionListResponse,
    ExecutionResponse,
)
from app.services.execution_service import ExecutionNotFoundError, ExecutionService
from app.services.project_service import ProjectNotFoundError
from app.services.sandbox_executor import (
    SandboxUnavailableError,
    SandboxValidationError,
)
from app.services.workspace_manager import (
    InvalidWorkspacePathError,
    WorkspaceFileNotFoundError,
)

router = APIRouter(prefix="/projects/{project_id}/executions", tags=["Executions"])


def _raise_execution_http_error(exc: Exception) -> None:
    if isinstance(exc, (ProjectNotFoundError, ExecutionNotFoundError, WorkspaceFileNotFoundError)):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    if isinstance(exc, (InvalidWorkspacePathError, SandboxValidationError)):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    if isinstance(exc, SandboxUnavailableError):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    raise exc


@router.post("", response_model=ExecutionResponse, status_code=status.HTTP_201_CREATED)
async def execute_project_code(
    project_id: str,
    payload: ExecutionCreateRequest,
    service: ExecutionService = Depends(get_execution_service),
) -> ExecutionResponse:
    """Execute project code or pytest inside an isolated Docker sandbox container."""
    try:
        record, web_info = await service.execute_project_code_with_web_info(project_id, payload)
    except Exception as exc:
        _raise_execution_http_error(exc)
    response = ExecutionResponse.model_validate(record)
    if web_info is not None:
        response = response.model_copy(
            update={
                "preview_url": web_info.preview_url,
                "server_status": web_info.status,
            }
        )
    return response


@router.get("", response_model=ExecutionListResponse)
async def list_project_executions(
    project_id: str,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    service: ExecutionService = Depends(get_execution_service),
) -> ExecutionListResponse:
    """List persisted sandbox execution logs for a project."""
    try:
        items, total = await service.list_executions(project_id, limit=limit, offset=offset)
    except Exception as exc:
        _raise_execution_http_error(exc)
    return ExecutionListResponse(
        project_id=project_id,
        items=[ExecutionResponse.model_validate(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{execution_id}", response_model=ExecutionResponse)
async def get_project_execution(
    project_id: str,
    execution_id: str,
    service: ExecutionService = Depends(get_execution_service),
) -> ExecutionResponse:
    """Fetch a single execution log entry for a project."""
    try:
        record = await service.get_execution(project_id, execution_id)
    except Exception as exc:
        _raise_execution_http_error(exc)
    return ExecutionResponse.model_validate(record)
