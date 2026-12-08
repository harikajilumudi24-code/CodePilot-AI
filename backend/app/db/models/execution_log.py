from __future__ import annotations

import enum
import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, Enum, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, MediumText, UTCDateTime, utcnow

if TYPE_CHECKING:
    from app.db.models.agent_run import AgentRun
    from app.db.models.project import Project
    from app.db.models.test_result import TestResult


class ExecutionType(str, enum.Enum):
    APP_RUN = "app_run"
    PYTEST = "pytest"


class ExecutionLog(Base):
    """Captures stdout/stderr, exit status, and timing for each sandbox run."""

    __tablename__ = "execution_logs"

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )
    project_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    run_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("agent_runs.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    iteration: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    execution_type: Mapped[ExecutionType] = mapped_column(
        Enum(
            ExecutionType,
            name="execution_type_enum",
            values_callable=lambda enum_cls: [item.value for item in enum_cls],
        ),
        nullable=False,
    )
    runtime: Mapped[str] = mapped_column(String(64), nullable=False, default="python-3.11")
    command: Mapped[str] = mapped_column(String(512), nullable=False)
    exit_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    stdout: Mapped[str] = mapped_column(MediumText, nullable=False, default="")
    stderr: Mapped[str] = mapped_column(MediumText, nullable=False, default="")
    timed_out: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)

    project: Mapped[Project] = relationship(back_populates="execution_logs")
    run: Mapped[AgentRun | None] = relationship(back_populates="execution_logs")
    test_result: Mapped[TestResult | None] = relationship(
        back_populates="execution_log",
        cascade="all, delete-orphan",
        passive_deletes=True,
        uselist=False,
    )
