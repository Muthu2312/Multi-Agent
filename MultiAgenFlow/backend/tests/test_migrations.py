"""Tests verifying Alembic migrations apply cleanly upgrade and downgrade."""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

from app.core.config import get_settings


def test_alembic_upgrade_and_downgrade(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db_path = tmp_path / "alembic_test.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{db_path.as_posix()}")
    get_settings.cache_clear()

    backend_dir = Path(__file__).resolve().parents[1]
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "migrations"))

    command.upgrade(cfg, "head")

    sync_engine = create_engine(f"sqlite:///{db_path.as_posix()}")
    tables = set(inspect(sync_engine).get_table_names())
    expected_tables = {
        "tenants",
        "users",
        "roles",
        "permissions",
        "role_permissions",
        "user_roles",
        "refresh_sessions",
        "api_keys",
        "workspaces",
        "projects",
        "audit_logs",
        "files",
        "file_versions",
        "file_processing_jobs",
        "documents",
        "document_chunks",
        "embeddings",
        "knowledge_bases",
        "knowledge_base_documents",
        "llm_providers",
        "model_configurations",
        "agents",
        "agent_versions",
        "agent_test_runs",
        "workflows",
        "workflow_versions",
        "workflow_nodes",
        "workflow_edges",
        "executions",
        "execution_steps",
        "execution_events",
        "execution_checkpoints",
        "mcp_servers",
        "mcp_tools",
        "tool_executions",
    }
    assert expected_tables.issubset(tables)
    sync_engine.dispose()

    command.downgrade(cfg, "base")
    sync_engine = create_engine(f"sqlite:///{db_path.as_posix()}")
    remaining = set(inspect(sync_engine).get_table_names())
    assert expected_tables.isdisjoint(remaining)
    sync_engine.dispose()
    get_settings.cache_clear()
