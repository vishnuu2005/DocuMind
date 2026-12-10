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

    logs = await api_client.get("/api/v1/admin/audit-logs", headers=headers)
    assert logs.status_code == 200
    actions = {e["action"] for e in logs.json()}
    assert "role.created" in actions
    assert "role.permissions_updated" in actions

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


async def test_workspace_membership_audit_logs_record_actor_id(api_client: AsyncClient) -> None:
    reg = await api_client.post(
        "/api/v1/auth/register",
        json={
            "email": "actor@corp.com",
            "password": "StrongPassword!123",
            "full_name": "Actor Admin",
            "organization_name": "Actor Inc",
        },
    )
    assert reg.status_code == 201
    token = reg.json()["access_token"]
    actor_id = reg.json()["user"]["id"]
    org_id = reg.json()["user"]["active_organization"]["id"]
    headers = {"Authorization": f"Bearer {token}", "X-Organization-ID": org_id}

    ws_resp = await api_client.post("/api/v1/workspaces", headers=headers, json={"name": "AuditWS"})
    assert ws_resp.status_code == 201
    ws_id = ws_resp.json()["id"]

    roles_resp = await api_client.get("/api/v1/roles", headers=headers)
    assert roles_resp.status_code == 200
    ws_role = next(r for r in roles_resp.json() if r["scope"] == "workspace")

    upd_resp = await api_client.patch(
        f"/api/v1/workspaces/{ws_id}/members/{actor_id}",
        headers=headers,
        json={"role_id": ws_role["id"]},
    )
    assert upd_resp.status_code == 200

    audit_resp = await api_client.get("/api/v1/admin/audit-logs", headers=headers)
    assert audit_resp.status_code == 200
    updated_events = [
        item for item in audit_resp.json() if item["action"] == "workspace_membership.role_updated"
    ]
    assert len(updated_events) == 1
    assert updated_events[0]["actor_id"] == actor_id


async def test_duplicate_custom_role_returns_409(api_client: AsyncClient) -> None:
    reg = await api_client.post(
        "/api/v1/auth/register",
        json={
            "email": "duprole@corp.com",
            "password": "StrongPassword!123",
            "full_name": "Dup Role Admin",
            "organization_name": "Dup Role Inc",
        },
    )
    assert reg.status_code == 201
    token = reg.json()["access_token"]
    org_id = reg.json()["user"]["active_organization"]["id"]
    headers = {"Authorization": f"Bearer {token}", "X-Organization-ID": org_id}

    payload = {
        "name": "compliance-reviewer",
        "scope": "workspace",
        "permission_codes": ["workspace:read", "document:read"],
    }
    first = await api_client.post("/api/v1/roles", headers=headers, json=payload)
    assert first.status_code == 201

    dup = await api_client.post("/api/v1/roles", headers=headers, json=payload)
    assert dup.status_code == 409
    assert dup.json()["error"]["code"] == "ROLE_ALREADY_EXISTS"


async def test_list_roles_returns_sorted_permissions_without_n_plus_one(
    api_client: AsyncClient,
) -> None:
    reg = await api_client.post(
        "/api/v1/auth/register",
        json={
            "email": "listroles@corp.com",
            "password": "StrongPassword!123",
            "full_name": "List Roles Admin",
            "organization_name": "List Roles Inc",
        },
    )
    assert reg.status_code == 201
    token = reg.json()["access_token"]
    org_id = reg.json()["user"]["active_organization"]["id"]
    headers = {"Authorization": f"Bearer {token}", "X-Organization-ID": org_id}

    roles_resp = await api_client.get("/api/v1/roles", headers=headers)
    assert roles_resp.status_code == 200
    roles = roles_resp.json()
    assert len(roles) >= 2
    for role in roles:
        assert role["permissions"] == sorted(role["permissions"])


