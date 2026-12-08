from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.runtime import is_supported_runtime


class ProjectCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=5000)
    runtime: str = Field(default="python-3.11", min_length=1, max_length=64)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Project name cannot be blank")
        return stripped

    @field_validator("runtime")
    @classmethod
    def validate_runtime(cls, value: str) -> str:
        if not is_supported_runtime(value):
            raise ValueError(f"Unsupported runtime '{value}'.")
        return value


class ProjectUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=5000)
    runtime: str | None = Field(default=None, min_length=1, max_length=64)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("Project name cannot be blank")
        return stripped

    @field_validator("runtime")
    @classmethod
    def validate_runtime(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not is_supported_runtime(value):
            raise ValueError(f"Unsupported runtime '{value}'.")
        return value


class ProjectResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    description: str | None
    runtime: str
    created_at: datetime
    updated_at: datetime


class ProjectListResponse(BaseModel):
    items: list[ProjectResponse]
    total: int
    limit: int
    offset: int
