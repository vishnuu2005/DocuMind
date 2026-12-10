"""Tests for Alembic migration chain consistency and workspace membership edge cases."""

from __future__ import annotations

from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from httpx import AsyncClient


def test_alembic_migration_chain_is_linear_and_valid() -> None:
    api_dir = Path(__file__).resolve().parents[2]
    cfg = Config(str(api_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(api_dir / "migrations"))
    script = ScriptDirectory.from_config(cfg)
    heads = script.get_heads()
    assert heads == ["0007_audit_outbox_deliveries"]
    revs = list(script.walk_revisions())
    assert len(revs) == 7


def test_base_metadata_contains_expected_core_tables() -> None:
    from app.audit.models import AuditLog, ExternalDelivery, OutboxEvent, ProcessedEvent  # noqa: F401
    from app.auth.models import RefreshToken, User  # noqa: F401
    from app.core.models import Base
    from app.rbac.models import Permission, Role, RolePermission  # noqa: F401
    from app.tenancy.models import Organization, OrganizationMembership  # noqa: F401
    from app.users.models import Invitation  # noqa: F401
    from app.workspaces.models import Workspace, WorkspaceMembership  # noqa: F401

    expected = {
        "audit_logs",
        "external_deliveries",
        "invitations",
        "organization_memberships",
        "organizations",
        "outbox_events",
        "permissions",
        "processed_events",
        "refresh_tokens",
        "role_permissions",
        "roles",
        "users",
        "workspace_memberships",
        "workspaces",
    }
    assert expected.issubset(set(Base.metadata.tables.keys()))


async def test_workspace_membership_rejects_non_org_user_and_bumps_perm_epoch(
    api_client: AsyncClient,
) -> None:
    owner = await api_client.post(
        "/api/v1/auth/register",
        json={
            "email": "ws-owner@acme.io",
            "password": "StrongPassword!123",
            "full_name": "WS Owner",
            "organization_name": "WS Org",
        },
    )
    owner_token = owner.json()["access_token"]
    org_id = owner.json()["user"]["active_organization"]["id"]
    headers = {"Authorization": f"Bearer {owner_token}", "X-Organization-ID": org_id}

    outsider = await api_client.post(
        "/api/v1/auth/register",
        json={
            "email": "outsider@other.io",
            "password": "StrongPassword!123",
            "full_name": "Outsider",
            "organization_name": "Other Org",
        },
    )
    outsider_id = outsider.json()["user"]["id"]

    ws = (
        await api_client.post("/api/v1/workspaces", headers=headers, json={"name": "Finance"})
    ).json()
    roles = (await api_client.get("/api/v1/roles", headers=headers)).json()
    editor_role_id = next(r["id"] for r in roles if r["name"] == "editor")

    # Non-org user cannot join workspace
    bad_add = await api_client.post(
        f"/api/v1/workspaces/{ws['id']}/members",
        headers=headers,
        json={"user_id": outsider_id, "role_id": editor_role_id},
    )
    assert bad_add.status_code == 400
    assert bad_add.json()["error"]["code"] == "USER_NOT_IN_ORGANIZATION"

    # Invite & accept outsider into org -> then add & remove from workspace
    inv = (
        await api_client.post(
            "/api/v1/organizations/current/invitations",
            headers=headers,
            json={"email": "outsider@other.io", "org_role": "member"},
        )
    ).json()
    await api_client.post(
        "/api/v1/invitations/accept",
        headers={"Authorization": f"Bearer {outsider.json()['access_token']}"},
        json={"token": inv["invite_token"]},
    )

    good_add = await api_client.post(
        f"/api/v1/workspaces/{ws['id']}/members",
        headers=headers,
        json={"user_id": outsider_id, "role_id": editor_role_id},
    )
    assert good_add.status_code == 201

    ws_mid = (await api_client.get(f"/api/v1/workspaces/{ws['id']}", headers=headers)).json()
    assert ws_mid["perm_epoch"] == 2

    rem = await api_client.delete(
        f"/api/v1/workspaces/{ws['id']}/members/{outsider_id}",
        headers=headers,
    )
    assert rem.status_code == 204

    ws_after = (await api_client.get(f"/api/v1/workspaces/{ws['id']}", headers=headers)).json()
    assert ws_after["perm_epoch"] == 3

    # Audit log and outbox event recorded
    audits = (await api_client.get("/api/v1/admin/audit-logs", headers=headers)).json()
    assert any(a["action"] == "workspace_membership.removed" for a in audits)
    outbox = (await api_client.get("/api/v1/admin/outbox", headers=headers)).json()
    assert any(e["event_type"] == "membership.revoked" for e in outbox)
