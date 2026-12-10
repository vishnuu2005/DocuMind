"""Unit tests for typed application configuration and security guards."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.core.config import Settings


def test_development_defaults_allowed() -> None:
    cfg = Settings(app_env="development")
    assert cfg.app_env == "development"
    assert cfg.cookie_secure is False


def test_production_rejects_insecure_defaults() -> None:
    with pytest.raises(ValidationError, match="jwt_secret_key"):
        Settings(
            app_env="production",
            cookie_secure=True,
            s3_access_key_id="prod-key",
            s3_secret_access_key="prod-secret",
        )

    with pytest.raises(ValidationError, match="cookie_secure"):
        Settings(
            app_env="staging",
            jwt_secret_key="a-very-strong-production-secret-key-32-chars",
            cookie_secure=False,
            s3_access_key_id="prod-key",
            s3_secret_access_key="prod-secret",
        )

    with pytest.raises(ValidationError, match="S3 credentials"):
        Settings(
            app_env="production",
            jwt_secret_key="a-very-strong-production-secret-key-32-chars",
            cookie_secure=True,
        )


def test_production_accepts_hardened_settings() -> None:
    cfg = Settings(
        app_env="production",
        jwt_secret_key="a-very-strong-production-secret-key-32-chars",
        cookie_secure=True,
        s3_access_key_id="prod-key",
        s3_secret_access_key="prod-secret",
    )
    assert cfg.app_env == "production"
    assert cfg.cookie_secure is True
