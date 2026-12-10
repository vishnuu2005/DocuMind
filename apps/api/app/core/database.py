"""Async SQLAlchemy engine, session factory, and safe transaction-scoped tenant context."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID

from fastapi import Depends
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from app.core.config import Settings, get_settings
from app.core.logging import org_id_ctx


def build_engine(settings: Settings | None = None) -> AsyncEngine:
    """Create the async SQLAlchemy engine respecting PgBouncer NullPool configuration."""
    cfg = settings or get_settings()
    if cfg.database_use_null_pool:
        return create_async_engine(cfg.database_url, poolclass=NullPool, echo=cfg.debug)
    return create_async_engine(
        cfg.database_url,
        pool_size=cfg.database_pool_size,
        max_overflow=cfg.database_max_overflow,
        pool_pre_ping=True,
        echo=cfg.debug,
    )


_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    """Return lazily initialized async session maker."""
    global _engine, _session_factory
    if _session_factory is None:
        _engine = build_engine()
        _session_factory = async_sessionmaker(
            _engine,
            class_=AsyncSession,
            expire_on_commit=False,
            autoflush=False,
        )
    return _session_factory


async def dispose_engine() -> None:
    """Dispose the cached async engine and reset the session factory."""
    global _engine, _session_factory
    if _engine is not None:
        await _engine.dispose()
        _engine = None
        _session_factory = None


async def set_tenant_context(session: AsyncSession, organization_id: UUID) -> None:
    """Bind app.current_org_id strictly for the active transaction (ADR-002)."""
    if not isinstance(organization_id, UUID):
        raise TypeError("organization_id must be a UUID instance")
    if not session.in_transaction():
        raise RuntimeError("Tenant context requires an active transaction")

    dialect_name = session.bind.dialect.name if session.bind is not None else ""
    org_id_ctx.set(str(organization_id))
    if dialect_name == "postgresql":
        await session.execute(
            text("SELECT set_config('app.current_org_id', :org_id, true)"),
            {"org_id": str(organization_id)},
        )


async def get_db_session() -> AsyncIterator[AsyncSession]:
    """Yield an explicit transaction-bounded database session."""
    factory = get_session_factory()
    token = org_id_ctx.set(org_id_ctx.get())
    try:
        async with factory() as session, session.begin():
            yield session
    finally:
        org_id_ctx.reset(token)


@asynccontextmanager
async def tenant_transaction(
    organization_id: UUID,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
) -> AsyncIterator[AsyncSession]:
    """Open an explicit transaction with tenant RLS context (intended for Celery workers)."""
    factory = session_factory or get_session_factory()
    token = org_id_ctx.set(org_id_ctx.get())
    try:
        async with factory() as session, session.begin():
            await set_tenant_context(session, organization_id)
            yield session
    finally:
        org_id_ctx.reset(token)


async def get_settings_dep() -> Settings:
    return get_settings()


DbSession = AsyncSession
SettingsDep = Depends(get_settings_dep)
