from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.test_result import TestResult


class TestResultRepository:
    """Data-access layer for parsed TestResult entities."""

    __test__ = False

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(
        self,
        *,
        run_id: str,
        execution_log_id: str,
        total_tests: int,
        passed_tests: int,
        failed_tests: int,
        skipped_tests: int,
        error_tests: int,
        cases_json: list[dict[str, Any]],
    ) -> TestResult:
        record = TestResult(
            run_id=run_id,
            execution_log_id=execution_log_id,
            total_tests=total_tests,
            passed_tests=passed_tests,
            failed_tests=failed_tests,
            skipped_tests=skipped_tests,
            error_tests=error_tests,
            cases_json=cases_json,
        )
        self._session.add(record)
        await self._session.commit()
        await self._session.refresh(record)
        return record

    async def list_by_run(self, run_id: str) -> list[TestResult]:
        stmt = (
            select(TestResult)
            .where(TestResult.run_id == run_id)
            .order_by(TestResult.created_at.asc(), TestResult.id.asc())
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())
