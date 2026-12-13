"""FastAPI application factory, lifecycle management, and observability wiring."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Response
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import api_v1_router
from app.core.config import get_settings
from app.core.database import Base, get_engine, get_session_factory
from app.core.exceptions import register_exception_handlers
from app.core.middleware import CorrelationAndObservabilityMiddleware, RateLimitMiddleware
from app.observability.logging import configure_logging, get_logger
from app.observability.metrics import render_prometheus_metrics
from app.security.rbac import seed_bootstrap_data

logger = get_logger("startup")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    configure_logging(log_level=settings.log_level, log_format=settings.log_format)
    logger.info("application_starting", env=settings.app_env)

    # Ensure tables exist in local SQLite dev mode; in PostgreSQL prod/staging Alembic runs migrations
    if settings.database_url.startswith("sqlite"):
        async with get_engine().begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    async with get_session_factory()() as session:
        await seed_bootstrap_data(session)

    logger.info("application_ready")
    yield
    logger.info("application_shutting_down")


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="MultiAgentFlow Enterprise AI Orchestration Platform",
        description="Production-grade multi-agent orchestration, visual workflows, RAG, and MCP gateway API.",
        version="2.0.0-phase1",
        openapi_url="/api/v1/openapi.json",
        docs_url="/docs",
        redoc_url="/redoc",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_origin_regex=settings.cors_origin_regex or None,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_middleware(RateLimitMiddleware)
    app.add_middleware(CorrelationAndObservabilityMiddleware)

    register_exception_handlers(app)
    app.include_router(api_v1_router)

    @app.get("/metrics", include_in_schema=False)
    async def metrics() -> Response:
        payload, content_type = render_prometheus_metrics()
        return Response(content=payload, media_type=content_type)

    return app


app = create_app()
