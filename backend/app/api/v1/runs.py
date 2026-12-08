from fastapi import APIRouter, Depends, HTTPException, Query, Response, status

from app.api.dependencies import get_agent_run_service
from app.schemas.agent_run import (
    AgentRunCancelResponse,
    AgentRunCreateRequest,
    AgentRunDetailResponse,
    AgentRunListResponse,
    AgentRunResponse,
    ProjectFileSnapshotResponse,
    RunTaskResponse,
    TestResultResponse,
)
from app.services.agent_run_service import (
    ActiveRunConflictError,
    AgentRunNotFoundError,
    AgentRunService,
    RunAlreadyTerminalError,
)
from app.services.project_service import ProjectNotFoundError

router = APIRouter(prefix="/projects/{project_id}/runs", tags=["Agent Runs"])


def _raise_run_http_error(exc: Exception) -> None:
    if isinstance(exc, (ProjectNotFoundError, AgentRunNotFoundError)):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    if isinstance(exc, (ActiveRunConflictError, RunAlreadyTerminalError)):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    raise exc


@router.post("", response_model=AgentRunResponse, status_code=status.HTTP_202_ACCEPTED)
async def create_agent_run(
    project_id: str,
    payload: AgentRunCreateRequest,
    service: AgentRunService = Depends(get_agent_run_service),
) -> AgentRunResponse:
    """Queue and start a LangGraph multi-agent run for a project (single active run per project)."""
    try:
        run = await service.create_and_start_run(project_id, payload)
    except Exception as exc:
        _raise_run_http_error(exc)
    return AgentRunResponse.model_validate(run)


@router.get("", response_model=AgentRunListResponse)
async def list_agent_runs(
    project_id: str,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    service: AgentRunService = Depends(get_agent_run_service),
) -> AgentRunListResponse:
    """List agent runs for a project with pagination."""
    try:
        items, total = await service.list_runs(project_id, limit=limit, offset=offset)
    except Exception as exc:
        _raise_run_http_error(exc)
    return AgentRunListResponse(
        project_id=project_id,
        items=[AgentRunResponse.model_validate(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{run_id}", response_model=AgentRunDetailResponse)
async def get_agent_run_detail(
    project_id: str,
    run_id: str,
    service: AgentRunService = Depends(get_agent_run_service),
) -> AgentRunDetailResponse:
    """Fetch complete observability details for a single agent run."""
    try:
        run = await service.get_run_detail(project_id, run_id)
    except Exception as exc:
        _raise_run_http_error(exc)
    return AgentRunDetailResponse.model_validate(run)


@router.post("/{run_id}/cancel", response_model=AgentRunCancelResponse)
async def cancel_agent_run(
    project_id: str,
    run_id: str,
    response: Response,
    service: AgentRunService = Depends(get_agent_run_service),
) -> AgentRunCancelResponse:
    """Cancel an active run and its sandbox execution without falsely reporting completion."""
    try:
        run, completed = await service.cancel_run(project_id, run_id)
    except Exception as exc:
        _raise_run_http_error(exc)

    response.status_code = status.HTTP_200_OK if completed else status.HTTP_202_ACCEPTED
    message = (
        "Run cancelled and sandbox cleaned up."
        if completed
        else "Cancellation requested; sandbox cleanup and persistence are still in progress."
    )
    base = AgentRunResponse.model_validate(run)
    return AgentRunCancelResponse(
        **base.model_dump(),
        cancellation_completed=completed,
        message=message,
    )


@router.get("/{run_id}/tasks", response_model=list[RunTaskResponse])
async def list_agent_run_tasks(
    project_id: str,
    run_id: str,
    service: AgentRunService = Depends(get_agent_run_service),
) -> list[RunTaskResponse]:
    """List ordered Planner tasks for an agent run."""
    try:
        tasks = await service.list_run_tasks(project_id, run_id)
    except Exception as exc:
        _raise_run_http_error(exc)
    return [RunTaskResponse.model_validate(item) for item in tasks]


@router.get("/{run_id}/files", response_model=list[ProjectFileSnapshotResponse])
async def list_agent_run_files(
    project_id: str,
    run_id: str,
    service: AgentRunService = Depends(get_agent_run_service),
) -> list[ProjectFileSnapshotResponse]:
    """List versioned ProjectFile snapshots created during an agent run."""
    try:
        files = await service.list_run_files(project_id, run_id)
    except Exception as exc:
        _raise_run_http_error(exc)
    return [ProjectFileSnapshotResponse.model_validate(item) for item in files]


@router.get("/{run_id}/tests", response_model=list[TestResultResponse])
async def list_agent_run_tests(
    project_id: str,
    run_id: str,
    service: AgentRunService = Depends(get_agent_run_service),
) -> list[TestResultResponse]:
    """List parsed pytest TestResult summaries for an agent run."""
    try:
        results = await service.list_run_tests(project_id, run_id)
    except Exception as exc:
        _raise_run_http_error(exc)
    return [TestResultResponse.model_validate(item) for item in results]
