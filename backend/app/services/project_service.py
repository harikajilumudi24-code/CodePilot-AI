from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.project import Project
from app.db.repositories.project_repository import ProjectRepository
from app.schemas.project import ProjectCreate, ProjectUpdate
from app.services.workspace_manager import WorkspaceManager


class ProjectNotFoundError(Exception):
    """Raised when a requested project ID does not exist."""

    def __init__(self, project_id: str) -> None:
        self.project_id = project_id
        super().__init__(f"Project '{project_id}' not found.")


class ProjectService:
    """Application service coordinating project lifecycle operations."""

    def __init__(
        self,
        session: AsyncSession,
        *,
        workspace_manager: WorkspaceManager | None = None,
    ) -> None:
        self._repo = ProjectRepository(session)
        self._workspace_manager = workspace_manager

    async def create_project(self, payload: ProjectCreate) -> Project:
        project = await self._repo.create(
            name=payload.name,
            description=payload.description,
            runtime=payload.runtime,
        )
        if self._workspace_manager is not None:
            self._workspace_manager.ensure_project_workspace(project.id)
        return project

    async def get_project(self, project_id: str) -> Project:
        project = await self._repo.get_by_id(project_id)
        if project is None:
            raise ProjectNotFoundError(project_id)
        return project

    async def list_projects(self, *, limit: int = 20, offset: int = 0) -> tuple[list[Project], int]:
        return await self._repo.list_projects(limit=limit, offset=offset)

    async def update_project(self, project_id: str, payload: ProjectUpdate) -> Project:
        project = await self.get_project(project_id)
        return await self._repo.update(
            project,
            name=payload.name,
            description=payload.description,
            update_description="description" in payload.model_fields_set,
            runtime=payload.runtime,
        )

    async def delete_project(self, project_id: str) -> None:
        project = await self.get_project(project_id)
        await self._repo.delete(project)
        if self._workspace_manager is not None:
            self._workspace_manager.delete_project_workspace(project_id)
