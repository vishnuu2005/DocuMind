"""Pydantic request and response schemas for RBAC roles and permissions."""

from __future__ import annotations

from uuid import UUID

from pydantic import BaseModel, Field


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