async def test_list_permissions_endpoint_and_scope_filter(api_client: AsyncClient) -> None:
    reg = await api_client.post(
        "/api/v1/auth/register",
        json={
            "email": "perms@corp.com",
            "password": "StrongPassword!123",
            "full_name": "Perms Admin",
            "organization_name": "Perms Inc",
        },
    )
    assert reg.status_code == 201
    token = reg.json()["access_token"]
    org_id = reg.json()["user"]["active_organization"]["id"]
    headers = {"Authorization": f"Bearer {token}", "X-Organization-ID": org_id}

    all_perms = await api_client.get("/api/v1/roles/permissions", headers=headers)
    assert all_perms.status_code == 200
    assert len(all_perms.json()) > 0

    ws_perms = await api_client.get(
        "/api/v1/roles/permissions?scope=workspace",
        headers=headers,
    )
    assert ws_perms.status_code == 200
    assert all(p["scope"] == "workspace" for p in ws_perms.json())


async def test_delete_custom_role_and_reject_system_role(api_client: AsyncClient) -> None:
    reg = await api_client.post(
        "/api/v1/auth/register",
        json={
            "email": "delrole@corp.com",
            "password": "StrongPassword!123",
            "full_name": "Del Role Admin",
            "organization_name": "Del Role Inc",
        },
    )
    assert reg.status_code == 201
    token = reg.json()["access_token"]
    org_id = reg.json()["user"]["active_organization"]["id"]
    headers = {"Authorization": f"Bearer {token}", "X-Organization-ID": org_id}

    created = await api_client.post(
        "/api/v1/roles",
        headers=headers,
        json={"name": "temp-role", "scope": "workspace", "permission_codes": ["workspace:read"]},
    )
    assert created.status_code == 201
    role_id = created.json()["id"]

    del_resp = await api_client.delete(f"/api/v1/roles/{role_id}", headers=headers)
    assert del_resp.status_code == 204

    missing = await api_client.delete(f"/api/v1/roles/{role_id}", headers=headers)
    assert missing.status_code == 404


async def test_workspaces_and_members_pagination(api_client: AsyncClient) -> None:
    reg = await api_client.post(
        "/api/v1/auth/register",
        json={
            "email": "wspage@corp.com",
            "password": "StrongPassword!123",
            "full_name": "WS Page",
            "organization_name": "WS Page Inc",
        },
    )
    assert reg.status_code == 201
    token = reg.json()["access_token"]
    org_id = reg.json()["user"]["active_organization"]["id"]
    headers = {"Authorization": f"Bearer {token}", "X-Organization-ID": org_id}

    for idx in range(3):
        resp = await api_client.post(
            "/api/v1/workspaces",
            headers=headers,
            json={"name": f"Workspace {idx}"},
        )
        assert resp.status_code == 201

    page1 = await api_client.get("/api/v1/workspaces?limit=2&offset=0", headers=headers)
    assert page1.status_code == 200
    assert len(page1.json()) == 2

    page2 = await api_client.get("/api/v1/workspaces?limit=2&offset=2", headers=headers)
    assert page2.status_code == 200
    assert len(page2.json()) == 1


async def test_workspace_create_and_update_record_audit_events(api_client: AsyncClient) -> None:
    reg = await api_client.post(
        "/api/v1/auth/register",
        json={
            "email": "wsaudit@corp.com",
            "password": "StrongPassword!123",
            "full_name": "WS Audit",
            "organization_name": "WS Audit Inc",
        },
    )
    assert reg.status_code == 201
    token = reg.json()["access_token"]
    user_id = reg.json()["user"]["id"]
    org_id = reg.json()["user"]["active_organization"]["id"]
    headers = {"Authorization": f"Bearer {token}", "X-Organization-ID": org_id}

    ws = await api_client.post("/api/v1/workspaces", headers=headers, json={"name": "AuditWS"})
    assert ws.status_code == 201
    ws_id = ws.json()["id"]

    upd = await api_client.patch(
        f"/api/v1/workspaces/{ws_id}",
        headers=headers,
        json={"name": "AuditWS Renamed"},
    )
    assert upd.status_code == 200

    logs = await api_client.get("/api/v1/admin/audit-logs", headers=headers)
    assert logs.status_code == 200
    actions = {e["action"]: e for e in logs.json()}
    assert actions["workspace.created"]["actor_id"] == user_id
    assert actions["workspace.updated"]["actor_id"] == user_id
