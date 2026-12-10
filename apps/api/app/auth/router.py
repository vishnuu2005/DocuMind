"""Authentication REST endpoints (/auth/register, /login, /refresh, /logout, /me)."""

from __future__ import annotations

from uuid import UUID

import jwt
from fastapi import APIRouter, Depends, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user, verify_csrf_for_cookie_mutation
from app.auth.models import User
from app.auth.schemas import (
    ChangePasswordRequest,
    LoginRequest,
    OrganizationSummary,
    RegisterRequest,
    TokenResponse,
    UserSummary,
)
from app.auth.service import (
    authenticate_user,
    change_user_password,
    register_user_and_org,
    revoke_refresh_token_family,
    rotate_refresh_token,
)
from app.core.config import get_settings
from app.core.database import get_db_session, set_tenant_context
from app.core.exceptions import DocuMindError
from app.core.security import decode_access_token, generate_opaque_token
from app.tenancy.models import Organization, OrganizationMembership

_bearer = HTTPBearer(auto_error=False)

router = APIRouter(prefix="/auth", tags=["auth"])


def _set_auth_cookies(response: Response, refresh_token: str) -> None:
    cfg = get_settings()
    max_age = cfg.refresh_token_expire_days * 86400
    response.set_cookie(
        key=cfg.refresh_cookie_name,
        value=refresh_token,
        httponly=True,
        secure=cfg.cookie_secure,
        samesite=cfg.cookie_samesite,
        max_age=max_age,
        path="/",
    )
    response.set_cookie(
        key=cfg.csrf_cookie_name,
        value=generate_opaque_token(),
        httponly=False,
        secure=cfg.cookie_secure,
        samesite=cfg.cookie_samesite,
        max_age=max_age,
        path="/",
    )


def _clear_auth_cookies(response: Response) -> None:
    cfg = get_settings()
    response.delete_cookie(cfg.refresh_cookie_name, path="/")
    response.delete_cookie(cfg.csrf_cookie_name, path="/")


@router.post(
    "/register",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register user and organization",
    description=(
        "Create a new user account, provision a tenant organization, and issue auth cookies."
    ),
)
async def register(
    payload: RegisterRequest,
    response: Response,
    session: AsyncSession = Depends(get_db_session),
) -> TokenResponse:
    token_resp, raw_refresh = await register_user_and_org(session, payload)
    _set_auth_cookies(response, raw_refresh)
    return token_resp


@router.post(
    "/login",
    response_model=TokenResponse,
    summary="Authenticate user",
    description=(
        "Verify email/password credentials and return an access token with refresh/CSRF cookies."
    ),
)
async def login(
    payload: LoginRequest,
    response: Response,
    session: AsyncSession = Depends(get_db_session),
) -> TokenResponse:
    token_resp, raw_refresh = await authenticate_user(session, payload)
    _set_auth_cookies(response, raw_refresh)
    return token_resp


@router.post(
    "/refresh",
    response_model=TokenResponse,
    summary="Rotate refresh token",
    description=(
        "Validate CSRF + refresh cookie, rotate the refresh token, and issue a new access token."
    ),
)
async def refresh(
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_db_session),
) -> TokenResponse:
    verify_csrf_for_cookie_mutation(request)
    cfg = get_settings()
    raw_refresh = request.cookies.get(cfg.refresh_cookie_name)
    if not raw_refresh:
        raise DocuMindError(
            status_code=401,
            code="MISSING_REFRESH_TOKEN",
            message="Refresh cookie is missing.",
        )

    header_org = request.headers.get("X-Organization-ID")
    org_uuid: UUID | None = None
    if header_org:
        try:
            org_uuid = UUID(header_org)
        except ValueError as exc:
            raise DocuMindError(
                status_code=400,
                code="INVALID_ORGANIZATION_ID",
                message="Organization identifier must be a valid UUID.",
            ) from exc
    token_resp, new_refresh = await rotate_refresh_token(
        session,
        raw_refresh_token=raw_refresh,
        requested_org_id=org_uuid,
    )
    _set_auth_cookies(response, new_refresh)
    return token_resp


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Sign out and revoke session",
    description="Revoke the active refresh token family and clear authentication cookies.",
)
async def logout(
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_db_session),
) -> Response:
    verify_csrf_for_cookie_mutation(request)
    cfg = get_settings()
    raw_refresh = request.cookies.get(cfg.refresh_cookie_name)
    await revoke_refresh_token_family(session, raw_refresh)
    _clear_auth_cookies(response)
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.get(
    "/me",
    response_model=UserSummary,
    summary="Get current user profile",
    description=(
        "Return the authenticated user summary and active organization "
        "from the validated Bearer access token."
    ),
)
async def me(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> UserSummary:
    header_org = request.headers.get("X-Organization-ID")
    token_org: str | None = None
    if not header_org and credentials is not None:
        try:
            token_org = decode_access_token(credentials.credentials).get("org_id")
        except jwt.PyJWTError:
            token_org = None

    raw_org = header_org or token_org
    active_org: OrganizationSummary | None = None
    if raw_org:
        try:
            org_id = UUID(str(raw_org))
        except ValueError:
            org_id = None
        if org_id is not None:
            await set_tenant_context(session, org_id)
            row = (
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
            if row is not None:
                membership, org = row
                active_org = OrganizationSummary(
                    id=org.id,
                    name=org.name,
                    slug=org.slug,
                    org_role=membership.org_role,
                )
    return UserSummary(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        is_active=user.is_active,
        active_organization=active_org,
    )


@router.post("/change-password", status_code=status.HTTP_204_NO_CONTENT)
async def change_password(
    payload: ChangePasswordRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> None:
    """Update the authenticated user's password and revoke prior sessions."""
    await change_user_password(
        session,
        user=user,
        current_password=payload.current_password,
        new_password=payload.new_password,
    )
