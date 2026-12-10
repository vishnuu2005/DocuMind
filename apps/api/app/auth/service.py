"""Authentication business logic: registration, login, refresh rotation & family revocation."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.models import RefreshToken, User
from app.auth.schemas import (
    LoginRequest,
    OrganizationSummary,
    RegisterRequest,
    TokenResponse,
    UserSummary,
)
from app.core.config import get_settings
from app.core.database import set_tenant_context
from app.core.exceptions import DocuMindError
from app.core.models import uuid7
from app.core.security import (
    create_access_token,
    generate_opaque_token,
    hash_password,
    hash_token,
    verify_password,
)
from app.tenancy.models import Organization, OrganizationMembership

_SLUG_RE = re.compile(r"[^a-z0-9]+")
_DUMMY_PASSWORD_HASH = hash_password("documind-timing-mitigation-dummy-secret")


def slugify_org_name(name: str) -> str:
    base = _SLUG_RE.sub("-", name.strip().lower()).strip("-") or "org"
    return f"{base[:90]}-{uuid7().hex[:6]}"


async def _issue_refresh_token(
    session: AsyncSession,
    *,
    user_id: UUID,
    family_id: UUID | None = None,
) -> tuple[RefreshToken, str]:
    cfg = get_settings()
    raw_token = generate_opaque_token()
    token_row = RefreshToken(
        user_id=user_id,
        family_id=family_id or uuid7(),
        token_hash=hash_token(raw_token),
        expires_at=datetime.now(UTC) + timedelta(days=cfg.refresh_token_expire_days),
    )
    session.add(token_row)
    await session.flush()
    return token_row, raw_token


def _build_token_response(
    *,
    user: User,
    org: Organization | None,
    org_role: str | None,
) -> TokenResponse:
    cfg = get_settings()
    org_summary = (
        OrganizationSummary(
            id=org.id,
            name=org.name,
            slug=org.slug,
            org_role=org_role or "member",
        )
        if org is not None
        else None
    )
    access_token = create_access_token(
        user_id=user.id,
        auth_epoch=user.auth_epoch,
        organization_id=org.id if org is not None else None,
        settings=cfg,
    )
    return TokenResponse(
        access_token=access_token,
        expires_in=cfg.access_token_expire_minutes * 60,
        user=UserSummary(
            id=user.id,
            email=user.email,
            full_name=user.full_name,
            is_active=user.is_active,
            active_organization=org_summary,
        ),
    )


async def register_user_and_org(
    session: AsyncSession,
    payload: RegisterRequest,
) -> tuple[TokenResponse, str]:
    """Create user, initial organization, owner membership, and refresh token."""
    normalized_email = payload.email.strip().lower()
    existing = (
        await session.execute(select(User).where(User.email == normalized_email))
    ).scalar_one_or_none()
    if existing is not None:
        raise DocuMindError(
            status_code=409,
            code="EMAIL_ALREADY_REGISTERED",
            message="An account with this email already exists.",
        )

    user = User(
        email=normalized_email,
        password_hash=hash_password(payload.password),
        full_name=payload.full_name.strip(),
        is_active=True,
        auth_epoch=1,
    )
    session.add(user)
    await session.flush()

    org = Organization(
        name=payload.organization_name.strip(),
        slug=slugify_org_name(payload.organization_name),
        org_perm_epoch=1,
        settings_json={},
    )
    session.add(org)
    await session.flush()

    await set_tenant_context(session, org.id)
    membership = OrganizationMembership(
        organization_id=org.id,
        user_id=user.id,
        org_role="owner",
        status="active",
    )
    session.add(membership)
    _, raw_refresh = await _issue_refresh_token(session, user_id=user.id)

    from app.audit.service import record_audit_event

    await record_audit_event(
        session,
        organization_id=org.id,
        actor_id=user.id,
        action="organization.created",
        resource_type="organization",
        resource_id=org.id,
    )

    return _build_token_response(user=user, org=org, org_role="owner"), raw_refresh


async def authenticate_user(
    session: AsyncSession,
    payload: LoginRequest,
) -> tuple[TokenResponse, str]:
    """Authenticate credentials and return access token + raw refresh token."""
    normalized_email = payload.email.strip().lower()
    user = (
        await session.execute(select(User).where(User.email == normalized_email))
    ).scalar_one_or_none()
    candidate_hash = user.password_hash if user and user.password_hash else _DUMMY_PASSWORD_HASH
    password_ok = verify_password(payload.password, candidate_hash)
    if user is None or not user.password_hash or not password_ok:
        raise DocuMindError(
            status_code=401,
            code="INVALID_CREDENTIALS",
            message="Invalid email or password.",
        )
    if not user.is_active or user.erased_at is not None:
        raise DocuMindError(
            status_code=403,
            code="USER_INACTIVE",
            message="User account is disabled.",
        )

    user.last_login_at = datetime.now(UTC)

    org, org_role = await _resolve_user_org(
        session, user_id=user.id, requested_org_id=payload.organization_id
    )
    _, raw_refresh = await _issue_refresh_token(session, user_id=user.id)
    return _build_token_response(user=user, org=org, org_role=org_role), raw_refresh


async def _resolve_user_org(
    session: AsyncSession,
    *,
    user_id: UUID,
    requested_org_id: UUID | None = None,
) -> tuple[Organization | None, str | None]:
    if requested_org_id is not None:
        await set_tenant_context(session, requested_org_id)
        row = (
            await session.execute(
                select(Organization, OrganizationMembership.org_role)
                .join(
                    OrganizationMembership,
                    OrganizationMembership.organization_id == Organization.id,
                )
                .where(
                    Organization.id == requested_org_id,
                    OrganizationMembership.user_id == user_id,
                    OrganizationMembership.status == "active",
                )
            )
        ).first()
        if row is None:
            raise DocuMindError(
                status_code=403,
                code="ORGANIZATION_ACCESS_DENIED",
                message="You are not an active member of the requested organization.",
            )
        return row[0], row[1]

    # Lookup initial membership if no org specified (global auth lookup)
    row = (
        await session.execute(
            select(Organization, OrganizationMembership.org_role)
            .join(
                OrganizationMembership,
                OrganizationMembership.organization_id == Organization.id,
            )
            .where(
                OrganizationMembership.user_id == user_id,
                OrganizationMembership.status == "active",
            )
            .limit(1)
        )
    ).first()
    if row is None:
        return None, None
    return row[0], row[1]


async def rotate_refresh_token(
    session: AsyncSession,
    *,
    raw_refresh_token: str,
    requested_org_id: UUID | None = None,
) -> tuple[TokenResponse, str]:
    """Rotate refresh token; revoke entire family + bump auth_epoch on reuse detection."""
    token_hash = hash_token(raw_refresh_token)
    stmt = select(RefreshToken).where(RefreshToken.token_hash == token_hash)
    if session.bind is not None and session.bind.dialect.name == "postgresql":
        stmt = stmt.with_for_update()
    token_row = (await session.execute(stmt)).scalar_one_or_none()

    if token_row is None:
        raise DocuMindError(
            status_code=401,
            code="INVALID_REFRESH_TOKEN",
            message="Refresh token is invalid.",
        )

    now = datetime.now(UTC)
    if token_row.revoked_at is not None or token_row.replaced_by_id is not None:
        # Refresh token reuse detected -> revoke entire token family and bump auth_epoch
        await session.execute(
            update(RefreshToken)
            .where(
                RefreshToken.family_id == token_row.family_id,
                RefreshToken.revoked_at.is_(None),
            )
            .values(revoked_at=now)
        )
        await session.execute(
            update(User)
            .where(User.id == token_row.user_id)
            .values(auth_epoch=User.auth_epoch + 1)
        )
        await session.commit()
        raise DocuMindError(
            status_code=401,
            code="REFRESH_TOKEN_REUSE_DETECTED",
            message="Refresh token reuse detected. All sessions in this family were revoked.",
        )

    expires_at = token_row.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)
    if expires_at <= now:
        token_row.revoked_at = now
        await session.commit()
        raise DocuMindError(
            status_code=401,
            code="REFRESH_TOKEN_EXPIRED",
            message="Refresh token has expired.",
        )

    user = (
        await session.execute(select(User).where(User.id == token_row.user_id))
    ).scalar_one_or_none()
    if user is None or not user.is_active or user.erased_at is not None:
        raise DocuMindError(
            status_code=401,
            code="USER_INACTIVE",
            message="User account is inactive.",
        )

    new_row, new_raw = await _issue_refresh_token(
        session,
        user_id=user.id,
        family_id=token_row.family_id,
    )
    token_row.revoked_at = now
    token_row.replaced_by_id = new_row.id

    org, org_role = await _resolve_user_org(
        session, user_id=user.id, requested_org_id=requested_org_id
    )
    return _build_token_response(user=user, org=org, org_role=org_role), new_raw


async def revoke_refresh_token_family(session: AsyncSession, raw_refresh_token: str | None) -> None:
    """Revoke active tokens in the family on logout."""
    if not raw_refresh_token:
        return
    token_hash = hash_token(raw_refresh_token)
    stmt = select(RefreshToken).where(RefreshToken.token_hash == token_hash)
    if session.bind is not None and session.bind.dialect.name == "postgresql":
        stmt = stmt.with_for_update()
    token_row = (await session.execute(stmt)).scalar_one_or_none()
    if token_row is None:
        return
    await session.execute(
        update(RefreshToken)
        .where(
            RefreshToken.family_id == token_row.family_id,
            RefreshToken.revoked_at.is_(None),
        )
        .values(revoked_at=datetime.now(UTC))
    )


async def change_user_password(
    session: AsyncSession,
    *,
    user: User,
    current_password: str,
    new_password: str,
) -> None:
    """Verify current password, update hash, bump auth_epoch, and revoke refresh tokens."""
    if not user.password_hash or not verify_password(current_password, user.password_hash):
        raise DocuMindError(
            status_code=401,
            code="INVALID_CREDENTIALS",
            message="Current password is incorrect.",
        )
    user.password_hash = hash_password(new_password)
    user.auth_epoch += 1
    await session.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=datetime.now(UTC))
    )
    await session.flush()
