"""MinIO S3-compatible object storage client wrapper."""

from __future__ import annotations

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


def ensure_default_bucket() -> None:
    settings = get_settings()
    client = get_minio_client()
    if not client.bucket_exists(settings.minio_default_bucket):
        client.make_bucket(settings.minio_default_bucket)
