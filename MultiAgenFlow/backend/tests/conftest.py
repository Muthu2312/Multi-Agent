"""Pytest configuration and isolated database fixtures for Phase 1 backend tests."""

from __future__ import annotations

import os
from collections.abc import AsyncGenerator
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import get_settings
from app.core.database import Base, get_engine, get_session_factory, reset_db_engine
from app.main import create_app
from app.security.rbac import seed_bootstrap_data


@pytest.fixture
async def test_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncGenerator[AsyncClient, None]:
    db_file = tmp_path / "test_phase1.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("APP_ENV", "testing")
    monkeypatch.setenv("LOG_FORMAT", "json")
    monkeypatch.setenv("JWT_SECRET_KEY", "test_secret_key_for_unit_tests_at_least_32_bytes_long")
    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "1000")

    get_settings.cache_clear()
    reset_db_engine()

    engine = get_engine()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with get_session_factory()() as session:
        await seed_bootstrap_data(session)

    app = create_app()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client

    await engine.dispose()
    reset_db_engine()
    get_settings.cache_clear()
