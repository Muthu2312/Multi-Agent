"""HTTP middlewares for correlation IDs, structured request logging, metrics, and rate limiting."""

from __future__ import annotations

import time
import uuid

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint

from app.core.config import get_settings
from app.core.redis_client import check_rate_limit
from app.observability.logging import get_logger, set_log_context
from app.observability.metrics import HTTP_REQUEST_DURATION_SECONDS, HTTP_REQUESTS_TOTAL

logger = get_logger("http")


class CorrelationAndObservabilityMiddleware(BaseHTTPMiddleware):
    """Attach correlation IDs, record Prometheus metrics, and emit structured access logs."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        correlation_id = request.headers.get("X-Correlation-ID") or f"req_{uuid.uuid4().hex[:16]}"
        set_log_context(correlation_id=correlation_id, tenant_id="", user_id="")

        start = time.perf_counter()
        response: Response | None = None
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
        finally:
            duration = time.perf_counter() - start
            path = request.url.path
            HTTP_REQUESTS_TOTAL.labels(
                method=request.method,
                path=path,
                status_code=str(status_code),
            ).inc()
            HTTP_REQUEST_DURATION_SECONDS.labels(method=request.method, path=path).observe(duration)
            logger.info(
                "http_request",
                method=request.method,
                path=path,
                status_code=status_code,
                duration_ms=round(duration * 1000, 2),
                client_ip=request.client.host if request.client else None,
            )

        response.headers["X-Correlation-ID"] = correlation_id
        response.headers["X-Request-ID"] = correlation_id
        return response


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Enforce sliding-window API rate limits per client IP."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        if (
            request.method == "OPTIONS"
            or request.url.path.startswith("/api/v1/health")
            or request.url.path == "/metrics"
        ):
            return await call_next(request)

        settings = get_settings()
        client_ip = request.client.host if request.client else "unknown"
        allowed, remaining = await check_rate_limit(
            key=f"ip:{client_ip}",
            limit=settings.rate_limit_per_minute,
            window_seconds=60,
        )
        if not allowed:
            return Response(
                content='{"error":{"code":"RATE_LIMIT_EXCEEDED","message":"Too many requests."}}',
                status_code=429,
                media_type="application/json",
                headers={
                    "X-RateLimit-Limit": str(settings.rate_limit_per_minute),
                    "X-RateLimit-Remaining": "0",
                },
            )

        response = await call_next(request)
        response.headers["X-RateLimit-Limit"] = str(settings.rate_limit_per_minute)
        response.headers["X-RateLimit-Remaining"] = str(remaining)
        return response
