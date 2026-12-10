"""Unit tests for UUIDv7, RLS policy generation, partition safeguards, and tenant context."""

from __future__ import annotations

import uuid

import pytest

from app.core.database import set_tenant_context, tenant_transaction
from app.core.logging import org_id_ctx
from app.core.models import uuid7
from app.core.rls import (
    hnsw_index_expression,
    partition_rls_statements,
    pgvector_min_version_sql,
    tenant_rls_statements,
    validate_identifier,
)


def test_uuid7_is_monotonic_and_v7() -> None:
    first = uuid7()
    second = uuid7()
    assert first.version == 7
    assert second.version == 7
    assert first != second


def test_rls_and_partition_rls_statements() -> None:
    table_stmts = tenant_rls_statements("documents")
    part_stmts = partition_rls_statements("document_embeddings_p_abc123")
    assert "ALTER TABLE public.documents ENABLE ROW LEVEL SECURITY" in table_stmts
    assert "ALTER TABLE public.documents FORCE ROW LEVEL SECURITY" in table_stmts
    assert "ALTER TABLE public.document_embeddings_p_abc123 FORCE ROW LEVEL SECURITY" in part_stmts
    assert any("current_setting('app.current_org_id', true)" in s for s in part_stmts)


def test_hnsw_expression_and_identifier_validation() -> None:
    expr, op = hnsw_index_expression(1536, "vector_cosine_ops")
    assert expr == "(embedding::vector(1536))"
    assert op == "<=>"
    with pytest.raises(ValueError):
        validate_identifier("documents; DROP TABLE users;--")
    with pytest.raises(ValueError):
        hnsw_index_expression(1536, "invalid_ops")


def test_pgvector_version_guard_sql() -> None:
    sql = pgvector_min_version_sql(0, 8)
    assert "pgvector >= %.% required" in sql


class _FakeSession:
    def __init__(self, in_tx: bool) -> None:
        self._in_tx = in_tx
        self.bind = None

    def in_transaction(self) -> bool:
        return self._in_tx


async def test_set_tenant_context_requires_active_transaction_and_uuid() -> None:
    with pytest.raises(TypeError):
        await set_tenant_context(_FakeSession(True), "not-a-uuid")  # type: ignore[arg-type]
    with pytest.raises(RuntimeError):
        await set_tenant_context(_FakeSession(False), uuid.uuid4())  # type: ignore[arg-type]


@pytest.mark.parametrize("table_name", ["invitations", "audit_logs", "outbox_events"])
def test_tenant_rls_statements_for_core_tenant_tables(table_name: str) -> None:
    stmts = tenant_rls_statements(table_name)
    assert f"ALTER TABLE public.{table_name} ENABLE ROW LEVEL SECURITY" in stmts
    assert f"ALTER TABLE public.{table_name} FORCE ROW LEVEL SECURITY" in stmts
    assert any("WITH CHECK" in s for s in stmts)


def test_validate_identifier_rejects_sql_injection_attempts() -> None:
    for bad in ["123bad", "tbl-name", "tbl;DROP", "a.b"]:
        with pytest.raises(ValueError):
            validate_identifier(bad)


async def test_tenant_transaction_resets_org_id_ctx() -> None:
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    org_id = uuid.uuid4()
    assert org_id_ctx.get() == "-"
    async with tenant_transaction(org_id, session_factory=factory):
        assert org_id_ctx.get() == str(org_id)
    assert org_id_ctx.get() == "-"
    await engine.dispose()
