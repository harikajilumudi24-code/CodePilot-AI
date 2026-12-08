from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.v1.router import api_v1_router
from app.core.config import Settings, get_settings
from app.db.session import AsyncSessionLocal, engine
from app.services.agent_run_service import AgentRunManager
from app.services.web_server_manager import WebServerManager


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Manage application startup reconciliation and graceful shutdown."""
    run_manager: AgentRunManager | None = getattr(app.state, "run_manager", None)
    web_server_manager: WebServerManager | None = getattr(app.state, "web_server_manager", None)
    if run_manager is not None:
        try:
            await run_manager.reconcile_interrupted_runs()
        except Exception:
            # Avoid blocking startup if DB is temporarily unreachable (surfaced via /health)
            pass
    yield
    if run_manager is not None:
        cfg: Settings = app.state.settings
        await run_manager.shutdown(grace_seconds=cfg.agent_shutdown_grace_seconds)
    if web_server_manager is not None:
        await web_server_manager.shutdown()
    await engine.dispose()


def create_app(
    settings: Settings | None = None,
    *,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    web_server_manager: WebServerManager | None = None,
) -> FastAPI:
    """FastAPI application factory."""
    cfg = settings or get_settings()
    resolved_session_factory = session_factory or AsyncSessionLocal

    app = FastAPI(
        title=cfg.app_name,
        version=cfg.app_version,
        lifespan=lifespan,
    )
    resolved_web_manager = web_server_manager or WebServerManager()
    app.state.settings = cfg
    app.state.session_factory = resolved_session_factory
    app.state.web_server_manager = resolved_web_manager
    app.state.run_manager = AgentRunManager(
        session_factory=resolved_session_factory,
        settings=cfg,
        web_server_manager=resolved_web_manager,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(api_v1_router, prefix=cfg.api_v1_prefix)
    return app


app = create_app()
