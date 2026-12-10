"""Organization and membership REST endpoints."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import AuthPrincipal, get_current_user, get_tenant_principal
from app.auth.models import User
from app.auth.schemas import OrganizationSummary
from app.core.database import get_db_session
from app.rbac.dependencies import require_org_permission
from app.tenancy.models import Organization, OrganizationMembership
from app.tenancy.schemas import (
    OrganizationMemberOut,
    OrganizationMemberUpdate,
    OrganizationOut,
    OrganizationUpdate,
)
from app.tenancy.service import (
    get_current_organization,
    leave_organization,
    list_organization_members,
    remove_organization_member,
    update_organization,
    update_organization_member,
)

router = APIRouter(prefix="/organizations", tags=["organizations"])


@router.get(
    "",
    response_model=list[OrganizationSummary],
    summary="List user organizations",
    description="List active organizations the authenticated user belongs to.",
)
async def list_my_organizations(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> list[OrganizationSummary]:
    rows = (
        await session.execute(
            select(Organization, OrganizationMembership.org_role)
            .join(OrganizationMembership, OrganizationMembership.organization_id == Organization.id)
            .where(
                OrganizationMembership.user_id == user.id,
                OrganizationMembership.status == "active",
            )
        )
    ).all()
    return [
        OrganizationSummary(id=org.id, name=org.name, slug=org.slug, org_role=role)
        for org, role in rows
    ]


@router.get(
    "/current",
    response_model=OrganizationOut,
    summary="Get active organization",
    description="Return details and settings for the active tenant organization.",
)
async def get_organization_endpoint(
    principal: AuthPrincipal = Depends(require_org_permission("org:read")),
    session: AsyncSession = Depends(get_db_session),
) -> OrganizationOut:
    assert principal.organization_id is not None
    org = await get_current_organization(session, principal.organization_id)
    return OrganizationOut(
        id=org.id,
        name=org.name,
        slug=org.slug,
        org_perm_epoch=org.org_perm_epoch,
        settings_json=org.settings_json,
    )


@router.patch(
    "/current",
    response_model=OrganizationOut,
    summary="Update active organization",
    description="Update the active organization's name or settings (requires org:manage).",
)
async def patch_organization_endpoint(
    payload: OrganizationUpdate,
    principal: AuthPrincipal = Depends(require_org_permission("org:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> OrganizationOut:
    assert principal.organization_id is not None
    org = await update_organization(
        session,
        principal.organization_id,
        payload,
        actor_user_id=principal.user.id,
    )
    return OrganizationOut(
        id=org.id,
        name=org.name,
        slug=org.slug,
        org_perm_epoch=org.org_perm_epoch,
        settings_json=org.settings_json,
    )


@router.get(
    "/current/members",
    response_model=list[OrganizationMemberOut],
    summary="List organization members",
    description="List members of the active organization (requires org:read).",
)
async def list_members_endpoint(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    principal: AuthPrincipal = Depends(require_org_permission("org:read")),
    session: AsyncSession = Depends(get_db_session),
) -> list[OrganizationMemberOut]:
    assert principal.organization_id is not None
    return await list_organization_members(
        session,
        principal.organization_id,
        limit=limit,
        offset=offset,
    )


@router.patch(
    "/current/members/{user_id}",
    response_model=OrganizationMemberOut,
    summary="Update organization member",
    description="Update a member's organization role or status (requires org:manage).",
)
async def update_member_endpoint(
    user_id: UUID,
    payload: OrganizationMemberUpdate,
    principal: AuthPrincipal = Depends(require_org_permission("org:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> OrganizationMemberOut:
    assert principal.organization_id is not None
    return await update_organization_member(
        session,
        principal.organization_id,
        user_id,
        payload,
        actor_org_role=principal.org_role,
        actor_user_id=principal.user.id,
    )


@router.delete(
    "/current/members/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove organization member",
    description="Remove a member from the active organization (requires org:manage).",
)
async def delete_member_endpoint(
    user_id: UUID,
    principal: AuthPrincipal = Depends(require_org_permission("org:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> None:
    assert principal.organization_id is not None
    await remove_organization_member(
        session,
        principal.organization_id,
        user_id,
        principal.user.id,
    )


@router.post("/current/leave", status_code=status.HTTP_204_NO_CONTENT)
async def leave_organization_endpoint(
    principal: AuthPrincipal = Depends(get_tenant_principal),
    session: AsyncSession = Depends(get_db_session),
) -> None:
    """Leave the active organization (blocked for the last active owner)."""
    assert principal.organization_id is not None
    await leave_organization(session, principal.organization_id, principal.user.id)
