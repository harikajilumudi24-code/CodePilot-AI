from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus

from pydantic import Field, SecretStr, computed_field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def _default_workspace_root() -> str:
    """Resolve default workspace directory at the repository root when available."""
    cwd = Path.cwd()
    if cwd.name == "backend" and (cwd.parent / "backend").is_dir():
        return str((cwd.parent / "workspaces").resolve())
    return str((cwd / "workspaces").resolve())


class Settings(BaseSettings):
    """Application settings loaded from environment variables or .env file."""

    model_config = SettingsConfigDict(
        env_file=("../.env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "CodePilot AI"
    app_env: str = "development"
    app_version: str = "0.1.0"
    api_v1_prefix: str = "/api/v1"

    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:5173"])

    mysql_host: str = "127.0.0.1"
    mysql_port: int = 3306
    mysql_user: str = "codepilot"
    mysql_password: str = "codepilot_pass"
    mysql_database: str = "codepilot"

    # Optional override (e.g., for testing or external managed DSN)
    database_url_override: str | None = Field(default=None, alias="DATABASE_URL")

    default_runtime: str = "python-3.11"
    max_debug_iterations: int = Field(default=3, ge=1, le=10)

    # Gemini API & Agent Orchestration
    gemini_api_key: SecretStr | None = None
    gemini_model: str = "gemini-2.5-flash"
    gemini_temperature: float = Field(default=0.2, ge=0.0, le=2.0)
    gemini_max_retries: int = Field(default=2, ge=0, le=5)
    agent_cancel_wait_seconds: float = Field(default=5.0, ge=0.1, le=30.0)
    agent_shutdown_grace_seconds: float = Field(default=5.0, ge=0.5, le=30.0)

    # Workspace & Docker Sandbox
    workspace_root: str = Field(default_factory=_default_workspace_root)
    workspace_max_file_bytes: int = Field(default=1_048_576, ge=1024, le=10_485_760)
    sandbox_python_image: str = "codepilot-sandbox-python:3.11"
    sandbox_default_timeout_seconds: int = Field(default=15, ge=1, le=120)
    sandbox_max_timeout_seconds: int = Field(default=60, ge=1, le=300)
    sandbox_cpu_limit: float = Field(default=1.0, gt=0.0, le=4.0)
    sandbox_memory_limit_mb: int = Field(default=256, ge=64, le=2048)
    sandbox_pids_limit: int = Field(default=64, ge=16, le=512)
    sandbox_tmpfs_size_mb: int = Field(default=64, ge=16, le=512)
    sandbox_deps_timeout_seconds: int = Field(default=120, ge=5, le=600)
    sandbox_deps_memory_limit_mb: int = Field(default=512, ge=128, le=4096)
    sandbox_deps_tmpfs_size_mb: int = Field(default=256, ge=32, le=1024)
    sandbox_max_output_bytes: int = Field(default=262_144, ge=4096, le=2_097_152)
    sandbox_user: str = "10001:10001"
    sandbox_docker_bin: str = "docker"
    sandbox_web_port: int = Field(default=5000, ge=1024, le=65535)
    sandbox_web_startup_timeout_seconds: int = Field(default=15, ge=1, le=120)
    sandbox_web_readiness_poll_interval_seconds: float = Field(default=0.2, ge=0.05, le=2.0)

    @field_validator("workspace_root", mode="before")
    @classmethod
    def resolve_workspace_root(cls, value: Any) -> str:
        if value is None or (isinstance(value, str) and not value.strip()):
            return _default_workspace_root()
        raw = Path(str(value).strip())
        if not raw.is_absolute():
            cwd = Path.cwd()
            base = cwd.parent if (cwd.name == "backend" and (cwd.parent / "backend").is_dir()) else cwd
            return str((base / raw).resolve())
        return str(raw.resolve())

    @field_validator("cors_origins", mode="before")
    @classmethod
    def parse_cors_origins(cls, value: Any) -> list[str]:
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                return []
            if stripped.startswith("["):
                import json

                return [str(item) for item in json.loads(stripped)]
            return [origin.strip() for origin in stripped.split(",") if origin.strip()]
        if isinstance(value, list):
            return [str(item) for item in value]
        raise ValueError("CORS_ORIGINS must be a comma-separated string or JSON list")

    @computed_field
    @property
    def database_url(self) -> str:
        """Async SQLAlchemy connection URL targeting MySQL 8.0 unless overridden."""
        if self.database_url_override:
            return self.database_url_override
        user = quote_plus(self.mysql_user)
        password = quote_plus(self.mysql_password)
        return (
            f"mysql+aiomysql://{user}:{password}"
            f"@{self.mysql_host}:{self.mysql_port}/{self.mysql_database}"
            "?charset=utf8mb4"
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
