"""Tests for authentication, JWT auth_epoch, refresh rotation, CSRF, and org isolation."""

from __future__ import annotations

from httpx import AsyncClient

from app.core.config import get_settings


async def _register_org_owner(
    client: AsyncClient,
    *,
    email: str,
    org_name: str,
    password: str = "EnterprisePass!2026",
) -> tuple[str, str, str]:
    resp = await client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": password,
            "full_name": "Test Owner",
            "organization_name": org_name,
        },
    )
    assert resp.status_code == 201, resp.text
    data = resp.json()
    return (
        data["access_token"],
        data["user"]["active_organization"]["id"],
        data["user"]["id"],
    )


async def test_register_login_refresh_and_reuse_revocation(api_client: AsyncClient) -> None:
    cfg = get_settings()
    token1, org_id, _ = await _register_org_owner(
        api_client,
        email="alice@acme.com",
        org_name="Acme Corp",
    )

    me_resp = await api_client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {token1}"},
    )
    assert me_resp.status_code == 200
    assert me_resp.json()["email"] == "alice@acme.com"
    assert me_resp.json()["active_organization"]["id"] == org_id
    assert me_resp.json()["active_organization"]["org_role"] == "owner"

    # Refresh without CSRF header must fail 403
    no_csrf = await api_client.post("/api/v1/auth/refresh")
    assert no_csrf.status_code == 403

    csrf_cookie = api_client.cookies.get(cfg.csrf_cookie_name)
    old_refresh = api_client.cookies.get(cfg.refresh_cookie_name)
    assert csrf_cookie and old_refresh

    # Valid refresh rotates token
    ref_resp = await api_client.post(
        "/api/v1/auth/refresh",
        headers={cfg.csrf_header_name: csrf_cookie, "X-Organization-ID": org_id},
    )
    assert ref_resp.status_code == 200
    new_access = ref_resp.json()["access_token"]
    assert new_access

    # Replay the old refresh token -> triggers family revocation + auth_epoch bump
    api_client.cookies.set(cfg.refresh_cookie_name, old_refresh)
    new_csrf = api_client.cookies.get(cfg.csrf_cookie_name) or csrf_cookie
    replay_resp = await api_client.post(
        "/api/v1/auth/refresh",
        headers={cfg.csrf_header_name: new_csrf},
    )
    assert replay_resp.status_code == 401
    assert replay_resp.json()["error"]["code"] == "REFRESH_TOKEN_REUSE_DETECTED"

    # Previously issued access token is now rejected because auth_epoch incremented
    revoked_me = await api_client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {new_access}"},
    )
    assert revoked_me.status_code == 401
    assert revoked_me.json()["error"]["code"] == "SESSION_REVOKED"


async def test_cross_organization_access_rejected(api_client: AsyncClient) -> None:
    token_a, org_a, _ = await _register_org_owner(
        api_client,
        email="owner-a@alpha.io",
        org_name="Alpha Org",
    )
    _, org_b, _ = await _register_org_owner(
        api_client,
        email="owner-b@beta.io",
        org_name="Beta Org",
    )

    ok_resp = await api_client.get(
        "/api/v1/organizations/current",
        headers={"Authorization": f"Bearer {token_a}", "X-Organization-ID": org_a},
    )
    assert ok_resp.status_code == 200
    assert ok_resp.json()["name"] == "Alpha Org"

    denied_resp = await api_client.get(
        "/api/v1/organizations/current",
        headers={"Authorization": f"Bearer {token_a}", "X-Organization-ID": org_b},
    )
    assert denied_resp.status_code == 403
    assert denied_resp.json()["error"]["code"] == "ORGANIZATION_ACCESS_DENIED"


