"""RBAC management REST endpoints (roles and permissions)."""

from __future__ import annotations

from collections import defaultdict
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit_event
from app.auth.dependencies import AuthPrincipal
from app.core.database import get_db_session
from app.core.exceptions import DocuMindError
from app.rbac.dependencies import require_org_permission
from app.rbac.models import Permission, Role, RolePermission
from app.rbac.service import bump_epochs_for_role_mutation
from app.workspaces.models import WorkspaceMembership

router = APIRouter(prefix="/roles", tags=["rbac"])


class RoleOut(BaseModel):
    id: UUID
    organization_id: UUID | None
    name: str
    scope: str
    is_system: bool
    permissions: list[str]


class CreateRoleRequest(BaseModel):
    name: str = Field(min_length=2, max_length=64)
    scope: str = Field(pattern="^(org|workspace)$")
    permission_codes: list[str] = Field(default_factory=list)


class UpdateRolePermissionsRequest(BaseModel):
    permission_codes: list[str]


class PermissionOut(BaseModel):
    id: UUID
    code: str
    scope: str
    description: str


@router.get("/permissions", response_model=list[PermissionOut])
async def list_permissions(
    scope: str | None = Query(default=None, pattern="^(org|workspace)$"),
    _: AuthPrincipal = Depends(require_org_permission("org:read")),
    session: AsyncSession = Depends(get_db_session),
) -> list[PermissionOut]:
    """List available RBAC permissions, optionally filtered by scope."""
    stmt = select(Permission).order_by(Permission.scope, Permission.code)
    if scope is not None:
        stmt = stmt.where(Permission.scope == scope)
    perms = (await session.execute(stmt)).scalars().all()
    return [
        PermissionOut(
            id=p.id,
            code=p.code,
            scope=p.scope,
            description=p.description,
        )
        for p in perms
    ]


@router.get(
    "",
    response_model=list[RoleOut],
    summary="List organization and system roles",
    description="Return all system and custom roles visible to the active organization.",
)
async def list_roles(
    principal: AuthPrincipal = Depends(require_org_permission("org:read")),
    session: AsyncSession = Depends(get_db_session),
) -> list[RoleOut]:
    assert principal.organization_id is not None
    roles = (
        await session.execute(
            select(Role).where(
                (Role.organization_id.is_(None))
                | (Role.organization_id == principal.organization_id)
            )
        )
    ).scalars().all()
    role_ids = [role.id for role in roles]
    perms_by_role: dict[UUID, list[str]] = defaultdict(list)
    if role_ids:
        perm_rows = (
            await session.execute(
                select(RolePermission.role_id, Permission.code)
                .join(Permission, Permission.id == RolePermission.permission_id)
                .where(RolePermission.role_id.in_(role_ids))
            )
        ).all()
        for role_id, code in perm_rows:
            perms_by_role[role_id].append(code)

    return [
        RoleOut(
            id=role.id,
            organization_id=role.organization_id,
            name=role.name,
            scope=role.scope,
            is_system=role.is_system,
            permissions=sorted(perms_by_role[role.id]),
        )
        for role in roles
    ]


