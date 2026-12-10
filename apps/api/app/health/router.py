"""Liveness and readiness endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, status
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db_session
from app.core.exceptions import DocuMindError

router = APIRouter(tags=["health"])


@router.get(
    "/health/live",
    summary="Liveness probe",
    description="Lightweight process liveness check returning HTTP 200 when the API process is up.",
)
async def liveness() -> dict[str, str]:
    """Process liveness check."""
    return {"status": "ok"}


@router.get(
    "/health/ready",
    summary="Readiness probe",
    description=(
        "Application readiness probe verifying database connectivity "
        "before serving traffic."
    ),
)
async def readiness(
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, str]:
    """Application readiness probe verifying database connectivity."""
    try:
        await session.execute(text("SELECT 1"))
    except Exception as exc:
        raise DocuMindError(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="SERVICE_UNAVAILABLE",
            message="Database readiness check failed.",
        ) from exc
    return {"status": "ready"}
