"""Private S3/MinIO object storage abstraction with quarantine/vault prefixes (ADR-004)."""

from __future__ import annotations

from contextlib import closing
from functools import lru_cache
from typing import Protocol
from uuid import UUID

import boto3
from botocore.client import Config

from app.core.config import Settings, get_settings
from app.core.exceptions import DocuMindError

ALLOWED_UPLOAD_CONTENT_TYPES: frozenset[str] = frozenset(
    {
        "application/pdf",
        "text/plain",
        "text/markdown",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    }
)


def validate_upload_metadata(
    *,
    content_type: str,
    size_bytes: int,
    max_bytes: int = 50 * 1024 * 1024,
) -> None:
    """Validate upload MIME type and file size against platform limits."""
    normalized = content_type.split(";")[0].strip().lower()
    if normalized not in ALLOWED_UPLOAD_CONTENT_TYPES:
        raise DocuMindError(
            status_code=415,
            code="UNSUPPORTED_MEDIA_TYPE",
            message=f"Unsupported content type: {normalized or 'unknown'}",
        )
    if size_bytes <= 0:
        raise DocuMindError(
            status_code=400,
            code="EMPTY_FILE_NOT_ALLOWED",
            message="Uploaded file must not be empty.",
        )
    if size_bytes > max_bytes:
        raise DocuMindError(
            status_code=413,
            code="FILE_TOO_LARGE",
            message=f"Uploaded file exceeds maximum allowed size of {max_bytes} bytes.",
        )


def build_quarantine_key(*, organization_id: UUID, upload_id: UUID, object_uuid: UUID) -> str:
    """Return tenant-isolated quarantine S3 key."""
    return f"quarantine/{organization_id}/{upload_id}/{object_uuid}"


def build_vault_key(
    *,
    organization_id: UUID,
    workspace_id: UUID,
    document_id: UUID,
    version_number: int,
    object_uuid: UUID,
) -> str:
    """Return immutable tenant-isolated vault S3 key."""
    if version_number < 1:
        raise ValueError("version_number must be >= 1")
    return f"vault/{organization_id}/{workspace_id}/{document_id}/v{version_number}/{object_uuid}"


class ObjectStorageClient(Protocol):
    """Protocol for private object storage operations."""

    def generate_presigned_put_url(
        self,
        key: str,
        *,
        content_type: str,
        expires_in_seconds: int = 900,
    ) -> str: ...

    def generate_presigned_get_url(self, key: str, *, expires_in_seconds: int = 300) -> str: ...

    def head_object(self, key: str) -> dict[str, object]: ...

    def read_object_prefix(self, key: str, num_bytes: int = 8192) -> bytes: ...

    def promote_to_vault(self, quarantine_key: str, vault_key: str) -> None: ...

    def delete_object(self, key: str) -> None: ...


class S3StorageClient:
    """Boto3 S3/MinIO private storage implementation."""

    def __init__(self, settings: Settings | None = None) -> None:
        cfg = settings or get_settings()
        self._bucket = cfg.s3_bucket_name
        self._client = boto3.client(
            "s3",
            endpoint_url=cfg.s3_endpoint_url,
            aws_access_key_id=cfg.s3_access_key_id,
            aws_secret_access_key=cfg.s3_secret_access_key,
            region_name=cfg.s3_region,
            use_ssl=cfg.s3_use_ssl,
            config=Config(
                signature_version="s3v4",
                max_pool_connections=32,
                retries={"max_attempts": 3, "mode": "standard"},
            ),
        )

    def generate_presigned_put_url(
        self,
        key: str,
        *,
        content_type: str,
        expires_in_seconds: int = 900,
    ) -> str:
        url: str = self._client.generate_presigned_url(
            "put_object",
            Params={"Bucket": self._bucket, "Key": key, "ContentType": content_type},
            ExpiresIn=expires_in_seconds,
        )
        return url

    def generate_presigned_get_url(self, key: str, *, expires_in_seconds: int = 300) -> str:
        url: str = self._client.generate_presigned_url(
            "get_object",
            Params={"Bucket": self._bucket, "Key": key},
            ExpiresIn=expires_in_seconds,
        )
        return url

    def head_object(self, key: str) -> dict[str, object]:
        resp: dict[str, object] = self._client.head_object(Bucket=self._bucket, Key=key)
        return resp

    def read_object_prefix(self, key: str, num_bytes: int = 8192) -> bytes:
        resp = self._client.get_object(
            Bucket=self._bucket,
            Key=key,
            Range=f"bytes=0-{max(0, num_bytes - 1)}",
        )
        with closing(resp["Body"]) as body:
            data: bytes = body.read()
        return data

    def promote_to_vault(self, quarantine_key: str, vault_key: str) -> None:
        self._client.copy_object(
            Bucket=self._bucket,
            CopySource={"Bucket": self._bucket, "Key": quarantine_key},
            Key=vault_key,
        )
        self._client.delete_object(Bucket=self._bucket, Key=quarantine_key)

    def delete_object(self, key: str) -> None:
        self._client.delete_object(Bucket=self._bucket, Key=key)

    def delete_objects_batch(self, keys: list[str]) -> None:
        if not keys:
            return
        for i in range(0, len(keys), 1000):
            chunk = keys[i : i + 1000]
            self._client.delete_objects(
                Bucket=self._bucket,
                Delete={"Objects": [{"Key": k} for k in chunk]},
            )


@lru_cache(maxsize=1)
def get_storage_client() -> S3StorageClient:
    """Return a cached S3StorageClient instance reusing its HTTP connection pool."""
    return S3StorageClient()
