from collections.abc import AsyncGenerator

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import Settings
from app.db.session import get_db_session
from app.main import create_app


@pytest.mark.asyncio
async def test_health_ok(client: AsyncClient) -> None:
    response = await client.get("/api/v1/health")
    assert response.status_code == 200

    data = response.json()
    assert data["status"] == "ok"
    assert data["database"] == "connected"
    assert data["database_error"] is None
    assert len(data["supported_runtimes"]) == 1
    assert data["supported_runtimes"][0]["id"] == "python-3.11"
    assert data["supported_runtimes"][0]["test_runner"] == "pytest"


@pytest.mark.asyncio
async def test_health_degraded_when_db_fails() -> None:
    class BrokenSession:
        async def execute(self, *_args: object, **_kwargs: object) -> None:
            raise RuntimeError("MySQL connection refused")

    app = create_app(Settings(DATABASE_URL="sqlite+aiosqlite:///:memory:"))

    async def override_broken_db() -> AsyncGenerator[BrokenSession, None]:
        yield BrokenSession()

    app.dependency_overrides[get_db_session] = override_broken_db

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://testserver",
    ) as broken_client:
        response = await broken_client.get("/api/v1/health")

    assert response.status_code == 503
    data = response.json()
    assert data["status"] == "degraded"
    assert data["database"] == "unreachable"
    assert "MySQL connection refused" in data["database_error"]
