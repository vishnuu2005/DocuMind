"""Pydantic response schemas for audit logs and outbox events."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel


class AuditLogOut(BaseModel):
    id: UUID
    organization_id: UUID
    actor_id: UUID | None
    action: str
    resource_type: str | None
    resource_id: UUID | None
    details: dict[str, Any]
    created_at: datetime


class OutboxEventOut(BaseModel):
    id: UUID
    organization_id: UUID
    event_type: str
    status: str
    attempts: int
    last_error: str | None
    created_at: datetime
