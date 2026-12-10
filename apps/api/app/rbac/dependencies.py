"""RBAC FastAPI dependencies for organization and workspace permission enforcement."""

from __future__ import annotations

from collections.abc import Callable
from uuid import UUID

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import AuthPrincipal, get_tenant_principal
from app.core.database import get_db_session
from app.core.exceptions import DocuMindError
from app.rbac.service import get_org_role_permissions, get_role_permissions
from app.workspaces.models import Workspace, WorkspaceMembership


def require_org_permission(permission_code: str) -> Callable[..., object]:
    """Dependency enforcing an organization-scoped permission server-side."""

    async def _dependency(
        principal: AuthPrincipal = Depends(get_tenant_principal),
        session: AsyncSession = Depends(get_db_session),
    ) -> AuthPrincipal:
        assert principal.org_role is not None
        perms = await get_org_role_permissions(session, principal.org_role)
        if permission_code not in perms:
            raise DocuMindError(
                status_code=403,
                code="ORG_PERMISSION_DENIED",
                message=f"Missing required organization permission: {permission_code}",
            )
        return principal

    return _dependency


def require_workspace_permission(permission_code: str) -> Callable[..., object]:
    """Dependency enforcing a workspace-scoped permission server-side."""

    async def _dependency(
        workspace_id: UUID,
        principal: AuthPrincipal = Depends(get_tenant_principal),
        session: AsyncSession = Depends(get_db_session),
    ) -> AuthPrincipal:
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

        # Org owners/admins hold implicit workspace permissions unless restricted
        if principal.org_role in {"owner", "admin"}:
            return principal

        ws_member = (
            await session.execute(
                select(WorkspaceMembership).where(
                    WorkspaceMembership.organization_id == principal.organization_id,
                    WorkspaceMembership.workspace_id == workspace_id,
                    WorkspaceMembership.user_id == principal.user.id,
                )
            )
        ).scalar_one_or_none()
        if ws_member is None:
            raise DocuMindError(
                status_code=403,
                code="WORKSPACE_ACCESS_DENIED",
                message="You are not a member of this workspace.",
            )

        perms = await get_role_permissions(session, ws_member.role_id)
        if permission_code not in perms:
            raise DocuMindError(
                status_code=403,
                code="WORKSPACE_PERMISSION_DENIED",
                message=f"Missing required workspace permission: {permission_code}",
            )
        return principal

    return _dependency
