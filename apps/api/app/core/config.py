"""Typed application configuration using Pydantic Settings."""

from functools import lru_cache
from typing import Literal, Self

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_DEV_JWT_SECRET = "dev-insecure-secret-key-must-be-replaced-32bytes"
_DEV_S3_ACCESS_KEY = "documind_minio"
_DEV_S3_SECRET_KEY = "documind_minio_secret"


class Settings(BaseSettings):
    """Central configuration for DocuMind API and worker processes."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_env: Literal["development", "test", "staging", "production"] = "development"
    app_name: str = "DocuMind"
    api_v1_prefix: str = "/api/v1"
    debug: bool = False
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:3000"])

    # Security & JWT
    jwt_secret_key: str = Field(
        default=_DEV_JWT_SECRET,
        min_length=32,
    )
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 7
    cookie_secure: bool = False
    cookie_samesite: Literal["lax", "strict", "none"] = "lax"
    csrf_cookie_name: str = "documind_csrf"
    refresh_cookie_name: str = "documind_refresh"
    csrf_header_name: str = "X-CSRF-Token"

    # Database
    database_url: str = "postgresql+asyncpg://documind_app:documind_app_dev@localhost:5432/documind"
    database_migrator_url: str = (
        "postgresql+asyncpg://documind_migrator:documind_migrator_dev@localhost:5432/documind"
    )
    database_pool_size: int = 10
    database_max_overflow: int = 10
    database_use_null_pool: bool = False

    # Redis & Celery
    redis_url: str = "redis://localhost:6379/0"
    celery_broker_url: str = "redis://localhost:6379/1"
    celery_result_backend: str = "redis://localhost:6379/2"

    # Object Storage (MinIO / S3)
    s3_endpoint_url: str = "http://localhost:9000"
    s3_access_key_id: str = _DEV_S3_ACCESS_KEY
    s3_secret_access_key: str = _DEV_S3_SECRET_KEY
    s3_bucket_name: str = "documind-storage"
    s3_region: str = "us-east-1"
    s3_use_ssl: bool = False

    @field_validator("cors_origins", mode="before")
    @classmethod
    def parse_cors_origins(cls, value: str | list[str]) -> list[str]:
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value

    @model_validator(mode="after")
    def validate_production_security(self) -> Self:
        """Fail fast if insecure development defaults are active in staging or production."""
        if self.app_env in {"staging", "production"}:
            if self.jwt_secret_key == _DEV_JWT_SECRET:
                raise ValueError("jwt_secret_key must be overridden in staging/production")
            if not self.cookie_secure:
                raise ValueError("cookie_secure must be True in staging/production")
            if (
                self.s3_access_key_id == _DEV_S3_ACCESS_KEY
                or self.s3_secret_access_key == _DEV_S3_SECRET_KEY
            ):
                raise ValueError("S3 credentials must be overridden in staging/production")
        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()
