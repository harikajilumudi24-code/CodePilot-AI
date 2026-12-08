from collections.abc import AsyncGenerator

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import Settings, get_settings


def create_engine_from_settings(settings: Settings | None = None) -> AsyncEngine:
    cfg = settings or get_settings()
    engine_kwargs: dict[str, object] = {
        "echo": False,
        "pool_pre_ping": True,
    }
    if not cfg.database_url.startswith("sqlite"):
        engine_kwargs["pool_recycle"] = 1800
    return create_async_engine(cfg.database_url, **engine_kwargs)


engine: AsyncEngine = create_engine_from_settings()
AsyncSessionLocal: async_sessionmaker[AsyncSession] = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    """Yield an async database session for FastAPI request injection."""
    async with AsyncSessionLocal() as session:
        yield session


async def check_db_connection(db_engine: AsyncEngine | None = None) -> tuple[bool, str | None]:
    """Verify database connectivity with a lightweight SELECT 1 query."""
    target_engine = db_engine or engine
    try:
        async with target_engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return True, None
    except Exception as exc:  # pragma: no cover - surfaced in health endpoint tests
        return False, str(exc)
