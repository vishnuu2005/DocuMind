"""Unit tests for the FastAPI sliding-window RateLimiter."""

from __future__ import annotations

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from app.core.rate_limit import RateLimiter


def test_rate_limiter_enforces_quota_and_sets_retry_after() -> None:
    app = FastAPI()
    limiter = RateLimiter(max_requests=2, window_seconds=60)

    @app.get("/limited", dependencies=[Depends(limiter)])
    async def limited() -> dict[str, bool]:
        return {"ok": True}

    client = TestClient(app)
    assert client.get("/limited").status_code == 200
    assert client.get("/limited").status_code == 200

    blocked = client.get("/limited")
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) >= 1

    limiter.reset()
    assert client.get("/limited").status_code == 200
