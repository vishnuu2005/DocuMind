"""Organization and membership services with synchronous org_perm_epoch updates."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit_event
from app.auth.models import User
from app.core.exceptions import DocuMindError
from app.tenancy.models import Organization, OrganizationMembership
from app.tenancy.schemas import OrganizationMemberOut, OrganizationMemberUpdate, OrganizationUpdate


async def get_current_organization(session: AsyncSession, organization_id: UUID) -> Organization:
    org = (
        await session.execute(select(Organization).where(Organization.id == organization_id))
    ).scalar_one_or_none()
    if org is None:
        raise DocuMindError(
            status_code=404,
            code="ORGANIZATION_NOT_FOUND",
            message="Organization not found.",
        )
    return org


async def update_organization(
    session: AsyncSession,
    organization_id: UUID,
    payload: OrganizationUpdate,
    actor_user_id: UUID | None = None,
) -> Organization:
    org = await get_current_organization(session, organization_id)
    if payload.name is not None:
        org.name = payload.name.strip()
    if payload.settings_json is not None:
        org.settings_json = {**(org.settings_json or {}), **payload.settings_json}
    await record_audit_event(
        session,
        organization_id=organization_id,
        actor_id=actor_user_id,
        action="organization.updated",
        resource_type="organization",
        resource_id=organization_id,
        details={"name": org.name},
    )
    await session.flush()
    return org


async def list_organization_members(
    session: AsyncSession,
    organization_id: UUID,
    *,
    limit: int = 50,
    offset: int = 0,
) -> list[OrganizationMemberOut]:
    rows = (
        await session.execute(
            select(OrganizationMembership, User)
            .join(User, User.id == OrganizationMembership.user_id)
            .where(OrganizationMembership.organization_id == organization_id)
            .order_by(OrganizationMembership.created_at.asc())
            .limit(limit)
            .offset(offset)
        )
    ).all()
    return [
        OrganizationMemberOut(
            id=member.id,
            user_id=user.id,
            email=user.email,
            full_name=user.full_name,
            org_role=member.org_role,
            status=member.status,
        )
        for member, user in rows
    ]


async def _ensure_another_active_owner(
    session: AsyncSession,
    organization_id: UUID,
    excluding_user_id: UUID,
) -> None:
    other_owner = (
        await session.execute(
            select(OrganizationMembership.id).where(
                OrganizationMembership.organization_id == organization_id,
                OrganizationMembership.user_id != excluding_user_id,
                OrganizationMembership.org_role == "owner",
                OrganizationMembership.status == "active",
            )
        )
    ).first()
    if other_owner is None:
        raise DocuMindError(
            status_code=409,
            code="LAST_OWNER_REQUIRED",
            message="Organization must retain at least one active owner.",
        )


async def update_organization_member(
    session: AsyncSession,
    organization_id: UUID,
    target_user_id: UUID,
    payload: OrganizationMemberUpdate,
    actor_org_role: str | None = None,
    actor_user_id: UUID | None = None,
) -> OrganizationMemberOut:
    row = (
        await session.execute(
            select(OrganizationMembership, User)
            .join(User, User.id == OrganizationMembership.user_id)
            .where(
                OrganizationMembership.organization_id == organization_id,
                OrganizationMembership.user_id == target_user_id,
            )
        )
    ).first()
    if row is None:
        raise DocuMindError(
            status_code=404,
            code="ORGANIZATION_MEMBER_NOT_FOUND",
            message="Organization member not found.",
        )
    member, user = row[0], row[1]

    next_role = payload.org_role if payload.org_role is not None else member.org_role
    next_status = payload.status if payload.status is not None else member.status
    if member.org_role == "owner" and member.status == "active" and (
        next_role != "owner" or next_status != "active"
    ):
        await _ensure_another_active_owner(session, organization_id, target_user_id)

    if payload.org_role is not None:
        if payload.org_role == "owner" and actor_org_role is not None and actor_org_role != "owner":
            raise DocuMindError(
                status_code=403,
                code="OWNER_PRIVILEGE_REQUIRED",
                message="Only an organization owner can assign the owner role.",
            )
        member.org_role = payload.org_role
    if payload.status is not None:
        member.status = payload.status

    await session.execute(
        update(Organization)
        .where(Organization.id == organization_id)
        .values(org_perm_epoch=Organization.org_perm_epoch + 1)
    )
    await record_audit_event(
        session,
        organization_id=organization_id,
        actor_id=actor_user_id,
        action="organization_member.updated",
        resource_type="organization_membership",
        resource_id=member.id,
        details={
            "target_user_id": str(target_user_id),
            "org_role": member.org_role,
            "status": member.status,
        },
    )
    await session.flush()
    return OrganizationMemberOut(
        id=member.id,
        user_id=user.id,
        email=user.email,
        full_name=user.full_name,
        org_role=member.org_role,
        status=member.status,
    )


async def remove_organization_member(
    session: AsyncSession,
    organization_id: UUID,
    target_user_id: UUID,
    actor_user_id: UUID,
) -> None:
    if target_user_id == actor_user_id:
        raise DocuMindError(
            status_code=400,
            code="CANNOT_REMOVE_SELF",
            message="Use account leave workflow instead of removing yourself.",
        )
    member = (
        await session.execute(
            select(OrganizationMembership).where(
                OrganizationMembership.organization_id == organization_id,
                OrganizationMembership.user_id == target_user_id,
            )
        )
    ).scalar_one_or_none()
    if member is None:
        raise DocuMindError(
            status_code=404,
            code="ORGANIZATION_MEMBER_NOT_FOUND",
            message="Organization member not found.",
        )
    if member.org_role == "owner" and member.status == "active":
        await _ensure_another_active_owner(session, organization_id, target_user_id)
    await session.delete(member)
    await session.execute(
        update(Organization)
        .where(Organization.id == organization_id)
        .values(org_perm_epoch=Organization.org_perm_epoch + 1)
    )
    await record_audit_event(
        session,
        organization_id=organization_id,
        actor_id=actor_user_id,
        action="organization_member.removed",
        resource_type="organization_membership",
        resource_id=member.id,
        details={"target_user_id": str(target_user_id)},
    )
    await session.flush()


async def leave_organization(
    session: AsyncSession,
    organization_id: UUID,
    user_id: UUID,
) -> None:
    """Allow an organization member to leave unless they are the last active owner."""
    member = (
        await session.execute(
            select(OrganizationMembership).where(
                OrganizationMembership.organization_id == organization_id,
                OrganizationMembership.user_id == user_id,
            )
        )
    ).scalar_one_or_none()
    if member is None:
        raise DocuMindError(
            status_code=404,
            code="ORGANIZATION_MEMBER_NOT_FOUND",
            message="Organization member not found.",
        )
    if member.org_role == "owner" and member.status == "active":
        other_owner = (
            await session.execute(
                select(OrganizationMembership.id).where(
                    OrganizationMembership.organization_id == organization_id,
                    OrganizationMembership.user_id != user_id,
                    OrganizationMembership.org_role == "owner",
                    OrganizationMembership.status == "active",
                )
            )
        ).first()
        if other_owner is None:
            raise DocuMindError(
                status_code=409,
                code="LAST_OWNER_REQUIRED",
                message="Organization must retain at least one active owner.",
            )
    await session.delete(member)
    await session.execute(
        update(Organization)
        .where(Organization.id == organization_id)
        .values(org_perm_epoch=Organization.org_perm_epoch + 1)
    )
    await session.flush()