@router.post(
    "",
    response_model=RoleOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create custom role",
    description="Create a custom organization or workspace role with validated permissions.",
)
async def create_custom_role(
    payload: CreateRoleRequest,
    principal: AuthPrincipal = Depends(require_org_permission("org:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> RoleOut:
    assert principal.organization_id is not None
    perms = (
        await session.execute(
            select(Permission).where(
                Permission.code.in_(payload.permission_codes),
                Permission.scope == payload.scope,
            )
        )
    ).scalars().all()
    if len(perms) != len(set(payload.permission_codes)):
        raise DocuMindError(
            status_code=400,
            code="INVALID_PERMISSIONS",
            message="One or more permission codes are invalid for the target role scope.",
        )

    role_name = payload.name.strip()
    existing_role = (
        await session.execute(
            select(Role).where(
                Role.name == role_name,
                Role.scope == payload.scope,
                (Role.organization_id == principal.organization_id)
                | (Role.organization_id.is_(None)),
            )
        )
    ).scalar_one_or_none()
    if existing_role is not None:
        raise DocuMindError(
            status_code=409,
            code="ROLE_ALREADY_EXISTS",
            message="A role with this name and scope already exists.",
        )

    role = Role(
        organization_id=principal.organization_id,
        name=role_name,
        scope=payload.scope,
        is_system=False,
    )
    session.add(role)
    await session.flush()
    for perm in perms:
        session.add(RolePermission(role_id=role.id, permission_id=perm.id))
    await record_audit_event(
        session,
        organization_id=principal.organization_id,
        actor_id=principal.user.id,
        action="role.created",
        resource_type="role",
        resource_id=role.id,
        details={"name": role.name, "scope": role.scope},
    )
    await session.flush()
    return RoleOut(
        id=role.id,
        organization_id=role.organization_id,
        name=role.name,
        scope=role.scope,
        is_system=role.is_system,
        permissions=sorted(p.code for p in perms),
    )


@router.put(
    "/{role_id}/permissions",
    response_model=RoleOut,
    summary="Replace role permissions",
    description="Replace permissions for a custom role and bump relevant permission epochs.",
)
async def replace_role_permissions(
    role_id: UUID,
    payload: UpdateRolePermissionsRequest,
    principal: AuthPrincipal = Depends(require_org_permission("org:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> RoleOut:
    assert principal.organization_id is not None
    role = (
        await session.execute(
            select(Role).where(
                Role.id == role_id,
                Role.organization_id == principal.organization_id,
                Role.is_system.is_(False),
            )
        )
    ).scalar_one_or_none()
    if role is None:
        raise DocuMindError(
            status_code=404,
            code="ROLE_NOT_FOUND",
            message="Custom organization role not found.",
        )

    perms = (
        await session.execute(
            select(Permission).where(
                Permission.code.in_(payload.permission_codes),
                Permission.scope == role.scope,
            )
        )
    ).scalars().all()
    if len(perms) != len(set(payload.permission_codes)):
        raise DocuMindError(
            status_code=400,
            code="INVALID_PERMISSIONS",
            message="One or more permission codes are invalid for this role scope.",
        )

    await session.execute(delete(RolePermission).where(RolePermission.role_id == role.id))
    for perm in perms:
        session.add(RolePermission(role_id=role.id, permission_id=perm.id))
    await bump_epochs_for_role_mutation(session, role)
    await record_audit_event(
        session,
        organization_id=principal.organization_id,
        actor_id=principal.user.id,
        action="role.permissions_updated",
        resource_type="role",
        resource_id=role.id,
        details={"permissions": sorted(p.code for p in perms)},
    )
    await session.flush()

    return RoleOut(
        id=role.id,
        organization_id=role.organization_id,
        name=role.name,
        scope=role.scope,
        is_system=role.is_system,
        permissions=sorted(p.code for p in perms),
    )


@router.delete("/{role_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_custom_role(
    role_id: UUID,
    principal: AuthPrincipal = Depends(require_org_permission("org:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> None:
    """Delete an unused custom organization role."""
    assert principal.organization_id is not None
    role = (
        await session.execute(
            select(Role).where(
                Role.id == role_id,
                Role.organization_id == principal.organization_id,
                Role.is_system.is_(False),
            )
        )
    ).scalar_one_or_none()
    if role is None:
        raise DocuMindError(
            status_code=404,
            code="ROLE_NOT_FOUND",
            message="Custom organization role not found.",
        )

    in_use = (
        await session.execute(
            select(WorkspaceMembership.id).where(WorkspaceMembership.role_id == role.id)
        )
    ).first()
    if in_use is not None:
        raise DocuMindError(
            status_code=409,
            code="ROLE_IN_USE",
            message="Cannot delete a role that is still assigned to workspace members.",
        )

    await session.execute(delete(RolePermission).where(RolePermission.role_id == role.id))
    await session.delete(role)
    await session.flush()
