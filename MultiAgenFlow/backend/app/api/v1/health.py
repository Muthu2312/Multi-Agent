"""Health, readiness, and liveness endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Response, status

from app.core.config import get_settings
from app.core.database import check_database_health
from app.core.minio_client import check_minio_health
from app.core.redis_client import check_redis_health
from app.schemas.auth import HealthResponse, ServiceProbeStatus

router = APIRouter(prefix="/health", tags=["Health"])


@router.get("/live", response_model=HealthResponse)
async def liveness() -> HealthResponse:
    settings = get_settings()
    return HealthResponse(
        status="alive",
        app_name=settings.app_name,
        environment=settings.app_env,
        version="2.0.0-phase1",
        services=[ServiceProbeStatus(name="api", healthy=True, detail="listening")],
    )


@router.get("/ready", response_model=HealthResponse)
async def readiness(response: Response) -> HealthResponse:
    settings = get_settings()
    db_ok, db_detail = await check_database_health()
    redis_ok, redis_detail = await check_redis_health()
    minio_ok, minio_detail = check_minio_health()

    storage_name = "upstash_blob" if settings.upstash_blob_token.strip() else "minio"
    services = [
        ServiceProbeStatus(name="api", healthy=True, detail="listening"),
        ServiceProbeStatus(name="database", healthy=db_ok, detail=db_detail),
        ServiceProbeStatus(name="redis", healthy=redis_ok, detail=redis_detail),
        ServiceProbeStatus(name=storage_name, healthy=minio_ok, detail=minio_detail),
    ]

    # Database is mandatory for readiness; Redis/MinIO report degraded in isolated local dev
    is_ready = db_ok
    if not is_ready:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    overall = "healthy" if all(s.healthy for s in services) else ("degraded" if is_ready else "unhealthy")
    return HealthResponse(
        status=overall,
        app_name=settings.app_name,
        environment=settings.app_env,
        version="2.0.0-phase1",
        services=services,
    )


@router.get("", response_model=HealthResponse)
async def health_summary(response: Response) -> HealthResponse:
    return await readiness(response)
