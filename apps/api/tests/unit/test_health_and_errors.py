"""Unit tests for FastAPI core health endpoints, request IDs, and error envelopes."""

from __future__ import annotations

from collections.abc import AsyncIterator

from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.testclient import TestClient

from app.core.database import get_db_session
from app.core.exceptions import DocuMindError
from app.main import create_app


class _HealthySession:
    async def execute(self, _: object) -> None:
        return None


class _BrokenSession:
    async def execute(self, _: object) -> None:
        raise RuntimeError("connection refused")


def test_health_live_and_ready() -> None:
    app = create_app()

    async def _override_healthy() -> AsyncIterator[_HealthySession]:
        yield _HealthySession()

    app.dependency_overrides[get_db_session] = _override_healthy
    client = TestClient(app)

    live_resp = client.get("/health/live")
    assert live_resp.status_code == 200
    assert live_resp.json() == {"status": "ok"}
    assert live_resp.headers["X-Request-ID"].startswith("req_")

    ready_resp = client.get("/health/ready")
    assert ready_resp.status_code == 200
    assert ready_resp.json() == {"status": "ready"}


def test_health_ready_returns_503_when_db_unavailable() -> None:
    app = create_app()

    async def _override_broken() -> AsyncIterator[_BrokenSession]:
        yield _BrokenSession()

    app.dependency_overrides[get_db_session] = _override_broken
    client = TestClient(app)

    ready_resp = client.get("/health/ready")
    assert ready_resp.status_code == 503
    assert ready_resp.json()["error"]["code"] == "SERVICE_UNAVAILABLE"


def test_domain_error_envelope_and_request_id_echo() -> None:
    app: FastAPI = create_app()

    @app.get("/boom")
    async def boom() -> None:
        raise DocuMindError(
            status_code=403,
            code="TENANT_ACCESS_DENIED",
            message="Workspace access denied.",
            details={"workspace": "legal"},
        )

    client = TestClient(app)
    resp = client.get("/boom", headers={"X-Request-ID": "req_custom_123"})
    assert resp.status_code == 403
    assert resp.headers["X-Request-ID"] == "req_custom_123"
    assert resp.json() == {
        "error": {
            "code": "TENANT_ACCESS_DENIED",
            "message": "Workspace access denied.",
            "request_id": "req_custom_123",
            "details": {"workspace": "legal"},
        }
    }


def test_http_and_validation_errors_preserve_request_id() -> None:
    app: FastAPI = create_app()

    @app.get("/needs-int")
    async def needs_int(count: int) -> dict[str, int]:
        return {"count": count}

    @app.get("/missing-item")
    async def missing_item() -> None:
        raise HTTPException(status_code=404, detail="Missing item")

    client = TestClient(app)
    val_resp = client.get("/needs-int?count=abc", headers={"X-Request-ID": "req_val_42"})
    assert val_resp.status_code == 422
    assert val_resp.headers["X-Request-ID"] == "req_val_42"
    assert val_resp.json()["error"]["code"] == "VALIDATION_ERROR"
    assert val_resp.json()["error"]["request_id"] == "req_val_42"

    not_found = client.get("/missing-item", headers={"X-Request-ID": "req_404_99"})
    assert not_found.status_code == 404
    assert not_found.headers["X-Request-ID"] == "req_404_99"
    assert not_found.json()["error"]["code"] == "HTTP_404"
    assert not_found.json()["error"]["request_id"] == "req_404_99"


def test_json_log_formatter_redacts_sensitive_meta_keys() -> None:
    import json
    import logging

    from app.core.logging import JsonLogFormatter

    formatter = JsonLogFormatter()
    record = logging.LogRecord(
        name="documind.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="auth event",
        args=(),
        exc_info=None,
    )
    record.meta = {"authorization": "Bearer secret", "workspace_id": "ws-1"}
    parsed = json.loads(formatter.format(record))
    assert parsed["meta"]["authorization"] == "[REDACTED]"
    assert parsed["meta"]["workspace_id"] == "ws-1"


def test_http_exception_forwards_custom_headers() -> None:
    app: FastAPI = create_app()

    @app.get("/rate-limited")
    async def rate_limited() -> None:
        raise HTTPException(
            status_code=429,
            detail="Too many requests",
            headers={"Retry-After": "60", "X-RateLimit-Remaining": "0"},
        )

    client = TestClient(app)
    resp = client.get("/rate-limited")
    assert resp.status_code == 429
    assert resp.headers["Retry-After"] == "60"
    assert resp.headers["X-RateLimit-Remaining"] == "0"
    assert resp.json()["error"]["code"] == "HTTP_429"
    assert resp.json()["error"]["message"] == "Too many requests"


def test_validation_error_serializes_exception_ctx() -> None:
    app: FastAPI = create_app()

    @app.get("/raw-validation-exc")
    async def raw_validation_exc() -> None:
        raise RequestValidationError(
            [
                {
                    "loc": ("query", "q"),
                    "msg": "Invalid query",
                    "type": "value_error",
                    "ctx": {"error": ValueError("non-json-exception")},
                }
            ]
        )

    client = TestClient(app)
    raw_resp = client.get("/raw-validation-exc")
    assert raw_resp.status_code == 422
    body = raw_resp.json()
    assert body["error"]["code"] == "VALIDATION_ERROR"
    assert body["error"]["details"]["errors"][0]["ctx"]["error"] == "non-json-exception"


def test_unhandled_exception_returns_standard_error_envelope() -> None:
    app: FastAPI = create_app()

    @app.get("/crash")
    async def crash() -> None:
        raise RuntimeError("sensitive internal detail")

    client = TestClient(app, raise_server_exceptions=False)
    resp = client.get("/crash", headers={"X-Request-ID": "req_crash_999"})
    assert resp.status_code == 500
    assert resp.json() == {
        "error": {
            "code": "INTERNAL_SERVER_ERROR",
            "message": "An unexpected internal error occurred.",
            "request_id": "req_crash_999",
            "details": {},
        }
    }


def test_security_headers_present_on_responses() -> None:
    app = create_app()
    client = TestClient(app)
    resp = client.get("/health/live")
    assert resp.status_code == 200
    assert resp.headers["X-Content-Type-Options"] == "nosniff"
    assert resp.headers["X-Frame-Options"] == "DENY"
    assert resp.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"


def test_cors_preflight_exposes_request_id_and_allows_tenant_headers() -> None:
    app = create_app()
    client = TestClient(app)
    preflight = client.options(
        "/health/live",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "Authorization, X-Organization-ID, X-CSRF-Token",
        },
    )
    assert preflight.status_code == 200
    assert preflight.headers["access-control-allow-origin"] == "http://localhost:3000"
