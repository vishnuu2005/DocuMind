"""Workspace and workspace membership business logic with synchronous perm_epoch bumps."""

from __future__ import annotations

import re
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit_event
from app.auth.models import User
from app.core.exceptions import DocuMindError
from app.core.models import uuid7
from app.rbac.models import Role
from app.tenancy.models import OrganizationMembership
from app.workspaces.models import Workspace, WorkspaceMembership
from app.workspaces.schemas import (
    WorkspaceCreate,
    WorkspaceMemberAdd,
    WorkspaceMemberOut,
    WorkspaceMemberUpdate,
    WorkspaceUpdate,
)

_SLUG_RE = re.compile(r"[^a-z0-9]+")


def _slugify(name: str) -> str:
    base = _SLUG_RE.sub("-", name.strip().lower()).strip("-") or "workspace"
    return f"{base[:90]}-{uuid7().hex[:6]}"


async def _validate_workspace_role(
    session: AsyncSession,
    *,
    organization_id: UUID,
    role_id: UUID,
) -> Role:
    role = (await session.execute(select(Role).where(Role.id == role_id))).scalar_one_or_none()
    if role is None:
        raise DocuMindError(
            status_code=404,
            code="ROLE_NOT_FOUND",
            message="Workspace role not found.",
        )
    if role.scope != "workspace":
        raise DocuMindError(
            status_code=400,
            code="INVALID_ROLE_SCOPE",
            message="Assigned role must have workspace scope.",
        )
    if role.organization_id is not None and role.organization_id != organization_id:
        raise DocuMindError(
            status_code=403,
            code="ROLE_TENANT_MISMATCH",
            message="Role belongs to another organization.",
        )
    return role


async def list_workspaces(
    session: AsyncSession,
    *,
    organization_id: UUID,
    user_id: UUID,
    org_role: str,
    limit: int = 50,
    offset: int = 0,
) -> list[Workspace]:
    if org_role in {"owner", "admin"}:
        rows = (
            await session.execute(
                select(Workspace)
                .where(Workspace.organization_id == organization_id)
                .order_by(Workspace.created_at.asc())
                .limit(limit)
                .offset(offset)
            )
        ).scalars().all()
        return list(rows)

    rows = (
        await session.execute(
            select(Workspace)
            .join(
                WorkspaceMembership,
                (WorkspaceMembership.workspace_id == Workspace.id)
                & (WorkspaceMembership.organization_id == Workspace.organization_id),
            )
            .where(
                Workspace.organization_id == organization_id,
                WorkspaceMembership.user_id == user_id,
            )
            .order_by(Workspace.created_at.asc())
            .limit(limit)
            .offset(offset)
        )
    ).scalars().all()
    return list(rows)


