import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_project_crud_lifecycle(client: AsyncClient) -> None:
    # Create
    create_resp = await client.post(
        "/api/v1/projects",
        json={
            "name": "  Invoice CLI  ",
            "description": "Generates PDF invoices from JSON",
            "runtime": "python-3.11",
        },
    )
    assert create_resp.status_code == 201
    created = create_resp.json()
    assert created["name"] == "Invoice CLI"
    assert created["description"] == "Generates PDF invoices from JSON"
    assert created["runtime"] == "python-3.11"
    project_id = created["id"]

    # Get
    get_resp = await client.get(f"/api/v1/projects/{project_id}")
    assert get_resp.status_code == 200
    assert get_resp.json()["id"] == project_id

    # List
    list_resp = await client.get("/api/v1/projects?limit=10&offset=0")
    assert list_resp.status_code == 200
    listed = list_resp.json()
    assert listed["total"] == 1
    assert len(listed["items"]) == 1
    assert listed["items"][0]["id"] == project_id

    # Partial update (omitting description leaves it intact)
    patch_name_resp = await client.patch(
        f"/api/v1/projects/{project_id}",
        json={"name": "Invoice CLI v2"},
    )
    assert patch_name_resp.status_code == 200
    assert patch_name_resp.json()["name"] == "Invoice CLI v2"
    assert patch_name_resp.json()["description"] == "Generates PDF invoices from JSON"

    # Explicit null clears description
    clear_desc_resp = await client.patch(
        f"/api/v1/projects/{project_id}",
        json={"description": None},
    )
    assert clear_desc_resp.status_code == 200
    assert clear_desc_resp.json()["description"] is None

    # Delete
    delete_resp = await client.delete(f"/api/v1/projects/{project_id}")
    assert delete_resp.status_code == 204

    # Verify deleted
    missing_resp = await client.get(f"/api/v1/projects/{project_id}")
    assert missing_resp.status_code == 404


@pytest.mark.asyncio
async def test_project_validation_and_not_found(client: AsyncClient) -> None:
    blank_name = await client.post("/api/v1/projects", json={"name": "   "})
    assert blank_name.status_code == 422

    bad_runtime = await client.post(
        "/api/v1/projects",
        json={"name": "Demo", "runtime": "cobol-85"},
    )
    assert bad_runtime.status_code == 422

    not_found_get = await client.get("/api/v1/projects/non-existent-id")
    assert not_found_get.status_code == 404

    not_found_patch = await client.patch(
        "/api/v1/projects/non-existent-id",
        json={"name": "Updated"},
    )
    assert not_found_patch.status_code == 404

    not_found_delete = await client.delete("/api/v1/projects/non-existent-id")
    assert not_found_delete.status_code == 404


@pytest.mark.asyncio
async def test_project_pagination(client: AsyncClient) -> None:
    for idx in range(5):
        resp = await client.post("/api/v1/projects", json={"name": f"Project {idx}"})
        assert resp.status_code == 201

    page = await client.get("/api/v1/projects?limit=2&offset=2")
    assert page.status_code == 200
    payload = page.json()
    assert payload["total"] == 5
    assert payload["limit"] == 2
    assert payload["offset"] == 2
    assert len(payload["items"]) == 2
