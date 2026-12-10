"""Admin audit-log and outbox replay REST endpoints."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.models import AuditLog, OutboxEvent
from app.audit.outbox import replay_dead_letter_event
from app.auth.dependencies import AuthPrincipal
from app.core.database import get_db_session
from app.rbac.dependencies import require_org_permission

router = APIRouter(prefix="/admin", tags=["audit", "outbox"])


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


@router.get(
    "/audit-logs",
    response_model=list[AuditLogOut],
    summary="List organization audit logs",
    description="Return paginated immutable audit log entries for the active organization.",
)
async def list_audit_logs(
    action: str | None = Query(default=None),
    actor_id: UUID | None = Query(default=None),
    resource_type: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    principal: AuthPrincipal = Depends(require_org_permission("audit:read")),
    session: AsyncSession = Depends(get_db_session),
) -> list[AuditLogOut]:
    assert principal.organization_id is not None
    stmt = select(AuditLog).where(AuditLog.organization_id == principal.organization_id)
    if action is not None:
        stmt = stmt.where(AuditLog.action == action)
    if actor_id is not None:
        stmt = stmt.where(AuditLog.actor_id == actor_id)
    if resource_type is not None:
        stmt = stmt.where(AuditLog.resource_type == resource_type)
    rows = (
        await session.execute(stmt.order_by(AuditLog.created_at.desc()).limit(limit).offset(offset))
    ).scalars().all()
    return [
        AuditLogOut(
            id=row.id,
            organization_id=row.organization_id,
            actor_id=row.actor_id,
            action=row.action,
            resource_type=row.resource_type,
            resource_id=row.resource_id,
            details=row.details,
            created_at=row.created_at,
        )
        for row in rows
    ]


@router.get(
    "/outbox",
    response_model=list[OutboxEventOut],
    summary="List transactional outbox events",
    description="List outbox events for the active organization, optionally filtered by status.",
)
async def list_outbox_events(
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    principal: AuthPrincipal = Depends(require_org_permission("org:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> list[OutboxEventOut]:
    assert principal.organization_id is not None
    stmt = select(OutboxEvent).where(OutboxEvent.organization_id == principal.organization_id)
    if status_filter is not None:
        stmt = stmt.where(OutboxEvent.status == status_filter)
    rows = (
        (
            await session.execute(
                stmt.order_by(OutboxEvent.created_at.desc()).limit(limit).offset(offset)
            )
        )
        .scalars()
        .all()
    )
    return [
        OutboxEventOut(
            id=row.id,
            organization_id=row.organization_id,
            event_type=row.event_type,
            status=row.status,
            attempts=row.attempts,
            last_error=row.last_error,
            created_at=row.created_at,
        )
        for row in rows
    ]


@router.post(
    "/outbox/{event_id}/replay",
    response_model=OutboxEventOut,
    summary="Replay dead-letter outbox event",
    description="Reset a dead_letter outbox event to pending so the relay sweeps it again.",
)
async def replay_outbox_endpoint(
    event_id: UUID,
    principal: AuthPrincipal = Depends(require_org_permission("org:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> OutboxEventOut:
    assert principal.organization_id is not None
    row = await replay_dead_letter_event(
        session,
        organization_id=principal.organization_id,
        event_id=event_id,
    )
    return OutboxEventOut(
        id=row.id,
        organization_id=row.organization_id,
        event_type=row.event_type,
        status=row.status,
        attempts=row.attempts,
        last_error=row.last_error,
        created_at=row.created_at,
    )
