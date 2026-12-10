"""Tests for invitations, user profile, and private S3 storage key layouts."""

from __future__ import annotations

import uuid
from unittest.mock import MagicMock

from httpx import AsyncClient

from app.core.storage import S3StorageClient, build_quarantine_key, build_vault_key


async def test_invitation_lifecycle_and_email_enforcement(api_client: AsyncClient) -> None:
    owner = await api_client.post(
        "/api/v1/auth/register",
        json={
            "email": "boss@org.io",
            "password": "StrongPassword!123",
            "full_name": "Boss User",
            "organization_name": "Org IO",
        },
    )
    owner_token = owner.json()["access_token"]
    org_id = owner.json()["user"]["active_organization"]["id"]

    inv_resp = await api_client.post(
        "/api/v1/organizations/current/invitations",
        headers={"Authorization": f"Bearer {owner_token}", "X-Organization-ID": org_id},
        json={"email": "invitee@org.io", "org_role": "member"},
    )
    assert inv_resp.status_code == 201
    invite_token = inv_resp.json()["invite_token"]

    # Register a separate user with different email -> acceptance must be denied
    wrong_user = await api_client.post(
        "/api/v1/auth/register",
        json={
            "email": "other@org.io",
            "password": "StrongPassword!123",
            "full_name": "Other User",
            "organization_name": "Other Org",
        },
    )
    wrong_resp = await api_client.post(
        "/api/v1/invitations/accept",
        headers={"Authorization": f"Bearer {wrong_user.json()['access_token']}"},
        json={"token": invite_token},
    )
    assert wrong_resp.status_code == 403

    # Register matching invitee email and accept
    invitee = await api_client.post(
        "/api/v1/auth/register",
        json={
            "email": "invitee@org.io",
            "password": "StrongPassword!123",
            "full_name": "Invitee User",
            "organization_name": "Temp Org",
        },
    )
    invitee_token = invitee.json()["access_token"]
    accept_resp = await api_client.post(
        "/api/v1/invitations/accept",
        headers={"Authorization": f"Bearer {invitee_token}"},
        json={"token": invite_token},
    )
    assert accept_resp.status_code == 200
    assert accept_resp.json()["organization_id"] == org_id

    # Profile update
    prof = await api_client.patch(
        "/api/v1/users/me",
        headers={"Authorization": f"Bearer {invitee_token}"},
        json={"full_name": "Invitee Updated"},
    )
    assert prof.status_code == 200
    assert prof.json()["full_name"] == "Invitee Updated"

    logs = await api_client.get(
        "/api/v1/admin/audit-logs",
        headers={"Authorization": f"Bearer {owner_token}", "X-Organization-ID": org_id},
    )
    assert logs.status_code == 200
    actions = {e["action"] for e in logs.json()}
    assert "invitation.created" in actions
    assert "invitation.accepted" in actions


def test_storage_key_prefixes_and_promotion(monkeypatch: object) -> None:
    org_id, ws_id, doc_id, upload_id, obj_id = (uuid.uuid4() for _ in range(5))
    q_key = build_quarantine_key(organization_id=org_id, upload_id=upload_id, object_uuid=obj_id)
    v_key = build_vault_key(
        organization_id=org_id,
        workspace_id=ws_id,
        document_id=doc_id,
        version_number=2,
        object_uuid=obj_id,
    )
    assert q_key.startswith(f"quarantine/{org_id}/")
    assert v_key.startswith(f"vault/{org_id}/{ws_id}/{doc_id}/v2/")

    mock_boto = MagicMock()
    monkeypatch.setattr("app.core.storage.boto3.client", lambda *a, **kw: mock_boto)  # type: ignore[attr-defined]
    storage = S3StorageClient()
    storage.promote_to_vault(q_key, v_key)
    mock_boto.copy_object.assert_called_once()
    mock_boto.delete_object.assert_called_once_with(Bucket="documind-storage", Key=q_key)
    mock_body = MagicMock()
    mock_body.read.return_value = b"%PDF-1.7"
    mock_boto.get_object.return_value = {"Body": mock_body}
    assert storage.read_object_prefix(v_key, num_bytes=8) == b"%PDF-1.7"
    mock_body.close.assert_called_once()
    storage.delete_objects_batch([])
    mock_boto.delete_objects.assert_not_called()
    storage.delete_objects_batch([q_key, v_key])
    mock_boto.delete_objects.assert_called_once()


