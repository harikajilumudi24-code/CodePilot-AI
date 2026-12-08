from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.project import Project


class ProjectRepository:
    """Data-access layer for Project entities."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(
        self,
        *,
        name: str,
        description: str | None,
        runtime: str,
    ) -> Project:
        project = Project(
            name=name,
            description=description,
            runtime=runtime,
        )
        self._session.add(project)
        await self._session.commit()
        await self._session.refresh(project)
        return project

    async def get_by_id(self, project_id: str) -> Project | None:
        stmt = select(Project).where(Project.id == project_id)
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_projects(self, *, limit: int = 20, offset: int = 0) -> tuple[list[Project], int]:
        count_stmt = select(func.count()).select_from(Project)
        total_result = await self._session.execute(count_stmt)
        total = int(total_result.scalar_one())

        items_stmt = (
            select(Project)
            .order_by(Project.updated_at.desc(), Project.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        items_result = await self._session.execute(items_stmt)
        items = list(items_result.scalars().all())
        return items, total

    async def update(
        self,
        project: Project,
        *,
        name: str | None = None,
        description: str | None = None,
        update_description: bool = False,
        runtime: str | None = None,
    ) -> Project:
        if name is not None:
            project.name = name
        if update_description:
            project.description = description
        if runtime is not None:
            project.runtime = runtime

        await self._session.commit()
        await self._session.refresh(project)
        return project

    async def delete(self, project: Project) -> None:
        await self._session.delete(project)
        await self._session.commit()
