"""Tests for PII-safe audit logs, crash-safe outbox claiming, dedup, DLQ, and delivery retention."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.audit.models import ExternalDelivery
from app.audit.outbox import (
    claim_outbox_batch,
    consume_event_idempotently,
    create_external_delivery,
    enqueue_outbox_event,
    mark_outbox_published,
    mark_outbox_retry_or_dead_letter,
    purge_published_outbox_events,
    replay_dead_letter_event,
)
from app.audit.service import sanitize_audit_details
from app.tenancy.models import Organization


def test_audit_details_strip_raw_pii() -> None:
    cleaned = sanitize_audit_details(
        {
            "email": "secret@corp.com",
            "full_name": "Alice",
            "workspace_id": "1234",
            "role": "editor",
        }
    )
    assert cleaned == {"workspace_id": "1234", "role": "editor"}


async def test_outbox_lease_recovery_dlq_dedup_and_delivery_retention(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    org_id = uuid.uuid4()
    agg_id = uuid.uuid4()
    dest_id = uuid.uuid4()

    async with db_session_factory() as session, session.begin():
        session.add(Organization(id=org_id, name="Outbox Org", slug=f"outbox-{org_id.hex[:6]}"))
        await session.flush()
        ev = await enqueue_outbox_event(
            session,
            organization_id=org_id,
            aggregate_type="document",
            aggregate_id=agg_id,
            event_type="document.published",
            payload={"version": 1},
            max_attempts=2,
        )
        ev_id = ev.id

    # Claim with worker-1, simulate crash by forcing expired lease
    async with db_session_factory() as session, session.begin():
        claimed = await claim_outbox_batch(session, worker_id="relay-1", lease_seconds=60)
        assert len(claimed) == 1
        claimed[0].locked_until = datetime.now(UTC) - timedelta(seconds=5)

    # worker-2 reclaims expired lease and fails twice -> dead_letter
    async with db_session_factory() as session, session.begin():
        reclaimed = await claim_outbox_batch(session, worker_id="relay-2", lease_seconds=60)
        assert len(reclaimed) == 1
        await mark_outbox_retry_or_dead_letter(session, reclaimed[0], error_message="broker down")
        assert reclaimed[0].status == "pending"

        reclaimed[0].next_attempt_at = datetime.now(UTC) - timedelta(seconds=1)
        await mark_outbox_retry_or_dead_letter(session, reclaimed[0], error_message="still down")
        assert reclaimed[0].status == "dead_letter"

    # Replay dead letter -> claim -> mark published -> track external delivery
    async with db_session_factory() as session, session.begin():
        replayed = await replay_dead_letter_event(session, organization_id=org_id, event_id=ev_id)
        assert replayed.status == "pending"

        claimed2 = await claim_outbox_batch(session, worker_id="relay-3", lease_seconds=60)
        assert len(claimed2) == 1
        await create_external_delivery(
            session,
            outbox_event=claimed2[0],
            channel="webhook",
            destination_id=dest_id,
        )
        await mark_outbox_published(session, claimed2[0])
        claimed2[0].published_at = datetime.now(UTC) - timedelta(days=30)

    # Consumer idempotency executes handler exactly once
    calls = 0

    async def _handle() -> None:
        nonlocal calls
        calls += 1

    async with db_session_factory() as session, session.begin():
        first = await consume_event_idempotently(
            session, consumer_name="webhook_dispatcher", event_id=ev_id, handler=_handle
        )
        second = await consume_event_idempotently(
            session, consumer_name="webhook_dispatcher", event_id=ev_id, handler=_handle
        )
        assert first is True
        assert second is False
        assert calls == 1

    # Purge published outbox events older than 14 days; external_deliveries MUST survive
    async with db_session_factory() as session, session.begin():
        purged = await purge_published_outbox_events(session, older_than_days=14)
        assert purged == 1

        deliv = (
            await session.execute(
                select(ExternalDelivery).where(ExternalDelivery.source_outbox_event_id == ev_id)
            )
        ).scalar_one_or_none()
        assert deliv is not None
        assert deliv.outbox_event_id is None
        assert deliv.event_type == "document.published"


async def test_relay_pending_outbox_once_success_and_broker_failure(
    db_session_factory: async_sessionmaker[AsyncSession],
    monkeypatch: object,
) -> None:
    from app.audit import tasks as outbox_tasks
    from app.audit.models import OutboxEvent

    org_id = uuid.uuid4()
    async with db_session_factory() as session, session.begin():
        session.add(Organization(id=org_id, name="Relay Org", slug=f"rel-{org_id.hex[:6]}"))
        await session.flush()
        ev = await enqueue_outbox_event(
            session,
            organization_id=org_id,
            aggregate_type="workspace",
            aggregate_id=uuid.uuid4(),
            event_type="membership.revoked",
            payload={"user": "u1"},
        )
        ev_id = ev.id

    monkeypatch.setattr(outbox_tasks, "get_session_factory", lambda: db_session_factory)  # type: ignore[attr-defined]

    # Simulate broker failure -> increments attempts and sets pending
    def _fail_send(*args: object, **kwargs: object) -> None:
        raise ConnectionError("Redis unavailable")

    monkeypatch.setattr(outbox_tasks.celery_app, "send_task", _fail_send)  # type: ignore[attr-defined]
    dispatched_fail = await outbox_tasks.relay_pending_outbox_once(worker_id="relay-test")
    assert dispatched_fail == 0

    async with db_session_factory() as session, session.begin():
        row = (
            await session.execute(select(OutboxEvent).where(OutboxEvent.id == ev_id))
        ).scalar_one()
        assert row.attempts == 1
        assert row.status == "pending"
        row.next_attempt_at = datetime.now(UTC) - timedelta(seconds=1)

    # Simulate broker ack -> marks published
    sent_calls: list[dict[str, object]] = []

    def _ok_send(*args: object, **kwargs: object) -> None:
        sent_calls.append(dict(kwargs))

    monkeypatch.setattr(outbox_tasks.celery_app, "send_task", _ok_send)  # type: ignore[attr-defined]
    dispatched_ok = await outbox_tasks.relay_pending_outbox_once(worker_id="relay-test")
    assert dispatched_ok == 1
    assert len(sent_calls) == 1
    assert sent_calls[0]["task_id"] == f"outbox-{ev_id}"


async def test_audit_logs_endpoint_supports_action_and_resource_filters(
    api_client: object,
) -> None:
    from httpx import AsyncClient

    client: AsyncClient = api_client  # type: ignore[assignment]
    reg = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "auditfilter@corp.com",
            "password": "StrongPassword!123",
            "full_name": "Audit Filter",
            "organization_name": "Audit Filter Org",
        },
    )
    assert reg.status_code == 201
    token = reg.json()["access_token"]
    user_id = reg.json()["user"]["id"]
    org_id = reg.json()["user"]["active_organization"]["id"]
    headers = {"Authorization": f"Bearer {token}", "X-Organization-ID": org_id}

    ws = await client.post("/api/v1/workspaces", headers=headers, json={"name": "FilterWS"})
    assert ws.status_code == 201
    ws_id = ws.json()["id"]

    roles = await client.get("/api/v1/roles", headers=headers)
    ws_role = next(r for r in roles.json() if r["scope"] == "workspace")
    upd = await client.patch(
        f"/api/v1/workspaces/{ws_id}/members/{user_id}",
        headers=headers,
        json={"role_id": ws_role["id"]},
    )
    assert upd.status_code == 200

    resp = await client.get(
        "/api/v1/admin/audit-logs?action=workspace_membership.role_updated&resource_type=workspace",
        headers=headers,
    )
    assert resp.status_code == 200
    items = resp.json()
    assert len(items) == 1
    assert items[0]["action"] == "workspace_membership.role_updated"
    assert items[0]["resource_type"] == "workspace"

    empty = await client.get(
        "/api/v1/admin/audit-logs?action=nonexistent.action",
        headers=headers,
    )
    assert empty.status_code == 200
    assert empty.json() == []


async def test_outbox_list_supports_limit_and_offset(api_client: object) -> None:
    from httpx import AsyncClient

    client: AsyncClient = api_client  # type: ignore[assignment]
    reg = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "outboxpage@corp.com",
            "password": "StrongPassword!123",
            "full_name": "Outbox Page",
            "organization_name": "Outbox Page Org",
        },
    )
    assert reg.status_code == 201
    token = reg.json()["access_token"]
    user_id = reg.json()["user"]["id"]
    org_id = reg.json()["user"]["active_organization"]["id"]
    headers = {"Authorization": f"Bearer {token}", "X-Organization-ID": org_id}

    ws = await client.post("/api/v1/workspaces", headers=headers, json={"name": "OutboxWS"})
    assert ws.status_code == 201
    ws_id = ws.json()["id"]

    roles = await client.get("/api/v1/roles", headers=headers)
    ws_role = next(r for r in roles.json() if r["scope"] == "workspace")
    await client.patch(
        f"/api/v1/workspaces/{ws_id}/members/{user_id}",
        headers=headers,
        json={"role_id": ws_role["id"]},
    )

    page1 = await client.get("/api/v1/admin/outbox?limit=1&offset=0", headers=headers)
    assert page1.status_code == 200
    assert len(page1.json()) == 1

    page2 = await client.get("/api/v1/admin/outbox?limit=1&offset=1", headers=headers)
    assert page2.status_code == 200
    assert page2.json() == []


def test_relay_outbox_sweep_runs_repeatedly_across_event_loops(monkeypatch: object) -> None:
    from app.audit import tasks as outbox_tasks

    calls = 0

    async def _fake_relay() -> int:
        nonlocal calls
        calls += 1
        return 0

    disposals = 0

    async def _fake_dispose() -> None:
        nonlocal disposals
        disposals += 1

    monkeypatch.setattr(outbox_tasks, "relay_pending_outbox_once", _fake_relay)  # type: ignore[attr-defined]
    monkeypatch.setattr(outbox_tasks, "dispose_engine", _fake_dispose)  # type: ignore[attr-defined]

    assert outbox_tasks.relay_outbox_sweep() == {"dispatched": 0}
    assert outbox_tasks.relay_outbox_sweep() == {"dispatched": 0}
    assert calls == 2
    assert disposals == 2


async def test_outbox_dispatch_task_is_registered_and_idempotent(
    db_session_factory: async_sessionmaker[AsyncSession],
    monkeypatch: object,
) -> None:
    from app.audit import tasks as outbox_tasks

    assert "documind.outbox.dispatch" in outbox_tasks.celery_app.tasks
    monkeypatch.setattr(outbox_tasks, "get_session_factory", lambda: db_session_factory)  # type: ignore[attr-defined]

    org_id = uuid.uuid4()
    ev_id = uuid.uuid4()
    first = await outbox_tasks._handle_dispatched_event(
        event_id=str(ev_id),
        organization_id=str(org_id),
        event_type="workspace.created",
        idempotency_key="k1",
    )
    second = await outbox_tasks._handle_dispatched_event(
        event_id=str(ev_id),
        organization_id=str(org_id),
        event_type="workspace.created",
        idempotency_key="k1",
    )
    assert first is True
    assert second is False
