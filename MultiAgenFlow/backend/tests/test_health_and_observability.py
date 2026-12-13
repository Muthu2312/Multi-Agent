"""Tests for health probes, correlation IDs, Prometheus metrics, and secret redaction."""

from __future__ import annotations

from httpx import AsyncClient

from app.core.config import Settings
from app.core.database import prepare_async_engine_config
from app.observability.logging import _redact_value


async def test_health_endpoints_and_correlation_id(test_client: AsyncClient) -> None:
    live_resp = await test_client.get("/api/v1/health/live")
    assert live_resp.status_code == 200
    assert live_resp.json()["status"] == "alive"
    assert "X-Correlation-ID" in live_resp.headers

    ready_resp = await test_client.get(
        "/api/v1/health/ready",
        headers={"X-Correlation-ID": "req_custom_trace_123"},
    )
    assert ready_resp.status_code == 200
    body = ready_resp.json()
    assert body["status"] in {"healthy", "degraded"}
    db_probe = next(s for s in body["services"] if s["name"] == "database")
    assert db_probe["healthy"] is True
    assert ready_resp.headers["X-Correlation-ID"] == "req_custom_trace_123"


async def test_prometheus_metrics_endpoint(test_client: AsyncClient) -> None:
    await test_client.get("/api/v1/health/live")
    metrics_resp = await test_client.get("/metrics")
    assert metrics_resp.status_code == 200
    assert "maf_http_requests_total" in metrics_resp.text


def test_secret_redaction_in_structured_logs() -> None:
    payload = {
        "password": "SuperSecretPassword!",
        "nested": {
            "api_key": "maf_12345",
            "note": "Authorization header Bearer abc.def.ghi and sk-1234567890abcdef1234",
        },
    }
    redacted = _redact_value(payload)
    assert redacted["password"] == "[REDACTED]"
    assert redacted["nested"]["api_key"] == "[REDACTED]"
    assert "abc.def.ghi" not in redacted["nested"]["note"]
    assert "sk-1234567890" not in redacted["nested"]["note"]


def test_neon_database_url_normalization() -> None:
    neon_uri = (
        "postgresql://neondb_owner:secret@ep-demo-123.us-east-2.aws.neon.tech/"
        "neondb?sslmode=require&channel_binding=require"
    )
    normalized = Settings(database_url=neon_uri)
    assert normalized.database_url.startswith("postgresql+asyncpg://")
    assert normalized.sync_database_url.startswith("postgresql+psycopg2://")
    assert "sslmode=require" in normalized.sync_database_url

    clean_url, connect_args = prepare_async_engine_config(normalized.database_url)
    assert "sslmode" not in clean_url
    assert "channel_binding" not in clean_url
    assert connect_args == {"ssl": "require"}


def test_upstash_blob_storage_dispatch(monkeypatch) -> None:
    from types import SimpleNamespace
    from app.core import minio_client

    calls: list[tuple] = []

    class FakeBucket:
        def __init__(self, token: str) -> None:
            calls.append(("init", token))

        def list(self, limit: int = 1):
            calls.append(("list", limit))
            return []

        def put(self, path: str, body: bytes, content_type: str | None = None):
            calls.append(("put", path, body, content_type))

        def get(self, path: str):
            calls.append(("get", path))
            return SimpleNamespace(content=b"hello upstash")

        def delete(self, path: str):
            calls.append(("delete", path))

        def signed_upload_url(self, path: str, expires_in: int = 900):
            return SimpleNamespace(url=f"https://blob.upstash.io/upload/{path}?exp={expires_in}")

        def signed_read_url(self, path: str, expires_in: int = 900):
            return SimpleNamespace(url=f"https://blob.upstash.io/read/{path}?exp={expires_in}")

    monkeypatch.setattr(minio_client, "UpstashBucket", FakeBucket)
    monkeypatch.setattr(
        minio_client,
        "get_settings",
        lambda: Settings(upstash_blob_token="tok_test_upstash"),
    )
    monkeypatch.setattr(minio_client, "_upstash_bucket", None)

    ok, detail = minio_client.check_minio_health()
    assert ok is True
    assert detail == "upstash_blob_ready"

    minio_client.put_object_bytes(
        bucket="ignored",
        object_key="tenants/t1/doc.txt",
        data=b"hello upstash",
        content_type="text/plain",
    )
    assert minio_client.get_object_bytes(bucket="ignored", object_key="tenants/t1/doc.txt") == b"hello upstash"
    assert "upload/tenants/t1/doc.txt" in minio_client.presign_put_url(bucket="ignored", object_key="tenants/t1/doc.txt")
    assert "read/tenants/t1/doc.txt" in minio_client.presign_get_url(bucket="ignored", object_key="tenants/t1/doc.txt")
    minio_client.delete_object(bucket="ignored", object_key="tenants/t1/doc.txt")
    assert ("delete", "tenants/t1/doc.txt") in calls


def test_upstash_redis_url_normalization() -> None:
    cfg = Settings(
        redis_url="redis://default:secret@legible-koi-228742.upstash.io:6379",
        celery_broker_url="redis://default:secret@legible-koi-228742.upstash.io:6379/1",
        celery_result_backend="rediss://default:secret@legible-koi-228742.upstash.io:6379/2",
    )
    assert cfg.redis_url == "rediss://default:secret@legible-koi-228742.upstash.io:6379/0"
    assert cfg.celery_broker_url == "rediss://default:secret@legible-koi-228742.upstash.io:6379/0"
    assert cfg.celery_result_backend == "rediss://default:secret@legible-koi-228742.upstash.io:6379/0"


async def test_cloudflare_worker_cors_origin_allowed(test_client: AsyncClient) -> None:
    for origin in (
        "https://multi-agent.mutharasansword.workers.dev",
        "https://multiagenflow.demo-account.workers.dev",
    ):
        resp = await test_client.options(
            "/api/v1/auth/register",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type",
            },
        )
        assert resp.status_code == 200
        assert resp.headers.get("access-control-allow-origin") == origin
