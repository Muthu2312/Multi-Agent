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
