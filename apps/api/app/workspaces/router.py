"""Workspace and workspace membership REST endpoints."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import AuthPrincipal, get_tenant_principal
from app.core.database import get_db_session
from app.core.exceptions import DocuMindError
from app.rbac.dependencies import require_org_permission, require_workspace_permission
from app.workspaces.models import Workspace
from app.workspaces.schemas import (
    WorkspaceCreate,
    WorkspaceMemberAdd,
    WorkspaceMemberOut,
    WorkspaceMemberUpdate,
    WorkspaceOut,
    WorkspaceUpdate,
)
from app.workspaces.service import (
    add_workspace_member,
    create_workspace,
    list_workspace_members,
    list_workspaces,
    remove_workspace_member,
    update_workspace,
    update_workspace_member,
)

router = APIRouter(prefix="/workspaces", tags=["workspaces"])


def _to_out(ws: Workspace) -> WorkspaceOut:
    return WorkspaceOut(
        id=ws.id,
        organization_id=ws.organization_id,
        name=ws.name,
        slug=ws.slug,
        description=ws.description,
        is_archived=ws.is_archived,
        require_approval=ws.require_approval,
        perm_epoch=ws.perm_epoch,
        manifest_epoch=ws.manifest_epoch,
    )


@router.get(
    "",
    response_model=list[WorkspaceOut],
    summary="List accessible workspaces",
    description="List workspaces in the active organization accessible to the current user.",
)
async def list_workspaces_endpoint(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    principal: AuthPrincipal = Depends(get_tenant_principal),
    session: AsyncSession = Depends(get_db_session),
) -> list[WorkspaceOut]:
    assert principal.organization_id is not None
    assert principal.org_role is not None
    rows = await list_workspaces(
        session,
        organization_id=principal.organization_id,
        user_id=principal.user.id,
        org_role=principal.org_role,
        limit=limit,
        offset=offset,
    )
    return [_to_out(ws) for ws in rows]


@router.post(
    "",
    response_model=WorkspaceOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create workspace",
    description="Create a new tenant-isolated workspace (requires workspace:create).",
)
async def create_workspace_endpoint(
    payload: WorkspaceCreate,
    principal: AuthPrincipal = Depends(require_org_permission("workspace:create")),
    session: AsyncSession = Depends(get_db_session),
) -> WorkspaceOut:
    assert principal.organization_id is not None
    ws = await create_workspace(
        session,
        organization_id=principal.organization_id,
        creator_user_id=principal.user.id,
        payload=payload,
    )
    return _to_out(ws)


@router.get(
    "/{workspace_id}",
    response_model=WorkspaceOut,
    summary="Get workspace",
    description="Retrieve workspace details and epochs (requires workspace:read).",
)
async def get_workspace_endpoint(
    workspace_id: UUID,
    principal: AuthPrincipal = Depends(require_workspace_permission("workspace:read")),
    session: AsyncSession = Depends(get_db_session),
) -> WorkspaceOut:
    assert principal.organization_id is not None
    ws = (
        await session.execute(
            select(Workspace).where(
                Workspace.id == workspace_id,
                Workspace.organization_id == principal.organization_id,
            )
        )
    ).scalar_one_or_none()
    if ws is None:
        raise DocuMindError(
            status_code=404,
            code="WORKSPACE_NOT_FOUND",
            message="Workspace not found.",
        )
    return _to_out(ws)


@router.patch(
    "/{workspace_id}",
    response_model=WorkspaceOut,
    summary="Update workspace",
    description="Update workspace metadata or archive status (requires workspace:manage).",
)
async def update_workspace_endpoint(
    workspace_id: UUID,
    payload: WorkspaceUpdate,
    principal: AuthPrincipal = Depends(require_workspace_permission("workspace:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> WorkspaceOut:
    assert principal.organization_id is not None
    ws = await update_workspace(
        session,
        organization_id=principal.organization_id,
        workspace_id=workspace_id,
        payload=payload,
        actor_user_id=principal.user.id,
    )
    return _to_out(ws)


@router.get(
    "/{workspace_id}/members",
    response_model=list[WorkspaceMemberOut],
    summary="List workspace members",
    description="List members and assigned workspace roles (requires workspace:read).",
)
async def list_workspace_members_endpoint(
    workspace_id: UUID,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    principal: AuthPrincipal = Depends(require_workspace_permission("workspace:read")),
    session: AsyncSession = Depends(get_db_session),
) -> list[WorkspaceMemberOut]:
    assert principal.organization_id is not None
    return await list_workspace_members(
        session,
        organization_id=principal.organization_id,
        workspace_id=workspace_id,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/{workspace_id}/members",
    response_model=WorkspaceMemberOut,
    status_code=status.HTTP_201_CREATED,
    summary="Add workspace member",
    description="Assign an organization member to a workspace role (requires workspace:manage).",
)
async def add_workspace_member_endpoint(
    workspace_id: UUID,
    payload: WorkspaceMemberAdd,
    principal: AuthPrincipal = Depends(require_workspace_permission("workspace:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> WorkspaceMemberOut:
    assert principal.organization_id is not None
    return await add_workspace_member(
        session,
        organization_id=principal.organization_id,
        workspace_id=workspace_id,
        payload=payload,
        actor_user_id=principal.user.id,
    )


@router.patch(
    "/{workspace_id}/members/{user_id}",
    response_model=WorkspaceMemberOut,
    summary="Update workspace member role",
    description="Change a workspace member's assigned role (requires workspace:manage).",
)
async def update_workspace_member_endpoint(
    workspace_id: UUID,
    user_id: UUID,
    payload: WorkspaceMemberUpdate,
    principal: AuthPrincipal = Depends(require_workspace_permission("workspace:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> WorkspaceMemberOut:
    assert principal.organization_id is not None
    return await update_workspace_member(
        session,
        organization_id=principal.organization_id,
        workspace_id=workspace_id,
        target_user_id=user_id,
        payload=payload,
        actor_user_id=principal.user.id,
    )


@router.delete(
    "/{workspace_id}/members/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove workspace member",
    description="Remove a member from the workspace (requires workspace:manage).",
)
async def remove_workspace_member_endpoint(
    workspace_id: UUID,
    user_id: UUID,
    principal: AuthPrincipal = Depends(require_workspace_permission("workspace:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> None:
    assert principal.organization_id is not None
    await remove_workspace_member(
        session,
        organization_id=principal.organization_id,
        workspace_id=workspace_id,
        target_user_id=user_id,
        actor_user_id=principal.user.id,
    )
