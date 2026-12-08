from __future__ import annotations

import enum
import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, Enum, ForeignKey, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, LongText, UTCDateTime, utcnow

if TYPE_CHECKING:
    from app.db.models.agent_run import AgentRun
    from app.db.models.project import Project


class FileCreator(str, enum.Enum):
    DEVELOPER = "developer"
    DEBUGGER = "debugger"
    TESTER = "tester"
    USER = "user"


class ProjectFile(Base):
    """Versioned source or test file snapshot generated or edited during a run."""

    __tablename__ = "project_files"
    __table_args__ = (
        UniqueConstraint("run_id", "file_path", "version", name="uq_run_file_version"),
        Index("ix_project_files_run_path", "run_id", "file_path"),
    )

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
    run_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("agent_runs.id", ondelete="CASCADE"),
        nullable=False,
    )
    file_path: Mapped[str] = mapped_column(String(512), nullable=False)
    language: Mapped[str] = mapped_column(String(64), nullable=False)
    content: Mapped[str] = mapped_column(LongText, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    is_test: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_by: Mapped[FileCreator] = mapped_column(
        Enum(
            FileCreator,
            name="file_creator_enum",
            values_callable=lambda enum_cls: [item.value for item in enum_cls],
        ),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)

    project: Mapped[Project] = relationship(back_populates="files")
    run: Mapped[AgentRun] = relationship(back_populates="files")
