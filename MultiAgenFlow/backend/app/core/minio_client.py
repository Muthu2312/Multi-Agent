"""Object storage client wrapper supporting Upstash Blob (when UPSTASH_BLOB_TOKEN is set) and MinIO S3 fallback."""

from __future__ import annotations

import io
from datetime import timedelta
from pathlib import Path

from minio import Minio
from upstash_blob import Bucket as UpstashBucket

from app.core.config import get_settings

_minio_client: Minio | None = None
_upstash_bucket: UpstashBucket | None = None
_upstash_token_cached: str = ""


def _use_upstash() -> bool:
    return bool(get_settings().upstash_blob_token.strip())


def get_upstash_bucket() -> UpstashBucket:
    global _upstash_bucket, _upstash_token_cached
    token = get_settings().upstash_blob_token.strip()
    if _upstash_bucket is None or token != _upstash_token_cached:
        _upstash_bucket = UpstashBucket(token=token)
        _upstash_token_cached = token
    return _upstash_bucket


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
        if _use_upstash():
            bucket = get_upstash_bucket()
            bucket.list(limit=1)
            return True, "upstash_blob_ready"
        settings = get_settings()
        client = get_minio_client()
        exists = client.bucket_exists(settings.minio_default_bucket)
        return True, "bucket_ready" if exists else "connected_no_default_bucket"
    except Exception as exc:
        return False, str(exc)


def ensure_default_bucket() -> str:
    if _use_upstash():
        return "upstash-blob"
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
    if _use_upstash():
        upstash = get_upstash_bucket()
        upstash.put(object_key, data, content_type=content_type)
        return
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
    if _use_upstash():
        upstash = get_upstash_bucket()
        return bytes(upstash.get(object_key).content)
    client = get_minio_client()
    response = client.get_object(bucket_name=bucket, object_name=object_key)
    try:
        return response.read()
    finally:
        response.close()
        response.release_conn()


def delete_object(*, bucket: str, object_key: str) -> None:
    if _use_upstash():
        upstash = get_upstash_bucket()
        upstash.delete(object_key)
        return
    client = get_minio_client()
    client.remove_object(bucket_name=bucket, object_name=object_key)


def presign_put_url(*, bucket: str, object_key: str, expires_seconds: int = 900) -> str:
    if _use_upstash():
        upstash = get_upstash_bucket()
        return upstash.signed_upload_url(object_key, expires_in=expires_seconds).url
    client = get_minio_client()
    if not client.bucket_exists(bucket):
        client.make_bucket(bucket)
    return client.presigned_put_object(
        bucket_name=bucket,
        object_name=object_key,
        expires=timedelta(seconds=expires_seconds),
    )


def presign_get_url(*, bucket: str, object_key: str, expires_seconds: int = 900) -> str:
    if _use_upstash():
        upstash = get_upstash_bucket()
        return upstash.signed_read_url(object_key, expires_in=expires_seconds).url
    client = get_minio_client()
    return client.presigned_get_object(
        bucket_name=bucket,
        object_name=object_key,
        expires=timedelta(seconds=expires_seconds),
    )
