"""Tests for RBAC, custom roles, epoch bumps, and workspace memberships."""

from __future__ import annotations

from httpx import AsyncClient


async def test_workspace_creation_custom_role_and_epoch_bumps(api_client: AsyncClient) -> None:
    reg = await api_client.post(
        "/api/v1/auth/register",
        json={
            "email": "admin@corp.com",
            "password": "StrongPassword!123",
            "full_name": "Corp Admin",
            "organization_name": "Corp Inc",
        },
    )
    assert reg.status_code == 201
    token = reg.json()["access_token"]
    org_id = reg.json()["user"]["active_organization"]["id"]
    headers = {"Authorization": f"Bearer {token}", "X-Organization-ID": org_id}

    # Create workspace
    ws_resp = await api_client.post(
        "/api/v1/workspaces",
        headers=headers,
        json={"name": "Legal & Compliance", "require_approval": True},
    )
    assert ws_resp.status_code == 201
    ws = ws_resp.json()
    assert ws["perm_epoch"] == 1

    # Create custom workspace role
    role_resp = await api_client.post(
        "/api/v1/roles",
        headers=headers,
        json={
            "name": "auditor",
            "scope": "workspace",
            "permission_codes": ["workspace:read", "document:read"],
        },
    )
    assert role_resp.status_code == 201
    role_id = role_resp.json()["id"]

    # Mutating workspace-scoped role_permissions must synchronously bump workspaces.perm_epoch
    upd_role = await api_client.put(
        f"/api/v1/roles/{role_id}/permissions",
        headers=headers,
        json={"permission_codes": ["workspace:read", "document:read", "rag:query"]},
    )
    assert upd_role.status_code == 200
    assert upd_role.json()["permissions"] == ["document:read", "rag:query", "workspace:read"]

    ws_after = await api_client.get(f"/api/v1/workspaces/{ws['id']}", headers=headers)
    assert ws_after.status_code == 200
    assert ws_after.json()["perm_epoch"] == 2


async def test_workspace_noop_archive_does_not_bump_manifest_epoch(
    api_client: AsyncClient,
) -> None:
    reg = await api_client.post(
        "/api/v1/auth/register",
        json={
            "email": "archive@corp.com",
            "password": "StrongPassword!123",
            "full_name": "Archive Admin",
            "organization_name": "Archive Inc",
        },
    )
    assert reg.status_code == 201
    token = reg.json()["access_token"]
    org_id = reg.json()["user"]["active_organization"]["id"]
    headers = {"Authorization": f"Bearer {token}", "X-Organization-ID": org_id}

    ws_resp = await api_client.post(
        "/api/v1/workspaces",
        headers=headers,
        json={"name": "Engineering"},
    )
    assert ws_resp.status_code == 201
    ws = ws_resp.json()
    initial_epoch = ws["manifest_epoch"]

    # No-op archive=False should not bump manifest_epoch
    noop_resp = await api_client.patch(
        f"/api/v1/workspaces/{ws['id']}",
        headers=headers,
        json={"is_archived": False},
    )
    assert noop_resp.status_code == 200
    assert noop_resp.json()["manifest_epoch"] == initial_epoch

    # Actual state transition should bump manifest_epoch
    arch_resp = await api_client.patch(
        f"/api/v1/workspaces/{ws['id']}",
        headers=headers,
        json={"is_archived": True},
    )
    assert arch_resp.status_code == 200
    assert arch_resp.json()["manifest_epoch"] == initial_epoch + 1