async def create_workspace(
    session: AsyncSession,
    *,
    organization_id: UUID,
    creator_user_id: UUID,
    payload: WorkspaceCreate,
) -> Workspace:
    slug = payload.slug or _slugify(payload.name)
    existing = (
        await session.execute(
            select(Workspace).where(
                Workspace.organization_id == organization_id,
                Workspace.slug == slug,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise DocuMindError(
            status_code=409,
            code="WORKSPACE_SLUG_CONFLICT",
            message="A workspace with this slug already exists in the organization.",
        )

    ws = Workspace(
        organization_id=organization_id,
        name=payload.name.strip(),
        slug=slug,
        description=payload.description,
        require_approval=payload.require_approval,
        perm_epoch=1,
        manifest_epoch=1,
    )
    session.add(ws)
    await session.flush()

    admin_role = (
        await session.execute(
            select(Role).where(
                Role.organization_id.is_(None),
                Role.name == "ws_admin",
                Role.scope == "workspace",
            )
        )
    ).scalar_one_or_none()
    if admin_role is not None:
        session.add(
            WorkspaceMembership(
                organization_id=organization_id,
                workspace_id=ws.id,
                user_id=creator_user_id,
                role_id=admin_role.id,
            )
        )
        await session.flush()
    await record_audit_event(
        session,
        organization_id=organization_id,
        actor_id=creator_user_id,
        action="workspace.created",
        resource_type="workspace",
        resource_id=ws.id,
        details={"name": ws.name, "slug": ws.slug},
    )
    await session.flush()
    return ws


async def update_workspace(
    session: AsyncSession,
    *,
    organization_id: UUID,
    workspace_id: UUID,
    payload: WorkspaceUpdate,
    actor_user_id: UUID | None = None,
) -> Workspace:
    ws = (
        await session.execute(
            select(Workspace).where(
                Workspace.id == workspace_id,
                Workspace.organization_id == organization_id,
            )
        )
    ).scalar_one_or_none()
    if ws is None:
        raise DocuMindError(
            status_code=404,
            code="WORKSPACE_NOT_FOUND",
            message="Workspace not found.",
        )
    if payload.name is not None:
        ws.name = payload.name.strip()
    if payload.description is not None:
        ws.description = payload.description
    if payload.require_approval is not None:
        ws.require_approval = payload.require_approval
    if payload.is_archived is not None and payload.is_archived != ws.is_archived:
        ws.is_archived = payload.is_archived
        ws.manifest_epoch += 1
    await record_audit_event(
        session,
        organization_id=organization_id,
        actor_id=actor_user_id,
        action="workspace.updated",
        resource_type="workspace",
        resource_id=ws.id,
        details={"name": ws.name, "is_archived": ws.is_archived},
    )
    await session.flush()
    return ws


async def list_workspace_members(
    session: AsyncSession,
    *,
    organization_id: UUID,
    workspace_id: UUID,
    limit: int = 50,
    offset: int = 0,
) -> list[WorkspaceMemberOut]:
    rows = (
        await session.execute(
            select(WorkspaceMembership, User, Role)
            .join(User, User.id == WorkspaceMembership.user_id)
            .join(Role, Role.id == WorkspaceMembership.role_id)
            .where(
                WorkspaceMembership.organization_id == organization_id,
                WorkspaceMembership.workspace_id == workspace_id,
            )
            .order_by(WorkspaceMembership.id.asc())
            .limit(limit)
            .offset(offset)
        )
    ).all()
    return [
        WorkspaceMemberOut(
            id=wm.id,
            workspace_id=wm.workspace_id,
            user_id=user.id,
            email=user.email,
            full_name=user.full_name,
            role_id=role.id,
            role_name=role.name,
        )
        for wm, user, role in rows
    ]


async def add_workspace_member(
    session: AsyncSession,
    *,
    organization_id: UUID,
    workspace_id: UUID,
    payload: WorkspaceMemberAdd,
    actor_user_id: UUID | None = None,
) -> WorkspaceMemberOut:
    org_member = (
        await session.execute(
            select(OrganizationMembership, User)
            .join(User, User.id == OrganizationMembership.user_id)
            .where(
                OrganizationMembership.organization_id == organization_id,
                OrganizationMembership.user_id == payload.user_id,
                OrganizationMembership.status == "active",
            )
        )
    ).first()
    if org_member is None:
        raise DocuMindError(
            status_code=400,
            code="USER_NOT_IN_ORGANIZATION",
            message="User must be an active member of the organization before joining a workspace.",
        )
    user: User = org_member[1]
    role = await _validate_workspace_role(
        session, organization_id=organization_id, role_id=payload.role_id
    )

    existing = (
        await session.execute(
            select(WorkspaceMembership).where(
                WorkspaceMembership.organization_id == organization_id,
                WorkspaceMembership.workspace_id == workspace_id,
                WorkspaceMembership.user_id == payload.user_id,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise DocuMindError(
            status_code=409,
            code="WORKSPACE_MEMBER_EXISTS",
            message="User is already a member of this workspace.",
        )

    wm = WorkspaceMembership(
        organization_id=organization_id,
        workspace_id=workspace_id,
        user_id=payload.user_id,
        role_id=role.id,
    )
    session.add(wm)
    await session.execute(
        update(Workspace)
        .where(Workspace.id == workspace_id, Workspace.organization_id == organization_id)
        .values(perm_epoch=Workspace.perm_epoch + 1)
    )
    from app.audit.outbox import enqueue_outbox_event
    from app.audit.service import record_audit_event

    await record_audit_event(
        session,
        organization_id=organization_id,
        actor_id=actor_user_id,
        action="workspace_membership.added",
        resource_type="workspace",
        resource_id=workspace_id,
        details={"target_user_id": str(payload.user_id), "role_id": str(role.id)},
    )
    await enqueue_outbox_event(
        session,
        organization_id=organization_id,
        aggregate_type="workspace",
        aggregate_id=workspace_id,
        event_type="membership.added",
        payload={"workspace_id": str(workspace_id), "user_id": str(payload.user_id)},
    )
    await session.flush()
    return WorkspaceMemberOut(
        id=wm.id,
        workspace_id=wm.workspace_id,
        user_id=user.id,
        email=user.email,
        full_name=user.full_name,
        role_id=role.id,
        role_name=role.name,
    )


async def update_workspace_member(
    session: AsyncSession,
    *,
    organization_id: UUID,
    workspace_id: UUID,
    target_user_id: UUID,
    payload: WorkspaceMemberUpdate,
    actor_user_id: UUID | None = None,
) -> WorkspaceMemberOut:
    row = (
        await session.execute(
            select(WorkspaceMembership, User)
            .join(User, User.id == WorkspaceMembership.user_id)
            .where(
                WorkspaceMembership.organization_id == organization_id,
                WorkspaceMembership.workspace_id == workspace_id,
                WorkspaceMembership.user_id == target_user_id,
            )
        )
    ).first()
    if row is None:
        raise DocuMindError(
            status_code=404,
            code="WORKSPACE_MEMBER_NOT_FOUND",
            message="Workspace member not found.",
        )
    wm, user = row[0], row[1]
    role = await _validate_workspace_role(
        session, organization_id=organization_id, role_id=payload.role_id
    )
    wm.role_id = role.id

    await session.execute(
        update(Workspace)
        .where(Workspace.id == workspace_id, Workspace.organization_id == organization_id)
        .values(perm_epoch=Workspace.perm_epoch + 1)
    )
    from app.audit.outbox import enqueue_outbox_event
    from app.audit.service import record_audit_event

    await record_audit_event(
        session,
        organization_id=organization_id,
        actor_id=actor_user_id,
        action="workspace_membership.role_updated",
        resource_type="workspace",
        resource_id=workspace_id,
        details={"target_user_id": str(target_user_id), "role_id": str(role.id)},
    )
    await enqueue_outbox_event(
        session,
        organization_id=organization_id,
        aggregate_type="workspace",
        aggregate_id=workspace_id,
        event_type="membership.updated",
        payload={"workspace_id": str(workspace_id), "user_id": str(target_user_id)},
    )
    await session.flush()
    return WorkspaceMemberOut(
        id=wm.id,
        workspace_id=wm.workspace_id,
        user_id=user.id,
        email=user.email,
        full_name=user.full_name,
        role_id=role.id,
        role_name=role.name,
    )


async def remove_workspace_member(
    session: AsyncSession,
    *,
    organization_id: UUID,
    workspace_id: UUID,
    target_user_id: UUID,
    actor_user_id: UUID | None = None,
) -> None:
    wm = (
        await session.execute(
            select(WorkspaceMembership).where(
                WorkspaceMembership.organization_id == organization_id,
                WorkspaceMembership.workspace_id == workspace_id,
                WorkspaceMembership.user_id == target_user_id,
            )
        )
    ).scalar_one_or_none()
    if wm is None:
        raise DocuMindError(
            status_code=404,
            code="WORKSPACE_MEMBER_NOT_FOUND",
            message="Workspace member not found.",
        )
    await session.delete(wm)
    await session.execute(
        update(Workspace)
        .where(Workspace.id == workspace_id, Workspace.organization_id == organization_id)
        .values(perm_epoch=Workspace.perm_epoch + 1)
    )
    from app.audit.outbox import enqueue_outbox_event
    from app.audit.service import record_audit_event

    await record_audit_event(
        session,
        organization_id=organization_id,
        actor_id=actor_user_id,
        action="workspace_membership.removed",
        resource_type="workspace",
        resource_id=workspace_id,
        details={"target_user_id": str(target_user_id)},
    )
    await enqueue_outbox_event(
        session,
        organization_id=organization_id,
        aggregate_type="workspace",
        aggregate_id=workspace_id,
        event_type="membership.revoked",
        payload={"workspace_id": str(workspace_id), "user_id": str(target_user_id)},
    )
    await session.flush()