def test_validate_upload_metadata() -> None:
    import pytest

    from app.core.exceptions import DocuMindError
    from app.core.storage import validate_upload_metadata

    validate_upload_metadata(content_type="application/pdf", size_bytes=1024)
    with pytest.raises(DocuMindError) as bad_mime:
        validate_upload_metadata(content_type="application/x-msdownload", size_bytes=100)
    assert bad_mime.value.status_code == 415

    with pytest.raises(DocuMindError) as empty_file:
        validate_upload_metadata(content_type="text/plain", size_bytes=0)
    assert empty_file.value.status_code == 400

    with pytest.raises(DocuMindError) as too_large:
        validate_upload_metadata(content_type="text/plain", size_bytes=200, max_bytes=100)
    assert too_large.value.status_code == 413


async def test_suspended_member_cannot_accept_invitation(api_client: AsyncClient) -> None:
    owner = await api_client.post(
        "/api/v1/auth/register",
        json={
            "email": "susp-owner@acme.com",
            "password": "StrongPassword!123",
            "full_name": "Susp Owner",
            "organization_name": "Susp Org",
        },
    )
    assert owner.status_code == 201
    owner_token = owner.json()["access_token"]
    org_id = owner.json()["user"]["active_organization"]["id"]
    owner_headers = {"Authorization": f"Bearer {owner_token}", "X-Organization-ID": org_id}

    inv1 = await api_client.post(
        "/api/v1/organizations/current/invitations",
        headers=owner_headers,
        json={"email": "susp-member@acme.com", "org_role": "member"},
    )
    assert inv1.status_code == 201
    tok1 = inv1.json()["invite_token"]

    member = await api_client.post(
        "/api/v1/auth/register",
        json={
            "email": "susp-member@acme.com",
            "password": "StrongPassword!123",
            "full_name": "Susp Member",
            "organization_name": "Personal Org",
        },
    )
    assert member.status_code == 201
    member_id = member.json()["user"]["id"]
    member_token = member.json()["access_token"]

    acc1 = await api_client.post(
        "/api/v1/invitations/accept",
        headers={"Authorization": f"Bearer {member_token}"},
        json={"token": tok1},
    )
    assert acc1.status_code == 200

    suspend_resp = await api_client.patch(
        f"/api/v1/organizations/current/members/{member_id}",
        headers=owner_headers,
        json={"status": "suspended"},
    )
    assert suspend_resp.status_code == 200

    inv2 = await api_client.post(
        "/api/v1/organizations/current/invitations",
        headers=owner_headers,
        json={"email": "susp-member@acme.com", "org_role": "member"},
    )
    assert inv2.status_code == 201
    tok2 = inv2.json()["invite_token"]

    acc2 = await api_client.post(
        "/api/v1/invitations/accept",
        headers={"Authorization": f"Bearer {member_token}"},
        json={"token": tok2},
    )
    assert acc2.status_code == 403
    assert acc2.json()["error"]["code"] == "MEMBER_SUSPENDED"


