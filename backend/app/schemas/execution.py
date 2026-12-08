import re
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.db.models.execution_log import ExecutionType

ExecutionMode = Literal["script", "cli", "module", "web"]
WebServerState = Literal["stopped", "starting", "running", "error"]

_ENV_KEY_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
_RESERVED_ENV_KEYS = frozenset(
    {
        "PATH",
        "HOME",
        "PYTHONPATH",
        "PYTHONUNBUFFERED",
        "PYTHONDONTWRITEBYTECODE",
        "LD_PRELOAD",
        "LD_LIBRARY_PATH",
        "DOCKER_HOST",
        "GEMINI_API_KEY",
        "MYSQL_PASSWORD",
        "MYSQL_ROOT_PASSWORD",
        "DATABASE_URL",
    }
)


def validate_argv_list(value: list[str]) -> list[str]:
    """Validate an argv list so no control characters or oversized args are passed."""
    if len(value) > 20:
        raise ValueError("At most 20 CLI arguments are allowed.")
    for arg in value:
        if not isinstance(arg, str):
            raise ValueError("Each CLI argument must be a string.")
        if len(arg) > 256:
            raise ValueError("Each CLI argument must be at most 256 characters.")
        if "\x00" in arg or any(ord(ch) < 32 for ch in arg):
            raise ValueError("CLI arguments contain forbidden control characters.")
    return value


def validate_env_vars_dict(value: dict[str, str]) -> dict[str, str]:
    """Validate user-supplied sandbox environment variables without leaking host secrets."""
    if len(value) > 20:
        raise ValueError("At most 20 environment variables are allowed.")
    cleaned: dict[str, str] = {}
    for raw_key, raw_val in value.items():
        if not isinstance(raw_key, str) or not isinstance(raw_val, str):
            raise ValueError("Environment variable keys and values must be strings.")
        key = raw_key.strip()
        if not _ENV_KEY_PATTERN.match(key):
            raise ValueError(f"Invalid environment variable name '{raw_key}'.")
        if key.upper() in _RESERVED_ENV_KEYS:
            raise ValueError(f"Environment variable '{key}' is reserved and cannot be overridden.")
        if len(raw_val) > 1024 or "\x00" in raw_val:
            raise ValueError(f"Environment variable '{key}' value is invalid or exceeds 1024 chars.")
        cleaned[key] = raw_val
    return cleaned


class ExecutionCreateRequest(BaseModel):
    execution_type: ExecutionType = Field(default=ExecutionType.APP_RUN)
    entrypoint: str | None = Field(default=None, max_length=512)
    args: list[str] = Field(default_factory=list, max_length=20)
    stdin_data: str | None = Field(default=None, max_length=65536)
    env_vars: dict[str, str] = Field(default_factory=dict)
    execution_mode: ExecutionMode = Field(default="script")
    timeout_seconds: int | None = Field(default=None, ge=1, le=300)

    @field_validator("args")
    @classmethod
    def validate_args(cls, value: list[str]) -> list[str]:
        return validate_argv_list(value)

    @field_validator("env_vars")
    @classmethod
    def validate_env_vars(cls, value: dict[str, str]) -> dict[str, str]:
        return validate_env_vars_dict(value)

    @field_validator("stdin_data")
    @classmethod
    def validate_stdin_data(cls, value: str | None) -> str | None:
        if value is not None and "\x00" in value:
            raise ValueError("stdin_data cannot contain null bytes.")
        return value


class ExecutionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    project_id: str
    run_id: str | None
    iteration: int
    execution_type: ExecutionType
    runtime: str
    command: str
    exit_code: int | None
    stdout: str
    stderr: str
    timed_out: bool
    duration_ms: int
    created_at: datetime
    preview_url: str | None = None
    server_status: WebServerState | None = None


class ExecutionListResponse(BaseModel):
    project_id: str
    items: list[ExecutionResponse]
    total: int
    limit: int
    offset: int


class WebServerStartRequest(BaseModel):
    entrypoint: str | None = Field(default=None, max_length=512)
    args: list[str] = Field(default_factory=list, max_length=20)
    env_vars: dict[str, str] = Field(default_factory=dict)
    timeout_seconds: int | None = Field(default=None, ge=1, le=120)

    @field_validator("args")
    @classmethod
    def validate_args(cls, value: list[str]) -> list[str]:
        return validate_argv_list(value)

    @field_validator("env_vars")
    @classmethod
    def validate_env_vars(cls, value: dict[str, str]) -> dict[str, str]:
        return validate_env_vars_dict(value)


class WebServerStatusResponse(BaseModel):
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


class WebServerLogsResponse(BaseModel):
    project_id: str
    status: WebServerState
    container_name: str | None = None
    preview_url: str | None = None
    stdout: str = ""
    stderr: str = ""
    error_message: str | None = None
