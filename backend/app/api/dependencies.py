from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.db.session import AsyncSessionLocal, get_db_session
from app.services.agent_run_service import AgentRunManager, AgentRunService
from app.services.execution_service import ExecutionService
from app.services.llm.gemini_client import GoogleGenAIClient, StructuredLLMClient
from app.services.project_service import ProjectService
from app.services.sandbox_executor import DockerSandboxExecutor
from app.services.web_server_manager import WebServerManager
from app.services.workspace_manager import WorkspaceManager


def get_app_settings(request: Request) -> Settings:
    """Return application Settings bound to the FastAPI app instance."""
    app_settings = getattr(request.app.state, "settings", None)
    if isinstance(app_settings, Settings):
        return app_settings
    return get_settings()


def get_session_factory(request: Request) -> async_sessionmaker[AsyncSession]:
    """Return the async_sessionmaker bound to the FastAPI app instance."""
    factory = getattr(request.app.state, "session_factory", None)
    if factory is not None:
        return factory
    return AsyncSessionLocal


def get_workspace_manager(
    settings: Settings = Depends(get_app_settings),
) -> WorkspaceManager:
    """Build a WorkspaceManager configured from application settings."""
    return WorkspaceManager.from_settings(settings)


def get_sandbox_executor(
    settings: Settings = Depends(get_app_settings),
    workspace_manager: WorkspaceManager = Depends(get_workspace_manager),
) -> DockerSandboxExecutor:
    """Build a DockerSandboxExecutor configured from application settings."""
    return DockerSandboxExecutor.from_settings(settings, workspace_manager)


def get_llm_client(
    settings: Settings = Depends(get_app_settings),
) -> StructuredLLMClient:
    """Build the Gemini structured LLM client from application settings."""
    return GoogleGenAIClient.from_settings(settings)


def get_web_server_manager(request: Request) -> WebServerManager:
    """Return the app-scoped WebServerManager instance."""
    manager = getattr(request.app.state, "web_server_manager", None)
    if isinstance(manager, WebServerManager):
        return manager
    manager = WebServerManager()
    request.app.state.web_server_manager = manager
    return manager


def get_run_manager(
    request: Request,
    settings: Settings = Depends(get_app_settings),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_session_factory),
    web_server_manager: WebServerManager = Depends(get_web_server_manager),
) -> AgentRunManager:
    """Return the app-scoped AgentRunManager instance."""
    manager = getattr(request.app.state, "run_manager", None)
    if isinstance(manager, AgentRunManager):
        return manager
    manager = AgentRunManager(
        session_factory=session_factory,
        settings=settings,
        web_server_manager=web_server_manager,
    )
    request.app.state.run_manager = manager
    return manager


def get_project_service(
    db: AsyncSession = Depends(get_db_session),
    workspace_manager: WorkspaceManager = Depends(get_workspace_manager),
) -> ProjectService:
    """Build a ProjectService wired with DB session and WorkspaceManager."""
    return ProjectService(db, workspace_manager=workspace_manager)


def get_execution_service(
    db: AsyncSession = Depends(get_db_session),
    workspace_manager: WorkspaceManager = Depends(get_workspace_manager),
    sandbox_executor: DockerSandboxExecutor = Depends(get_sandbox_executor),
    web_server_manager: WebServerManager = Depends(get_web_server_manager),
) -> ExecutionService:
    """Build an ExecutionService wired with DB session, workspace, sandbox executor, and web server manager."""
    return ExecutionService(
        db,
        workspace_manager=workspace_manager,
        sandbox_executor=sandbox_executor,
        web_server_manager=web_server_manager,
    )


def get_agent_run_service(
    request: Request,
    db: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_app_settings),
    run_manager: AgentRunManager = Depends(get_run_manager),
) -> AgentRunService:
    """Build an AgentRunService wired with factories for isolated background runs."""
    llm_override = request.app.dependency_overrides.get(get_llm_client)
    ws_override = request.app.dependency_overrides.get(get_workspace_manager)
    sandbox_override = request.app.dependency_overrides.get(get_sandbox_executor)

    def _make_llm_client() -> StructuredLLMClient:
        if llm_override is not None:
            return llm_override()
        return GoogleGenAIClient.from_settings(settings)

    def _make_workspace_manager() -> WorkspaceManager:
        if ws_override is not None:
            return ws_override()
        return WorkspaceManager.from_settings(settings)

    def _make_sandbox_executor(ws: WorkspaceManager) -> DockerSandboxExecutor:
        if sandbox_override is not None:
            return sandbox_override()
        return DockerSandboxExecutor.from_settings(settings, ws)

    return AgentRunService(
        db,
        run_manager=run_manager,
        llm_client_factory=_make_llm_client,
        workspace_manager_factory=_make_workspace_manager,
        sandbox_executor_factory=_make_sandbox_executor,
    )
