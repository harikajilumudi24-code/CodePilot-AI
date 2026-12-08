from fastapi import APIRouter, Depends, HTTPException, Query, Response, status

from app.api.dependencies import get_project_service, get_workspace_manager
from app.schemas.workspace import (
    WorkspaceFileCreate,
    WorkspaceFileListResponse,
    WorkspaceFileResponse,
    WorkspaceFileSummary,
    WorkspaceFileUpdate,
    WorkspaceFileUpsert,
)
from app.services.project_service import ProjectNotFoundError, ProjectService
from app.services.workspace_manager import (
    InvalidWorkspacePathError,
    WorkspaceFileData,
    WorkspaceFileExistsError,
    WorkspaceFileMeta,
    WorkspaceFileNotFoundError,
    WorkspaceFileTooLargeError,
    WorkspaceManager,
)

router = APIRouter(prefix="/projects/{project_id}/files", tags=["Workspace Files"])


def _to_summary(meta: WorkspaceFileMeta) -> WorkspaceFileSummary:
    return WorkspaceFileSummary(
        path=meta.path,
        size_bytes=meta.size_bytes,
        sha256=meta.sha256,
        language=meta.language,
        is_test=meta.is_test,
        updated_at=meta.updated_at,
    )


def _to_response(data: WorkspaceFileData) -> WorkspaceFileResponse:
    return WorkspaceFileResponse(
        path=data.path,
        size_bytes=data.size_bytes,
        sha256=data.sha256,
        language=data.language,
        is_test=data.is_test,
        updated_at=data.updated_at,
        content=data.content,
    )


def _raise_workspace_http_error(exc: Exception) -> None:
    if isinstance(exc, ProjectNotFoundError):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    if isinstance(exc, WorkspaceFileNotFoundError):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    if isinstance(exc, WorkspaceFileExistsError):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    if isinstance(exc, WorkspaceFileTooLargeError):
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=str(exc),
        ) from exc
    if isinstance(exc, InvalidWorkspacePathError):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    raise exc


@router.get("", response_model=WorkspaceFileListResponse)
async def list_workspace_files(
    project_id: str,
    project_service: ProjectService = Depends(get_project_service),
    workspace_manager: WorkspaceManager = Depends(get_workspace_manager),
) -> WorkspaceFileListResponse:
    """List all files inside a project's isolated workspace."""
    try:
        await project_service.get_project(project_id)
        files = workspace_manager.list_files(project_id)
    except (ProjectNotFoundError, InvalidWorkspacePathError) as exc:
        _raise_workspace_http_error(exc)

    summaries = [_to_summary(item) for item in files]
    return WorkspaceFileListResponse(
        project_id=project_id,
        files=summaries,
        total=len(summaries),
    )


@router.post("", response_model=WorkspaceFileResponse, status_code=status.HTTP_201_CREATED)
async def create_workspace_file(
    project_id: str,
    payload: WorkspaceFileCreate,
    project_service: ProjectService = Depends(get_project_service),
    workspace_manager: WorkspaceManager = Depends(get_workspace_manager),
) -> WorkspaceFileResponse:
    """Create a new file inside a project's isolated workspace."""
    try:
        await project_service.get_project(project_id)
        created = workspace_manager.create_file(
            project_id,
            payload.path,
            payload.content,
            overwrite=payload.overwrite,
        )
    except Exception as exc:
        _raise_workspace_http_error(exc)
    return _to_response(created)


@router.get("/content", response_model=WorkspaceFileResponse)
async def read_workspace_file(
    project_id: str,
    path: str = Query(..., min_length=1, max_length=512),
    project_service: ProjectService = Depends(get_project_service),
    workspace_manager: WorkspaceManager = Depends(get_workspace_manager),
) -> WorkspaceFileResponse:
    """Read a UTF-8 file from a project's isolated workspace."""
    try:
        await project_service.get_project(project_id)
        data = workspace_manager.read_file(project_id, path)
    except Exception as exc:
        _raise_workspace_http_error(exc)
    return _to_response(data)


@router.put("/content", response_model=WorkspaceFileResponse)
async def upsert_workspace_file(
    project_id: str,
    payload: WorkspaceFileUpsert,
    response: Response,
    project_service: ProjectService = Depends(get_project_service),
    workspace_manager: WorkspaceManager = Depends(get_workspace_manager),
) -> WorkspaceFileResponse:
    """Create or replace a file inside a project's isolated workspace."""
    try:
        await project_service.get_project(project_id)
        data, created = workspace_manager.upsert_file(
            project_id,
            payload.path,
            payload.content,
        )
    except Exception as exc:
        _raise_workspace_http_error(exc)
    response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
    return _to_response(data)


@router.patch("/content", response_model=WorkspaceFileResponse)
async def update_workspace_file(
    project_id: str,
    payload: WorkspaceFileUpdate,
    project_service: ProjectService = Depends(get_project_service),
    workspace_manager: WorkspaceManager = Depends(get_workspace_manager),
) -> WorkspaceFileResponse:
    """Update an existing file inside a project's isolated workspace."""
    try:
        await project_service.get_project(project_id)
        data = workspace_manager.update_file(
            project_id,
            payload.path,
            payload.content,
        )
    except Exception as exc:
        _raise_workspace_http_error(exc)
    return _to_response(data)


@router.delete("/content", status_code=status.HTTP_204_NO_CONTENT)
async def delete_workspace_file(
    project_id: str,
    path: str = Query(..., min_length=1, max_length=512),
    project_service: ProjectService = Depends(get_project_service),
    workspace_manager: WorkspaceManager = Depends(get_workspace_manager),
) -> Response:
    """Delete a file from a project's isolated workspace."""
    try:
        await project_service.get_project(project_id)
        workspace_manager.delete_file(project_id, path)
    except Exception as exc:
        _raise_workspace_http_error(exc)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
