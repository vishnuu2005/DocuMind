"""DocuMind FastAPI application factory."""

from __future__ import annotations

import uuid

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.base import RequestResponseEndpoint

from app.audit.router import router as audit_router
from app.auth.router import router as auth_router
from app.core.config import Settings, get_settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import configure_logging, request_id_ctx
from app.health.router import router as health_router
from app.rbac.router import router as rbac_router
from app.tenancy.router import router as tenancy_router
from app.users.router import router as users_router
from app.workspaces.router import router as workspaces_router


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure a FastAPI instance."""
    cfg = settings or get_settings()
    configure_logging("DEBUG" if cfg.debug else "INFO")

    app = FastAPI(
        title=cfg.app_name,
        version="0.1.0",
        docs_url=f"{cfg.api_v1_prefix}/docs",
        openapi_url=f"{cfg.api_v1_prefix}/openapi.json",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "X-Organization-ID",
            "X-CSRF-Token",
            "X-Request-ID",
        ],
        expose_headers=["X-Request-ID"],
    )

    @app.middleware("http")
    async def request_id_middleware(
        request: Request,
        call_next: RequestResponseEndpoint,
    ) -> Response:
        req_id = request.headers.get("X-Request-ID") or f"req_{uuid.uuid4().hex[:16]}"
        token = request_id_ctx.set(req_id)
        try:
            response = await call_next(request)
            response.headers["X-Request-ID"] = req_id
            response.headers.setdefault("X-Content-Type-Options", "nosniff")
            response.headers.setdefault("X-Frame-Options", "DENY")
            response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
            return response
        finally:
            request_id_ctx.reset(token)

    register_exception_handlers(app)
    app.include_router(health_router)

    v1_prefix = cfg.api_v1_prefix
    app.include_router(auth_router, prefix=v1_prefix)
    app.include_router(tenancy_router, prefix=v1_prefix)
    app.include_router(rbac_router, prefix=v1_prefix)
    app.include_router(workspaces_router, prefix=v1_prefix)
    app.include_router(users_router, prefix=v1_prefix)
    app.include_router(audit_router, prefix=v1_prefix)
    return app


app = create_app()
