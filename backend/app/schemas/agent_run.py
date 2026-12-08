from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.db.models.agent_run import RunStatus
from app.db.models.project_file import FileCreator
from app.db.models.run_task import TaskStatus
from app.schemas.execution import ExecutionResponse


class AgentRunCreateRequest(BaseModel):
    prompt: str = Field(..., min_length=1, max_length=10000)
    max_debug_iterations: int | None = Field(default=None, ge=1, le=3)

    @field_validator("prompt")
    @classmethod
    def validate_prompt(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Prompt cannot be blank.")
        return stripped


class RunTaskResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    run_id: str
    sequence_order: int
    title: str
    description: str
    target_files: list[str]
    status: TaskStatus
    created_at: datetime
    updated_at: datetime


class ProjectFileSnapshotResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    project_id: str
    run_id: str
    file_path: str
    language: str
    content: str
    sha256: str
    version: int
    is_test: bool
    created_by: FileCreator
    created_at: datetime


class TestResultResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    run_id: str
    execution_log_id: str
    total_tests: int
    passed_tests: int
    failed_tests: int
    skipped_tests: int
    error_tests: int
    cases_json: list[dict[str, Any]]
    created_at: datetime


class AgentRunResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    project_id: str
    prompt: str
    status: RunStatus
    current_stage: str | None
    debug_iterations: int
    max_debug_iterations: int
    plan_json: dict[str, Any] | None
    error_summary: str | None
    token_usage_json: dict[str, Any] | None
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime


class AgentRunCancelResponse(AgentRunResponse):
    cancellation_completed: bool
    message: str


class AgentRunDetailResponse(AgentRunResponse):
    tasks: list[RunTaskResponse]
    files: list[ProjectFileSnapshotResponse]
    execution_logs: list[ExecutionResponse]
    test_results: list[TestResultResponse]


class AgentRunListResponse(BaseModel):
    project_id: str
    items: list[AgentRunResponse]
    total: int
    limit: int
    offset: int
