from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.execution_log import ExecutionLog, ExecutionType


class ExecutionRepository:
    """Data-access layer for persisted sandbox ExecutionLog records."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(
        self,
        *,
        project_id: str,
        run_id: str | None,
        iteration: int,
        execution_type: ExecutionType,
        runtime: str,
        command: str,
        exit_code: int | None,
        stdout: str,
        stderr: str,
        timed_out: bool,
        duration_ms: int,
    ) -> ExecutionLog:
        record = ExecutionLog(
            project_id=project_id,
            run_id=run_id,
            iteration=iteration,
            execution_type=execution_type,
            runtime=runtime,
            command=command,
            exit_code=exit_code,
            stdout=stdout,
            stderr=stderr,
            timed_out=timed_out,
            duration_ms=duration_ms,
        )
        self._session.add(record)
        await self._session.commit()
        await self._session.refresh(record)
        return record

    async def get_by_id(self, project_id: str, execution_id: str) -> ExecutionLog | None:
        stmt = select(ExecutionLog).where(
            ExecutionLog.id == execution_id,
            ExecutionLog.project_id == project_id,
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_by_project(
        self,
        project_id: str,
        *,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[ExecutionLog], int]:
        count_stmt = (
            select(func.count())
            .select_from(ExecutionLog)
            .where(ExecutionLog.project_id == project_id)
        )
        total_result = await self._session.execute(count_stmt)
        total = int(total_result.scalar_one())

        items_stmt = (
            select(ExecutionLog)
            .where(ExecutionLog.project_id == project_id)
            .order_by(ExecutionLog.created_at.desc(), ExecutionLog.id.desc())
            .limit(limit)
            .offset(offset)
        )
        items_result = await self._session.execute(items_stmt)
        items = list(items_result.scalars().all())
        return items, total
