"""Celery app bootstrap and transactional outbox relay task (ADR-001/008)."""

from __future__ import annotations

import asyncio
import socket
from typing import Any

from celery import Celery

from app.audit.outbox import (
    claim_outbox_batch,
    mark_outbox_published,
    mark_outbox_retry_or_dead_letter,
)
from app.core.config import get_settings
from app.core.database import dispose_engine, get_session_factory, set_tenant_context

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
