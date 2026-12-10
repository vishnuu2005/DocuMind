"""Pydantic request and response schemas for user profiles and invitations."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, EmailStr, Field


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
