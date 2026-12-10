"""User profile and organization invitation endpoints."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit_event
from app.auth.dependencies import AuthPrincipal, get_current_user
from app.auth.models import User
from app.auth.schemas import UserSummary
from app.core.database import get_db_session
from app.core.exceptions import DocuMindError, build_error_payload
from app.core.security import generate_opaque_token, hash_token
from app.rbac.dependencies import require_org_permission
from app.tenancy.models import Organization, OrganizationMembership
from app.users.models import Invitation

router = APIRouter(tags=["users", "invitations"])


class UserProfileUpdate(BaseModel):
    full_name: str = Field(min_length=2, max_length=200)


class CreateInvitationRequest(BaseModel):
    email: EmailStr
    org_role: Literal["admin", "member"] = "member"
    expires_in_hours: int = Field(default=72, ge=1, le=336)


class InvitationOut(BaseModel):
    id: UUID
    organization_id: UUID
    email: str
    org_role: str
    status: str
    expires_at: datetime


class InvitationCreatedOut(InvitationOut):
    invite_token: str


class AcceptInvitationRequest(BaseModel):
    token: str = Field(min_length=16, max_length=256)


@router.get(
    "/users/me",
    response_model=UserSummary,
    summary="Get user profile",
    description="Return the authenticated user's profile summary.",
)
async def get_profile(user: User = Depends(get_current_user)) -> UserSummary:
    return UserSummary(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        is_active=user.is_active,
        active_organization=None,
    )


@router.patch(
    "/users/me",
    response_model=UserSummary,
    summary="Update user profile",
    description="Update the authenticated user's display name.",
)
async def update_profile(
    payload: UserProfileUpdate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> UserSummary:
    user.full_name = payload.full_name.strip()
    await session.flush()
    return UserSummary(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        is_active=user.is_active,
        active_organization=None,
    )


@router.get(
    "/organizations/current/invitations",
    response_model=list[InvitationOut],
    summary="List organization invitations",
    description="List invitations for the active organization (requires org:manage).",
)
async def list_invitations(
    status_filter: Literal["pending", "accepted", "revoked", "expired"] | None = Query(
        default=None, alias="status"
    ),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    principal: AuthPrincipal = Depends(require_org_permission("org:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> list[InvitationOut]:
    assert principal.organization_id is not None
    stmt = select(Invitation).where(Invitation.organization_id == principal.organization_id)
    if status_filter is not None:
        stmt = stmt.where(Invitation.status == status_filter)
    rows = (
        await session.execute(
            stmt.order_by(Invitation.created_at.desc()).limit(limit).offset(offset)
        )
    ).scalars().all()
    return [
        InvitationOut(
            id=inv.id,
            organization_id=inv.organization_id,
            email=inv.email,
            org_role=inv.org_role,
            status=inv.status,
            expires_at=inv.expires_at,
        )
        for inv in rows
    ]


@router.post(
    "/organizations/current/invitations",
    response_model=InvitationCreatedOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create organization invitation",
    description="Issue a single-use invitation token for an email address (requires org:manage).",
)
async def create_invitation(
    payload: CreateInvitationRequest,
    principal: AuthPrincipal = Depends(require_org_permission("org:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> InvitationCreatedOut:
    assert principal.organization_id is not None
    normalized_email = payload.email.strip().lower()
    raw_token = generate_opaque_token()
    inv = Invitation(
        organization_id=principal.organization_id,
        email=normalized_email,
        org_role=payload.org_role,
        token_hash=hash_token(raw_token),
        status="pending",
        invited_by_user_id=principal.user.id,
        expires_at=datetime.now(UTC) + timedelta(hours=payload.expires_in_hours),
    )
    session.add(inv)
    await session.flush()
    await record_audit_event(
        session,
        organization_id=principal.organization_id,
        actor_id=principal.user.id,
        action="invitation.created",
        resource_type="invitation",
        resource_id=inv.id,
        details={"org_role": inv.org_role},
    )
    await session.flush()
    return InvitationCreatedOut(
        id=inv.id,
        organization_id=inv.organization_id,
        email=inv.email,
        org_role=inv.org_role,
        status=inv.status,
        expires_at=inv.expires_at,
        invite_token=raw_token,
    )


@router.delete(
    "/organizations/current/invitations/{invitation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def revoke_invitation(
    invitation_id: UUID,
    principal: AuthPrincipal = Depends(require_org_permission("org:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> None:
    assert principal.organization_id is not None
    inv = (
        await session.execute(
            select(Invitation).where(
                Invitation.id == invitation_id,
                Invitation.organization_id == principal.organization_id,
            )
        )
    ).scalar_one_or_none()
    if inv is None:
        raise DocuMindError(
            status_code=404,
            code="INVITATION_NOT_FOUND",
            message="Invitation not found.",
        )
    if inv.status != "pending":
        raise DocuMindError(
            status_code=409,
            code="INVITATION_NOT_PENDING",
            message="Only pending invitations can be revoked.",
        )
    inv.status = "revoked"
    await session.flush()


@router.post(
    "/invitations/accept",
    status_code=status.HTTP_200_OK,
    response_model=None,
    summary="Accept organization invitation",
    description="Validate an invitation token and add the signed-in user to the organization.",
)
async def accept_invitation(
    payload: AcceptInvitationRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, str] | JSONResponse:
    token_hash = hash_token(payload.token)
    inv = (
        await session.execute(select(Invitation).where(Invitation.token_hash == token_hash))
    ).scalar_one_or_none()
    if inv is None or inv.status != "pending":
        raise DocuMindError(
            status_code=404,
            code="INVITATION_INVALID",
            message="Invitation is invalid or no longer active.",
        )

    now = datetime.now(UTC)
    exp = inv.expires_at.replace(tzinfo=UTC) if inv.expires_at.tzinfo is None else inv.expires_at
    if exp <= now:
        inv.status = "expired"
        await session.flush()
        return JSONResponse(
            status_code=410,
            content=build_error_payload(
                code="INVITATION_EXPIRED",
                message="Invitation has expired.",
            ),
        )

    if inv.email.strip().lower() != user.email.strip().lower():
        raise DocuMindError(
            status_code=403,
            code="INVITATION_EMAIL_MISMATCH",
            message="Invitation email does not match your signed-in account.",
        )

    existing_member = (
        await session.execute(
            select(OrganizationMembership).where(
                OrganizationMembership.organization_id == inv.organization_id,
                OrganizationMembership.user_id == user.id,
            )
        )
    ).scalar_one_or_none()
    if existing_member is not None:
        if existing_member.status == "suspended":
            raise DocuMindError(
                status_code=403,
                code="MEMBER_SUSPENDED",
                message="Your membership in this organization is suspended.",
            )
    else:
        session.add(
            OrganizationMembership(
                organization_id=inv.organization_id,
                user_id=user.id,
                org_role=inv.org_role,
                status="active",
            )
        )
        await session.execute(
            update(Organization)
            .where(Organization.id == inv.organization_id)
            .values(org_perm_epoch=Organization.org_perm_epoch + 1)
        )

    inv.status = "accepted"
    inv.accepted_at = now
    await record_audit_event(
        session,
        organization_id=inv.organization_id,
        actor_id=user.id,
        action="invitation.accepted",
        resource_type="invitation",
        resource_id=inv.id,
        details={"org_role": inv.org_role},
    )
    await session.flush()
    return {"status": "accepted", "organization_id": str(inv.organization_id)}