async def test_revoke_pending_invitation(api_client: AsyncClient) -> None:
    owner = await api_client.post(
        "/api/v1/auth/register",
        json={
            "email": "rev-owner@acme.com",
            "password": "StrongPassword!123",
            "full_name": "Rev Owner",
            "organization_name": "Rev Org",
        },
    )
    assert owner.status_code == 201
    token = owner.json()["access_token"]
    org_id = owner.json()["user"]["active_organization"]["id"]
    headers = {"Authorization": f"Bearer {token}", "X-Organization-ID": org_id}

    inv = await api_client.post(
        "/api/v1/organizations/current/invitations",
        headers=headers,
        json={"email": "pending@acme.com", "org_role": "member"},
    )
    assert inv.status_code == 201
    inv_id = inv.json()["id"]

    del_resp = await api_client.delete(
        f"/api/v1/organizations/current/invitations/{inv_id}",
        headers=headers,
    )
    assert del_resp.status_code == 204

    # Revoking an already-revoked invitation returns 409
    dup_del = await api_client.delete(
        f"/api/v1/organizations/current/invitations/{inv_id}",
        headers=headers,
    )
    assert dup_del.status_code == 409
    assert dup_del.json()["error"]["code"] == "INVITATION_NOT_PENDING"


async def test_list_invitations_pagination_and_status_filter(api_client: AsyncClient) -> None:
    owner = await api_client.post(
        "/api/v1/auth/register",
        json={
            "email": "invpage@acme.com",
            "password": "StrongPassword!123",
            "full_name": "Inv Page",
            "organization_name": "Inv Page Org",
        },
    )
    assert owner.status_code == 201
    headers = {
        "Authorization": f"Bearer {owner.json()['access_token']}",
        "X-Organization-ID": owner.json()["user"]["active_organization"]["id"],
    }

    for idx in range(3):
        resp = await api_client.post(
            "/api/v1/organizations/current/invitations",
            headers=headers,
            json={"email": f"u{idx}@acme.com", "org_role": "member"},
        )
        assert resp.status_code == 201

    page = await api_client.get(
        "/api/v1/organizations/current/invitations?status=pending&limit=2&offset=0",
        headers=headers,
    )
    assert page.status_code == 200
    assert len(page.json()) == 2

    accepted = await api_client.get(
        "/api/v1/organizations/current/invitations?status=accepted",
        headers=headers,
    )
    assert accepted.status_code == 200
    assert accepted.json() == []


async def test_expired_invitation_persists_expired_status(
    api_client: AsyncClient,
    db_session_factory: object,
) -> None:
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import update
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    from app.users.models import Invitation

    owner = await api_client.post(
        "/api/v1/auth/register",
        json={
            "email": "exp-owner@acme.com",
            "password": "StrongPassword!123",
            "full_name": "Exp Owner",
            "organization_name": "Exp Org",
        },
    )
    assert owner.status_code == 201
    owner_headers = {
        "Authorization": f"Bearer {owner.json()['access_token']}",
        "X-Organization-ID": owner.json()["user"]["active_organization"]["id"],
    }

    inv = await api_client.post(
        "/api/v1/organizations/current/invitations",
        headers=owner_headers,
        json={"email": "exp-user@acme.com", "org_role": "member"},
    )
    assert inv.status_code == 201
    inv_id = uuid.UUID(inv.json()["id"])
    inv_tok = inv.json()["invite_token"]

    factory: async_sessionmaker[AsyncSession] = db_session_factory  # type: ignore[assignment]
    async with factory() as session, session.begin():
        await session.execute(
            update(Invitation)
            .where(Invitation.id == inv_id)
            .values(expires_at=datetime.now(UTC) - timedelta(hours=1))
        )

    invitee = await api_client.post(
        "/api/v1/auth/register",
        json={
            "email": "exp-user@acme.com",
            "password": "StrongPassword!123",
            "full_name": "Exp User",
            "organization_name": "Exp User Org",
        },
    )
    assert invitee.status_code == 201

    acc = await api_client.post(
        "/api/v1/invitations/accept",
        headers={"Authorization": f"Bearer {invitee.json()['access_token']}"},
        json={"token": inv_tok},
    )
    assert acc.status_code == 410
    assert acc.json()["error"]["code"] == "INVITATION_EXPIRED"

    list_resp = await api_client.get(
        "/api/v1/organizations/current/invitations",
        headers=owner_headers,
    )
    assert list_resp.status_code == 200
    assert list_resp.json()[0]["status"] == "expired"