async def test_list_my_organizations_returns_active_memberships(api_client: AsyncClient) -> None:
    token, org_id, _ = await _register_org_owner(
        api_client,
        email="multiorg@acme.com",
        org_name="Multi Org Alpha",
    )
    resp = await api_client.get(
        "/api/v1/organizations",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    orgs = resp.json()
    assert len(orgs) == 1
    assert orgs[0]["id"] == org_id
    assert orgs[0]["org_role"] == "owner"


async def test_non_owner_cannot_escalate_member_to_owner(
    db_session_factory: object,
) -> None:
    import uuid

    import pytest
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    from app.core.exceptions import DocuMindError
    from app.tenancy.schemas import OrganizationMemberUpdate
    from app.tenancy.service import update_organization_member

    factory: async_sessionmaker[AsyncSession] = db_session_factory  # type: ignore[assignment]
    async with factory() as session, session.begin():
        with pytest.raises(DocuMindError) as exc_info:
            # Verify guard triggers before/on role check when actor is admin
            from app.auth.models import User
            from app.tenancy.models import Organization, OrganizationMembership

            org = Organization(id=uuid.uuid4(), name="Esc Org", slug=f"esc-{uuid.uuid4().hex[:6]}")
            usr = User(
                id=uuid.uuid4(),
                email="adm@esc.io",
                password_hash="x",
                full_name="Adm",
                is_active=True,
            )
            session.add_all([org, usr])
            await session.flush()
            session.add(
                OrganizationMembership(
                    organization_id=org.id,
                    user_id=usr.id,
                    org_role="admin",
                    status="active",
                )
            )
            await session.flush()
            await update_organization_member(
                session,
                org.id,
                usr.id,
                OrganizationMemberUpdate(org_role="owner"),
                actor_org_role="admin",
            )
        assert exc_info.value.code == "OWNER_PRIVILEGE_REQUIRED"


async def test_login_unknown_email_executes_password_verify(
    api_client: AsyncClient,
    monkeypatch: object,
) -> None:
    import app.auth.service as auth_service

    calls = 0
    orig_verify = auth_service.verify_password

    def _counting_verify(pw: str, ph: str) -> bool:
        nonlocal calls
        calls += 1
        return orig_verify(pw, ph)

    monkeypatch.setattr(auth_service, "verify_password", _counting_verify)  # type: ignore[attr-defined]
    resp = await api_client.post(
        "/api/v1/auth/login",
        json={"email": "nonexistent@acme.com", "password": "SomePassword!123"},
    )
    assert resp.status_code == 401
    assert calls == 1


async def test_refresh_rejects_malformed_organization_header(api_client: AsyncClient) -> None:
    cfg = get_settings()
    await _register_org_owner(
        api_client,
        email="refresh-bad-org@acme.com",
        org_name="Refresh Bad Org",
    )
    csrf_cookie = api_client.cookies.get(cfg.csrf_cookie_name)
    assert csrf_cookie

    resp = await api_client.post(
        "/api/v1/auth/refresh",
        headers={cfg.csrf_header_name: csrf_cookie, "X-Organization-ID": "not-a-uuid"},
    )
    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "INVALID_ORGANIZATION_ID"


async def test_tenant_principal_decodes_jwt_only_once(
    api_client: AsyncClient,
    monkeypatch: object,
) -> None:
    import app.auth.dependencies as auth_deps

    token, org_id, _ = await _register_org_owner(
        api_client,
        email="single-decode@acme.com",
        org_name="Single Decode Org",
    )

    calls = 0
    original_decode = auth_deps.decode_access_token

    def _counting_decode(tok: str) -> dict[str, object]:
        nonlocal calls
        calls += 1
        return original_decode(tok)

    monkeypatch.setattr(auth_deps, "decode_access_token", _counting_decode)  # type: ignore[attr-defined]

    resp = await api_client.get(
        "/api/v1/organizations/current",
        headers={"Authorization": f"Bearer {token}", "X-Organization-ID": org_id},
    )
    assert resp.status_code == 200
    assert calls == 1


async def test_cannot_demote_or_suspend_last_owner(api_client: AsyncClient) -> None:
    token, org_id, user_id = await _register_org_owner(
        api_client,
        email="last-owner@acme.com",
        org_name="Last Owner Org",
    )
    headers = {"Authorization": f"Bearer {token}", "X-Organization-ID": org_id}

    demote = await api_client.patch(
        f"/api/v1/organizations/current/members/{user_id}",
        headers=headers,
        json={"org_role": "admin"},
    )
    assert demote.status_code == 409
    assert demote.json()["error"]["code"] == "LAST_OWNER_REQUIRED"

    suspend = await api_client.patch(
        f"/api/v1/organizations/current/members/{user_id}",
        headers=headers,
        json={"status": "suspended"},
    )
    assert suspend.status_code == 409
    assert suspend.json()["error"]["code"] == "LAST_OWNER_REQUIRED"


async def test_organization_members_pagination(api_client: AsyncClient) -> None:
    token, org_id, _ = await _register_org_owner(
        api_client,
        email="orgpage@acme.com",
        org_name="Org Page",
    )
    headers = {"Authorization": f"Bearer {token}", "X-Organization-ID": org_id}

    page1 = await api_client.get(
        "/api/v1/organizations/current/members?limit=1&offset=0",
        headers=headers,
    )
    assert page1.status_code == 200
    assert len(page1.json()) == 1

    page2 = await api_client.get(
        "/api/v1/organizations/current/members?limit=1&offset=1",
        headers=headers,
    )
    assert page2.status_code == 200
    assert page2.json() == []


async def test_organization_update_records_audit_event(api_client: AsyncClient) -> None:
    token, org_id, user_id = await _register_org_owner(
        api_client,
        email="org-audit@acme.com",
        org_name="Org Audit",
    )
    headers = {"Authorization": f"Bearer {token}", "X-Organization-ID": org_id}

    patch = await api_client.patch(
        "/api/v1/organizations/current",
        headers=headers,
        json={"name": "Org Audit Renamed"},
    )
    assert patch.status_code == 200

    logs = await api_client.get("/api/v1/admin/audit-logs", headers=headers)
    assert logs.status_code == 200
    events = [e for e in logs.json() if e["action"] == "organization.updated"]
    assert len(events) == 1
    assert events[0]["actor_id"] == user_id
    assert events[0]["details"]["name"] == "Org Audit Renamed"


def test_register_rejects_whitespace_only_password() -> None:
    import pytest
    from pydantic import ValidationError

    from app.auth.schemas import RegisterRequest

    with pytest.raises(ValidationError, match="whitespace-only"):
        RegisterRequest(
            email="blankpass@acme.com",
            password="            ",
            full_name="Blank Pass",
            organization_name="Blank Pass Org",
        )


async def test_change_password_revokes_prior_access_token(api_client: AsyncClient) -> None:
    token, _, _ = await _register_org_owner(
        api_client,
        email="changepw@acme.com",
        org_name="ChangePW Org",
        password="OldPassword!2026",
    )

    resp = await api_client.post(
        "/api/v1/auth/change-password",
        headers={"Authorization": f"Bearer {token}"},
        json={"current_password": "OldPassword!2026", "new_password": "NewPassword!2026"},
    )
    assert resp.status_code == 204

    old_me = await api_client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert old_me.status_code == 401
    assert old_me.json()["error"]["code"] == "SESSION_REVOKED"

    login = await api_client.post(
        "/api/v1/auth/login",
        json={"email": "changepw@acme.com", "password": "NewPassword!2026"},
    )
    assert login.status_code == 200


async def test_leave_organization_rejects_last_owner(api_client: AsyncClient) -> None:
    token, org_id, _ = await _register_org_owner(
        api_client,
        email="leave-owner@acme.com",
        org_name="Leave Org",
    )
    resp = await api_client.post(
        "/api/v1/organizations/current/leave",
        headers={"Authorization": f"Bearer {token}", "X-Organization-ID": org_id},
    )
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "LAST_OWNER_REQUIRED"


async def test_organization_settings_json_merges_keys(api_client: AsyncClient) -> None:
    token, org_id, _ = await _register_org_owner(
        api_client,
        email="settings-merge@acme.com",
        org_name="Settings Merge",
    )
    headers = {"Authorization": f"Bearer {token}", "X-Organization-ID": org_id}

    first = await api_client.patch(
        "/api/v1/organizations/current",
        headers=headers,
        json={"settings_json": {"retention_days": 90, "sso_enabled": False}},
    )
    assert first.status_code == 200

    second = await api_client.patch(
        "/api/v1/organizations/current",
        headers=headers,
        json={"settings_json": {"sso_enabled": True}},
    )
    assert second.status_code == 200
    assert second.json()["settings_json"] == {"retention_days": 90, "sso_enabled": True}
