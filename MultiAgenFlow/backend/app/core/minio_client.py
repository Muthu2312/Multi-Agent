"""MinIO S3-compatible object storage client wrapper with upload, download, and presigned URLs."""

from __future__ import annotations

import io
from datetime import timedelta
from pathlib import Path

from minio import Minio

from app.core.config import get_settings

_minio_client: Minio | None = None


def get_minio_client() -> Minio:
    global _minio_client
    if _minio_client is None:
        settings = get_settings()
        _minio_client = Minio(
            settings.minio_endpoint,
            access_key=settings.minio_access_key,
            secret_key=settings.minio_secret_key,
            secure=settings.minio_secure,
        )
    return _minio_client


def check_minio_health() -> tuple[bool, str]:
    try:
        settings = get_settings()
        client = get_minio_client()
        exists = client.bucket_exists(settings.minio_default_bucket)
        return True, "bucket_ready" if exists else "connected_no_default_bucket"
    except Exception as exc:
        return False, str(exc)


def ensure_default_bucket() -> str:
    settings = get_settings()
    client = get_minio_client()
    if not client.bucket_exists(settings.minio_default_bucket):
        client.make_bucket(settings.minio_default_bucket)
    return settings.minio_default_bucket


def build_object_key(
    *, tenant_id: str, project_id: str, file_id: str, version: int, filename: str
) -> str:
    safe_name = Path(filename).name
    return f"tenants/{tenant_id}/projects/{project_id}/files/{file_id}/v{version}/{safe_name}"


def put_object_bytes(*, bucket: str, object_key: str, data: bytes, content_type: str) -> None:
    client = get_minio_client()
    if not client.bucket_exists(bucket):
        client.make_bucket(bucket)
    client.put_object(
        bucket_name=bucket,
        object_name=object_key,
        data=io.BytesIO(data),
        length=len(data),
        content_type=content_type,
    )


def get_object_bytes(*, bucket: str, object_key: str) -> bytes:
    client = get_minio_client()
    response = client.get_object(bucket_name=bucket, object_name=object_key)
    try:
        return response.read()
    finally:
        response.close()
        response.release_conn()


def delete_object(*, bucket: str, object_key: str) -> None:
    client = get_minio_client()
    client.remove_object(bucket_name=bucket, object_name=object_key)


def presign_put_url(*, bucket: str, object_key: str, expires_seconds: int = 900) -> str:
    client = get_minio_client()
    if not client.bucket_exists(bucket):
        client.make_bucket(bucket)
    return client.presigned_put_object(
        bucket_name=bucket,
        object_name=object_key,
        expires=timedelta(seconds=expires_seconds),
    )


def presign_get_url(*, bucket: str, object_key: str, expires_seconds: int = 900) -> str:
    client = get_minio_client()
    return client.presigned_get_object(
        bucket_name=bucket,
        object_name=object_key,
        expires=timedelta(seconds=expires_seconds),
    )
