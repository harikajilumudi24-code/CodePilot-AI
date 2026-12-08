from datetime import datetime

from pydantic import BaseModel, Field


class WorkspaceFileCreate(BaseModel):
    path: str = Field(..., min_length=1, max_length=512)
    content: str = Field(default="")
    overwrite: bool = Field(default=False)


class WorkspaceFileUpsert(BaseModel):
    path: str = Field(..., min_length=1, max_length=512)
    content: str = Field(default="")


class WorkspaceFileUpdate(BaseModel):
    path: str = Field(..., min_length=1, max_length=512)
    content: str = Field(default="")


class WorkspaceFileSummary(BaseModel):
    path: str
    size_bytes: int
    sha256: str
    language: str
    is_test: bool
    updated_at: datetime


class WorkspaceFileResponse(WorkspaceFileSummary):
    content: str


class WorkspaceFileListResponse(BaseModel):
    project_id: str
    files: list[WorkspaceFileSummary]
    total: int
