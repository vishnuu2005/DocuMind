"""Authentication FastAPI dependencies with auth_epoch and tenant context verification."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import UUID

import jwt
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.models import User
from app.core.config import get_settings
from app.core.database import get_db_session, set_tenant_context
from app.core.exceptions import DocuMindError
from app.core.security import constant_time_compare, decode_access_token
from app.tenancy.models import Organization, OrganizationMembership

_bearer = HTTPBearer(auto_error=False)


@dataclass(slots=True)
class AuthPrincipal:
    user: User
    organization_id: UUID | None
    org_role: str | None


async def _authenticate_bearer(
    credentials: HTTPAuthorizationCredentials | None,
    session: AsyncSession,
) -> tuple[User, dict[str, Any]]:
    """Decode Bearer JWT once and validate user active status and auth_epoch."""
    if credentials is None or not credentials.credentials:
        raise DocuMindError(
            status_code=401,
            code="AUTHENTICATION_REQUIRED",
            message="Valid Bearer token is required.",
        )
    try:
        payload = decode_access_token(credentials.credentials)
        user_id = UUID(str(payload["sub"]))
        token_epoch = int(payload["auth_epoch"])
    except (jwt.PyJWTError, ValueError, KeyError) as exc:
        raise DocuMindError(
            status_code=401,
            code="INVALID_ACCESS_TOKEN",
            message="Access token is invalid or expired.",
        ) from exc

    user = (await session.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    if user is None or not user.is_active or user.erased_at is not None:
        raise DocuMindError(
            status_code=401,
            code="USER_INACTIVE",
            message="User account is inactive or erased.",
        )
    if user.auth_epoch != token_epoch:
        raise DocuMindError(
            status_code=401,
            code="SESSION_REVOKED",
            message="Session has been invalidated. Please sign in again.",
        )
    return user, payload


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    session: AsyncSession = Depends(get_db_session),
) -> User:
    """Validate Bearer JWT, active status, and auth_epoch against database."""
    user, _ = await _authenticate_bearer(credentials, session)
    return user


async def get_tenant_principal(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    session: AsyncSession = Depends(get_db_session),
) -> AuthPrincipal:
    """Resolve authenticated user, target organization, active org membership, and RLS context."""
    user, payload = await _authenticate_bearer(credentials, session)

    header_org = request.headers.get("X-Organization-ID")
    token_org = payload.get("org_id")

    raw_org = header_org or token_org
    if not raw_org:
        raise DocuMindError(
            status_code=400,
            code="ORGANIZATION_CONTEXT_REQUIRED",
            message="Active organization context is required.",
        )
    try:
        org_id = UUID(str(raw_org))
    except ValueError as exc:
        raise DocuMindError(
            status_code=400,
            code="INVALID_ORGANIZATION_ID",
            message="Organization identifier must be a valid UUID.",
        ) from exc

    await set_tenant_context(session, org_id)

    membership = (
        await session.execute(
            select(OrganizationMembership, Organization)
            .join(Organization, Organization.id == OrganizationMembership.organization_id)
            .where(
                OrganizationMembership.organization_id == org_id,
                OrganizationMembership.user_id == user.id,
                OrganizationMembership.status == "active",
            )
        )
    ).first()

    if membership is None:
        raise DocuMindError(
            status_code=403,
            code="ORGANIZATION_ACCESS_DENIED",
            message="You are not an active member of this organization.",
        )

    org_member: OrganizationMembership = membership[0]
    return AuthPrincipal(
        user=user,
        organization_id=org_id,
        org_role=org_member.org_role,
    )


def verify_csrf_for_cookie_mutation(request: Request) -> None:
    """Enforce double-submit CSRF token check for cookie-authenticated mutations (ADR-009)."""
    cfg = get_settings()
    cookie_csrf = request.cookies.get(cfg.csrf_cookie_name)
    header_csrf = request.headers.get(cfg.csrf_header_name)
    if not cookie_csrf or not header_csrf or not constant_time_compare(cookie_csrf, header_csrf):
        raise DocuMindError(
            status_code=403,
            code="CSRF_VALIDATION_FAILED",
            message="Missing or invalid CSRF token.",
        )
