"""Password hashing (Argon2id), JWT access tokens, refresh tokens, and CSRF helpers."""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError

from app.core.config import Settings, get_settings

_ph = PasswordHasher(time_cost=2, memory_cost=65536, parallelism=2)


def hash_password(password: str) -> str:
    """Hash a plaintext password using Argon2id."""
    return _ph.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    """Verify a plaintext password against an Argon2id hash."""
    try:
        return _ph.verify(password_hash, password)
    except (VerifyMismatchError, InvalidHashError):
        return False


def generate_opaque_token() -> str:
    """Return a URL-safe CSPRNG secret token."""
    return secrets.token_urlsafe(48)


def hash_token(raw_token: str) -> str:
    """Compute SHA-256 hex digest of an opaque refresh/invite token."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def create_access_token(
    *,
    user_id: UUID,
    auth_epoch: int,
    organization_id: UUID | None = None,
    settings: Settings | None = None,
) -> str:
    """Create a short-lived signed JWT access token."""
    cfg = settings or get_settings()
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "auth_epoch": auth_epoch,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=cfg.access_token_expire_minutes)).timestamp()),
        "type": "access",
    }
    if organization_id is not None:
        payload["org_id"] = str(organization_id)
    return jwt.encode(payload, cfg.jwt_secret_key, algorithm=cfg.jwt_algorithm)


def decode_access_token(token: str, settings: Settings | None = None) -> dict[str, Any]:
    """Decode and validate a JWT access token."""
    cfg = settings or get_settings()
    payload: dict[str, Any] = jwt.decode(
        token,
        cfg.jwt_secret_key,
        algorithms=[cfg.jwt_algorithm],
        options={"require": ["sub", "exp", "auth_epoch", "type"]},
    )
    if payload.get("type") != "access":
        raise jwt.InvalidTokenError("Invalid token type")
    return payload


def constant_time_compare(val_a: str, val_b: str) -> bool:
    """Timing-safe string comparison for CSRF validation."""
    return hmac.compare_digest(val_a.encode("utf-8"), val_b.encode("utf-8"))


def validate_password_policy(password: str, *, email: str | None = None) -> None:
    """Validate minimum password complexity and reject trivial or blank passwords."""
    if len(password) < 10 or len(password) > 128:
        raise ValueError("Password must be between 10 and 128 characters.")
    if not password.strip():
        raise ValueError("Password must not be blank or whitespace-only.")
    if email:
        local_part = email.split("@")[0].strip().lower()
        if local_part and local_part in password.lower() and len(local_part) >= 4:
            raise ValueError("Password must not contain your email username.")
