from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.project_file import FileCreator, ProjectFile


class ProjectFileRepository:
    """Data-access layer for versioned ProjectFile snapshots per run."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_next_versions(
        self,
        run_id: str,
        file_paths: Sequence[str],
    ) -> dict[str, int]:
        if not file_paths:
            return {}
        stmt = (
            select(ProjectFile.file_path, func.max(ProjectFile.version))
            .where(
                ProjectFile.run_id == run_id,
                ProjectFile.file_path.in_(list(file_paths)),
            )
            .group_by(ProjectFile.file_path)
        )
        result = await self._session.execute(stmt)
        current_max = {row[0]: int(row[1]) for row in result.all()}
        return {path: current_max.get(path, 0) + 1 for path in file_paths}

    def stage_snapshots(
        self,
        *,
        project_id: str,
        run_id: str,
        items: Sequence[tuple[str, str, str, str, int, bool]],
        created_by: FileCreator,
    ) -> list[ProjectFile]:
        """Add ProjectFile ORM instances to the current session without committing."""
        records: list[ProjectFile] = []
        for file_path, language, content, sha256, version, is_test in items:
            record = ProjectFile(
                project_id=project_id,
                run_id=run_id,
                file_path=file_path,
                language=language,
                content=content,
                sha256=sha256,
                version=version,
                is_test=is_test,
                created_by=created_by,
            )
            self._session.add(record)
            records.append(record)
        return records

    async def list_by_run(self, run_id: str) -> list[ProjectFile]:
        stmt = (
            select(ProjectFile)
            .where(ProjectFile.run_id == run_id)
            .order_by(ProjectFile.file_path.asc(), ProjectFile.version.asc())
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def get_latest_committed_contents(self, run_id: str) -> dict[str, str]:
        snapshots = await self.list_by_run(run_id)
        latest: dict[str, str] = {}
        for snap in snapshots:
            latest[snap.file_path] = snap.content
        return latest

    async def has_exact_snapshot_versions(
        self,
        run_id: str,
        expected_versions: dict[str, int],
    ) -> bool:
        """Verify whether all (file_path, version) pairs of a batch exist in DB."""
        if not expected_versions:
            return True
        stmt = select(ProjectFile.file_path, ProjectFile.version).where(
            ProjectFile.run_id == run_id,
            ProjectFile.file_path.in_(list(expected_versions.keys())),
        )
        result = await self._session.execute(stmt)
        persisted = {(row[0], int(row[1])) for row in result.all()}
        return all((path, ver) in persisted for path, ver in expected_versions.items())
