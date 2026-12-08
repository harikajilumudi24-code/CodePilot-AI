from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.schemas.execution import ExecutionMode, validate_argv_list


class ExecutionConfigSchema(BaseModel):
    """Structured non-shell execution configuration for smoke-testing generated code."""

    entrypoint: str = Field(
        default="main.py",
        min_length=1,
        max_length=512,
        description="Relative workspace entrypoint path (e.g. 'main.py') or dotted module for mode='module'.",
    )
    runtime: Literal["python-3.11"] = Field(
        default="python-3.11",
        description="Target execution runtime.",
    )
    args: list[str] = Field(
        default_factory=list,
        max_length=20,
        description="Safe argv list for smoke-test execution (e.g. ['add', '5', '3'] for a CLI calculator).",
    )
    mode: ExecutionMode = Field(
        default="script",
        description="Execution mode: 'web' for long-running web apps/servers (Flask/FastAPI/HTTP), 'cli' for tools taking CLI args, 'script' for no-arg scripts, 'module' for python -m.",
    )

    @field_validator("args")
    @classmethod
    def validate_args(cls, value: list[str]) -> list[str]:
        return validate_argv_list(value)


class GeneratedFileSpec(BaseModel):
    path: str = Field(..., min_length=1, max_length=512)
    content: str
    rationale: str = Field(default="")


class PlannedTaskSchema(BaseModel):
    sequence_order: int = Field(..., ge=1)
    title: str = Field(..., min_length=1, max_length=255)
    description: str = Field(..., min_length=1)
    target_files: list[str] = Field(default_factory=list)


class PlannerOutput(BaseModel):
    summary: str = Field(..., min_length=1)
    entrypoint: str = Field(default="main.py", min_length=1, max_length=512)
    architecture_notes: str = Field(default="")
    execution: ExecutionConfigSchema = Field(
        default_factory=ExecutionConfigSchema,
        description="Structured smoke-test execution configuration including entrypoint, runtime, args argv list, and mode.",
    )
    tasks: list[PlannedTaskSchema] = Field(..., min_length=1)


class DeveloperOutput(BaseModel):
    summary: str = Field(..., min_length=1)
    entrypoint: str | None = Field(default=None, max_length=512)
    execution: ExecutionConfigSchema | None = Field(
        default=None,
        description="Optional refined execution config if implementation CLI args/entrypoint changed.",
    )
    files: list[GeneratedFileSpec] = Field(..., min_length=1)


class DebuggerOutput(BaseModel):
    diagnosis: str = Field(..., min_length=1)
    root_cause: str = Field(..., min_length=1)
    entrypoint: str | None = Field(default=None, max_length=512)
    execution: ExecutionConfigSchema | None = Field(
        default=None,
        description="Optional updated execution config when the failure was caused by missing/wrong smoke-test args or mode.",
    )
    files: list[GeneratedFileSpec] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_files_or_execution_present(self) -> "DebuggerOutput":
        if not self.files and self.execution is None:
            raise ValueError("DebuggerOutput must provide updated files or updated execution config.")
        return self


class TesterOutput(BaseModel):
    __test__ = False

    test_strategy: str = Field(..., min_length=1)
    test_files: list[GeneratedFileSpec] = Field(..., min_length=1)
