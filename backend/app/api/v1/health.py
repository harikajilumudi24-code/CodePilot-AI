from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.runtime import get_enabled_runtimes
from app.db.session import get_db_session
from app.schemas.health import HealthResponse, RuntimeInfo

router = APIRouter(prefix="/health", tags=["Health"])


@router.get("", response_model=HealthResponse)
async def get_health(
    response: Response,
    db: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> HealthResponse:
    """Check API readiness and database connectivity."""
    db_ok = True
    db_error: str | None = None
    try:
        await db.execute(text("SELECT 1"))
    except Exception as exc:
        db_ok = False
        db_error = str(exc)
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    runtimes = [
        RuntimeInfo(
            id=profile.id,
            display_name=profile.display_name,
            language=profile.language,
            test_runner=profile.test_runner,
        )
        for profile in get_enabled_runtimes()
    ]

    return HealthResponse(
        status="ok" if db_ok else "degraded",
        app_name=settings.app_name,
        version=settings.app_version,
        environment=settings.app_env,
        database="connected" if db_ok else "unreachable",
        database_error=db_error,
        supported_runtimes=runtimes,
    )
