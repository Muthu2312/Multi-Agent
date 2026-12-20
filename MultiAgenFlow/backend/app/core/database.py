"""Async SQLAlchemy engine, base declarative models, and tenant-scoped DB sessions."""

from __future__ import annotations

import uuid
from collections.abc import AsyncGenerator
from datetime import datetime, timezone
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy import DateTime, MetaData, String, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.core.config import get_settings

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class UUIDPrimaryKeyMixin:
    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        onupdate=utc_now,
        nullable=False,
    )


_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


def prepare_async_engine_config(database_url: str) -> tuple[str, dict[str, Any]]:
    """Strip asyncpg-unsupported libpq query params (e.g., Neon sslmode/channel_binding) into connect_args."""
    if database_url.startswith("sqlite"):
        return database_url, {"check_same_thread": False}
    if not database_url.startswith("postgresql+asyncpg://"):
        return database_url, {}

    parsed = urlsplit(database_url)
    query_pairs = parse_qsl(parsed.query, keep_blank_values=True)
    kept_pairs: list[tuple[str, str]] = []
    connect_args: dict[str, Any] = {}
    for key, val in query_pairs:
        lower = key.lower()
        if lower == "sslmode":
            if val and val.lower() != "disable":
                connect_args["ssl"] = val
        elif lower == "channel_binding":
            # asyncpg uses SASL/TLS automatically and rejects libpq's channel_binding kwarg
            continue
        else:
            kept_pairs.append((key, val))

    clean_url = urlunsplit(
        (parsed.scheme, parsed.netloc, parsed.path, urlencode(kept_pairs), parsed.fragment)
    )
    return clean_url, connect_args


def get_engine() -> AsyncEngine:
    global _engine
    if _engine is None:
        settings = get_settings()
        clean_url, connect_args = prepare_async_engine_config(settings.database_url)
        engine_kwargs: dict[str, Any] = {
            "echo": False,
            "connect_args": connect_args,
        }
        if not clean_url.startswith("sqlite"):
            # Skip per-checkout SELECT 1 pre-ping over WAN; recycle pooled connections cleanly instead.
            engine_kwargs.update(
                pool_pre_ping=False,
                pool_size=10,
                max_overflow=10,
                pool_recycle=180,
                pool_timeout=30,
            )
        _engine = create_async_engine(clean_url, **engine_kwargs)
    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    global _session_factory
    if _session_factory is None:
        _session_factory = async_sessionmaker(
            bind=get_engine(),
            class_=AsyncSession,
            expire_on_commit=False,
            autoflush=False,
        )
    return _session_factory


def reset_db_engine() -> None:
    """Reset cached engine/factory (used in tests when overriding database_url)."""
    global _engine, _session_factory
    _engine = None
    _session_factory = None
    try:
        from app.security.dependencies import clear_auth_cache

        clear_auth_cache()
    except Exception:
        pass


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    factory = get_session_factory()
    async with factory() as session:
        yield session


async def set_tenant_rls_context(session: AsyncSession, tenant_id: str) -> None:
    """Bind current tenant ID to PostgreSQL session GUC for Row-Level Security."""
    settings = get_settings()
    if settings.database_url.startswith("postgresql"):
        await session.execute(
            text("SELECT set_config('app.current_tenant_id', :tid, true)"),
            {"tid": tenant_id},
        )


async def check_database_health() -> tuple[bool, str]:
    try:
        async with get_session_factory()() as session:
            await session.execute(text("SELECT 1"))
        return True, "connected"
    except Exception as exc:
        return False, str(exc)
