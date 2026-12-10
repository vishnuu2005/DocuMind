"""Celery app bootstrap and transactional outbox relay task (ADR-001/008)."""

from __future__ import annotations

import asyncio
import logging
import socket
from typing import Any
from uuid import UUID

from celery import Celery

from app.audit.outbox import (
    claim_outbox_batch,
    consume_event_idempotently,
    mark_outbox_published,
    mark_outbox_retry_or_dead_letter,
)
from app.core.config import get_settings
from app.core.database import (
    dispose_engine,
    get_session_factory,
    set_tenant_context,
    tenant_transaction,
)

logger = logging.getLogger(__name__)

_settings = get_settings()

celery_app = Celery(
    "documind",
    broker=_settings.celery_broker_url,
    backend=_settings.celery_result_backend,
)
celery_app.conf.update(
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_default_queue="default",
)


async def relay_pending_outbox_once(worker_id: str | None = None) -> int:
    """Claim pending/lease-expired outbox events and dispatch them deterministically."""
    relay_id = worker_id or f"relay-{socket.gethostname()}"
    factory = get_session_factory()
    dispatched = 0

    async with factory() as session, session.begin():
        events = await claim_outbox_batch(session, worker_id=relay_id, limit=100, lease_seconds=60)
        for ev in events:
            await set_tenant_context(session, ev.organization_id)
            try:
                celery_app.send_task(
                    "documind.outbox.dispatch",
                    task_id=f"outbox-{ev.id}",
                    kwargs={
                        "event_id": str(ev.id),
                        "organization_id": str(ev.organization_id),
                        "event_type": ev.event_type,
                        "idempotency_key": ev.idempotency_key,
                        "payload": ev.payload,
                    },
                )
                await mark_outbox_published(session, ev)
                dispatched += 1
            except Exception as exc:
                await mark_outbox_retry_or_dead_letter(session, ev, error_message=str(exc))
    return dispatched


async def _run_sweep() -> int:
    try:
        return await relay_pending_outbox_once()
    finally:
        await dispose_engine()


@celery_app.task(name="documind.outbox.relay_sweep")  # type: ignore[untyped-decorator]
def relay_outbox_sweep() -> dict[str, Any]:
    """Periodic task sweeping pending outbox events."""
    count = asyncio.run(_run_sweep())
    return {"dispatched": count}


async def _handle_dispatched_event(
    *,
    event_id: str,
    organization_id: str,
    event_type: str,
    idempotency_key: str,
) -> bool:
    org_uuid = UUID(organization_id)
    ev_uuid = UUID(event_id)

    async def _noop_handler() -> None:
        logger.info(
            "Processed outbox event",
            extra={
                "event_id": event_id,
                "event_type": event_type,
                "idempotency_key": idempotency_key,
            },
        )

    async with tenant_transaction(org_uuid, session_factory=get_session_factory()) as session:
        return await consume_event_idempotently(
            session,
            consumer_name="outbox.dispatch",
            event_id=ev_uuid,
            handler=_noop_handler,
        )


@celery_app.task(name="documind.outbox.dispatch")  # type: ignore[untyped-decorator]
def dispatch_outbox_event(
    *,
    event_id: str,
    organization_id: str,
    event_type: str,
    idempotency_key: str,
    payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Idempotent Celery consumer for dispatched transactional outbox events."""
    _ = payload
    processed = asyncio.run(
        _handle_dispatched_event(
            event_id=event_id,
            organization_id=organization_id,
            event_type=event_type,
            idempotency_key=idempotency_key,
        )
    )
    return {"processed": processed, "event_id": event_id}
