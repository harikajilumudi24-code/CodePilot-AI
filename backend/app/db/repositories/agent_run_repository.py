from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.base import utcnow
from app.db.models.agent_run import AgentRun, RunStatus
from app.db.models.run_task import RunTask, TaskStatus

ACTIVE_RUN_STATUSES: tuple[RunStatus, ...] = (
    RunStatus.QUEUED,
    RunStatus.PLANNING,
    RunStatus.CODING,
    RunStatus.EXECUTING,
    RunStatus.DEBUGGING,
    RunStatus.TESTING,
)

TERMINAL_RUN_STATUSES: tuple[RunStatus, ...] = (
    RunStatus.COMPLETED,
    RunStatus.COMPLETED_WITH_FAILURES,
    RunStatus.FAILED,
    RunStatus.CANCELLED,
)


class AgentRunRepository:
    """Data-access layer for AgentRun and RunTask entities."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create_run(
        self,
        *,
        project_id: str,
        prompt: str,
        max_debug_iterations: int,
    ) -> AgentRun:
        run = AgentRun(
            project_id=project_id,
            prompt=prompt,
            status=RunStatus.QUEUED,
            current_stage="queued",
            debug_iterations=0,
            max_debug_iterations=max_debug_iterations,
        )
        self._session.add(run)
        await self._session.commit()
        await self._session.refresh(run)
        return run

    async def has_active_run(self, project_id: str) -> bool:
        stmt = (
            select(func.count())
            .select_from(AgentRun)
            .where(
                AgentRun.project_id == project_id,
                AgentRun.status.in_(ACTIVE_RUN_STATUSES),
            )
        )
        result = await self._session.execute(stmt)
        return int(result.scalar_one()) > 0

    async def get_by_id(self, project_id: str, run_id: str) -> AgentRun | None:
        stmt = select(AgentRun).where(
            AgentRun.id == run_id,
            AgentRun.project_id == project_id,
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_by_run_id(self, run_id: str) -> AgentRun | None:
        stmt = select(AgentRun).where(AgentRun.id == run_id)
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_detail_by_id(self, project_id: str, run_id: str) -> AgentRun | None:
        stmt = (
            select(AgentRun)
            .where(AgentRun.id == run_id, AgentRun.project_id == project_id)
            .options(
                selectinload(AgentRun.tasks),
                selectinload(AgentRun.files),
                selectinload(AgentRun.execution_logs),
                selectinload(AgentRun.test_results),
            )
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_by_project(
        self,
        project_id: str,
        *,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[AgentRun], int]:
        count_stmt = (
            select(func.count())
            .select_from(AgentRun)
            .where(AgentRun.project_id == project_id)
        )
        total_result = await self._session.execute(count_stmt)
        total = int(total_result.scalar_one())

        items_stmt = (
            select(AgentRun)
            .where(AgentRun.project_id == project_id)
            .order_by(AgentRun.created_at.desc(), AgentRun.id.desc())
            .limit(limit)
            .offset(offset)
        )
        items_result = await self._session.execute(items_stmt)
        return list(items_result.scalars().all()), total

    async def update_run(
        self,
        run_id: str,
        *,
        status: RunStatus | None = None,
        current_stage: str | None = None,
        debug_iterations: int | None = None,
        plan_json: dict[str, Any] | None = None,
        error_summary: str | None = None,
        update_error_summary: bool = False,
        token_usage_json: dict[str, Any] | None = None,
        started_at: datetime | None = None,
        completed_at: datetime | None = None,
    ) -> None:
        values: dict[str, Any] = {}
        if status is not None:
            values["status"] = status
        if current_stage is not None:
            values["current_stage"] = current_stage
        if debug_iterations is not None:
            values["debug_iterations"] = debug_iterations
        if plan_json is not None:
            values["plan_json"] = plan_json
        if update_error_summary:
            values["error_summary"] = error_summary
        if token_usage_json is not None:
            values["token_usage_json"] = token_usage_json
        if started_at is not None:
            values["started_at"] = started_at
        if completed_at is not None:
            values["completed_at"] = completed_at

        if not values:
            return

        stmt = update(AgentRun).where(AgentRun.id == run_id).values(**values)
        await self._session.execute(stmt)
        await self._session.commit()

    async def create_tasks(
        self,
        run_id: str,
        tasks: Sequence[tuple[int, str, str, list[str]]],
    ) -> list[RunTask]:
        records: list[RunTask] = []
        for seq, title, description, target_files in tasks:
            record = RunTask(
                run_id=run_id,
                sequence_order=seq,
                title=title,
                description=description,
                target_files=target_files,
                status=TaskStatus.PENDING,
            )
            self._session.add(record)
            records.append(record)
        await self._session.commit()
        for record in records:
            await self._session.refresh(record)
        return records

    async def list_tasks(self, run_id: str) -> list[RunTask]:
        stmt = (
            select(RunTask)
            .where(RunTask.run_id == run_id)
            .order_by(RunTask.sequence_order.asc(), RunTask.created_at.asc())
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def update_tasks_status(
        self,
        run_id: str,
        *,
        from_statuses: Sequence[TaskStatus],
        to_status: TaskStatus,
        commit: bool = True,
    ) -> None:
        stmt = (
            update(RunTask)
            .where(
                RunTask.run_id == run_id,
                RunTask.status.in_(list(from_statuses)),
            )
            .values(status=to_status, updated_at=utcnow())
        )
        await self._session.execute(stmt)
        if commit:
            await self._session.commit()

    async def finalize_terminal_run(
        self,
        run_id: str,
        *,
        status: RunStatus,
        current_stage: str,
        debug_iterations: int | None = None,
        error_summary: str | None = None,
        token_usage_json: dict[str, Any] | None = None,
        task_final_status: TaskStatus = TaskStatus.FAILED,
    ) -> None:
        """Persist terminal run status, completed_at, and ensure no task stays in_progress."""
        now = utcnow()
        values: dict[str, Any] = {
            "status": status,
            "current_stage": current_stage,
            "completed_at": now,
            "error_summary": error_summary,
        }
        if debug_iterations is not None:
            values["debug_iterations"] = debug_iterations
        if token_usage_json is not None:
            values["token_usage_json"] = token_usage_json

        await self._session.execute(
            update(AgentRun).where(AgentRun.id == run_id).values(**values)
        )
        await self._session.execute(
            update(RunTask)
            .where(
                RunTask.run_id == run_id,
                RunTask.status.in_([TaskStatus.PENDING, TaskStatus.IN_PROGRESS]),
            )
            .values(status=task_final_status, updated_at=now)
        )
        await self._session.commit()

    async def reconcile_interrupted_runs(self) -> int:
        """Mark any leftover active runs from an ungraceful shutdown as failed."""
        active_ids_stmt = select(AgentRun.id).where(AgentRun.status.in_(ACTIVE_RUN_STATUSES))
        result = await self._session.execute(active_ids_stmt)
        run_ids = list(result.scalars().all())
        if not run_ids:
            return 0

        now = utcnow()
        await self._session.execute(
            update(AgentRun)
            .where(AgentRun.id.in_(run_ids))
            .values(
                status=RunStatus.FAILED,
                current_stage="interrupted",
                error_summary="Run interrupted by backend restart or unexpected termination.",
                completed_at=now,
            )
        )
        await self._session.execute(
            update(RunTask)
            .where(
                RunTask.run_id.in_(run_ids),
                RunTask.status.in_([TaskStatus.PENDING, TaskStatus.IN_PROGRESS]),
            )
            .values(status=TaskStatus.FAILED, updated_at=now)
        )
        await self._session.commit()
        return len(run_ids)
