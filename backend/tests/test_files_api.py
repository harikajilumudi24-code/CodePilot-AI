from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.db.session import get_db_session
from app.main import create_app


@pytest.mark.asyncio
async def test_workspace_file_crud_and_project_cleanup(
    client: AsyncClient,
    workspace_root: Path,
) -> None:
    project_resp = await client.post(
        "/api/v1/projects",
        json={"name": "File Demo", "runtime": "python-3.11"},
    )
    assert project_resp.status_code == 201
    project_id = project_resp.json()["id"]
    project_dir = workspace_root / project_id
    assert project_dir.is_dir()

    # Empty listing
    list_empty = await client.get(f"/api/v1/projects/{project_id}/files")
    assert list_empty.status_code == 200
    assert list_empty.json()["total"] == 0

    # Create file
    create_resp = await client.post(
        f"/api/v1/projects/{project_id}/files",
        json={"path": "app/main.py", "content": "print('hello')\n"},
    )
    assert create_resp.status_code == 201
    assert create_resp.json()["path"] == "app/main.py"
    assert create_resp.json()["language"] == "python"

    # Duplicate create -> 409
    dup_resp = await client.post(
        f"/api/v1/projects/{project_id}/files",
        json={"path": "app/main.py", "content": "print('dup')\n"},
    )
    assert dup_resp.status_code == 409

    # Read file
    read_resp = await client.get(
        f"/api/v1/projects/{project_id}/files/content",
        params={"path": "app/main.py"},
    )
    assert read_resp.status_code == 200
    assert read_resp.json()["content"] == "print('hello')\n"

    # Update via PATCH
    patch_resp = await client.patch(
        f"/api/v1/projects/{project_id}/files/content",
        json={"path": "app/main.py", "content": "print('updated')\n"},
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["content"] == "print('updated')\n"

    # Upsert via PUT (new -> 201, existing -> 200)
    put_new = await client.put(
        f"/api/v1/projects/{project_id}/files/content",
        json={"path": "tests/test_app.py", "content": "def test_ok():\n    assert True\n"},
    )
    assert put_new.status_code == 201
    assert put_new.json()["is_test"] is True

    put_existing = await client.put(
        f"/api/v1/projects/{project_id}/files/content",
        json={"path": "tests/test_app.py", "content": "def test_ok():\n    assert 1 == 1\n"},
    )
    assert put_existing.status_code == 200

    # List files
    list_resp = await client.get(f"/api/v1/projects/{project_id}/files")
    assert list_resp.status_code == 200
    assert list_resp.json()["total"] == 2
    assert [f["path"] for f in list_resp.json()["files"]] == ["app/main.py", "tests/test_app.py"]

    # Delete file
    del_resp = await client.delete(
        f"/api/v1/projects/{project_id}/files/content",
        params={"path": "app/main.py"},
    )
    assert del_resp.status_code == 204

    read_missing = await client.get(
        f"/api/v1/projects/{project_id}/files/content",
        params={"path": "app/main.py"},
    )
    assert read_missing.status_code == 404

    # Deleting project cleans up workspace directory
    del_proj = await client.delete(f"/api/v1/projects/{project_id}")
    assert del_proj.status_code == 204
    assert not project_dir.exists()


@pytest.mark.asyncio
async def test_workspace_file_security_and_errors(
    client: AsyncClient,
    db_session_factory: async_sessionmaker[AsyncSession],
    workspace_root: Path,
) -> None:
    project_resp = await client.post("/api/v1/projects", json={"name": "Sec Demo"})
    project_id = project_resp.json()["id"]

    # Path traversal blocked
    for bad in ("../escape.py", "/etc/passwd", "C:/win.ini", "a\\b.py", ".git/HEAD"):
        resp = await client.post(
            f"/api/v1/projects/{project_id}/files",
            json={"path": bad, "content": "x = 1"},
        )
        assert resp.status_code == 400

        read_bad = await client.get(
            f"/api/v1/projects/{project_id}/files/content",
            params={"path": bad},
        )
        assert read_bad.status_code == 400

    # Nonexistent project -> 404
    missing_proj = await client.get("/api/v1/projects/missing-proj/files")
    assert missing_proj.status_code == 404

    # Oversized file -> 413
    small_settings = Settings(
        DATABASE_URL="sqlite+aiosqlite:///:memory:",
        WORKSPACE_ROOT=str(workspace_root),
        WORKSPACE_MAX_FILE_BYTES=1024,
    )
    small_app = create_app(settings=small_settings)

    async def override_db():
        async with db_session_factory() as session:
            yield session

    small_app.dependency_overrides[get_db_session] = override_db
    async with AsyncClient(transport=ASGITransport(app=small_app), base_url="http://testserver") as small_client:
        oversized = await small_client.post(
            f"/api/v1/projects/{project_id}/files",
            json={"path": "huge.txt", "content": "x" * 2048},
        )
        assert oversized.status_code == 413
