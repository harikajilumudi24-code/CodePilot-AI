from typing import Literal

from pydantic import BaseModel


class RuntimeInfo(BaseModel):
    id: str
    display_name: str
    language: str
    test_runner: str


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    app_name: str
    version: str
    environment: str
    database: Literal["connected", "unreachable"]
    database_error: str | None = None
    supported_runtimes: list[RuntimeInfo]
