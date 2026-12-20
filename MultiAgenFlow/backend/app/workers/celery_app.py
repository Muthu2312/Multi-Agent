"""Celery distributed worker application configuration and task registration."""

from __future__ import annotations

import os
import ssl

from celery import Celery

from app.core.config import get_settings

settings = get_settings()
# Celery reads CELERY_BROKER_URL / CELERY_RESULT_BACKEND directly from os.environ
# with higher precedence than conf.update(), so sync normalized URLs (e.g. rediss://).
os.environ["CELERY_BROKER_URL"] = settings.celery_broker_url
os.environ["CELERY_RESULT_BACKEND"] = settings.celery_result_backend

celery_app = Celery(
    "multiagentflow",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
    include=["app.workers.tasks.ingestion", "app.workers.tasks.execution"],
)

celery_app.conf.update(
    broker_url=settings.celery_broker_url,
    result_backend=settings.celery_result_backend,
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    worker_concurrency=max(1, int(settings.worker_concurrency)),
    task_soft_time_limit=max(60, int(settings.docling_timeout)),
    task_time_limit=max(90, int(settings.docling_timeout) + 60),
    **(
        {"broker_use_ssl": {"ssl_cert_reqs": ssl.CERT_REQUIRED}}
        if settings.celery_broker_url.startswith("rediss://")
        else {}
    ),
    **(
        {"redis_backend_use_ssl": {"ssl_cert_reqs": ssl.CERT_REQUIRED}}
        if settings.celery_result_backend.startswith("rediss://")
        else {}
    ),
    task_routes={
        "app.workers.tasks.ingestion.*": {"queue": "ingestion"},
        "app.workers.tasks.parsing.*": {"queue": "parsing"},
        "app.workers.tasks.embedding.*": {"queue": "embedding"},
        "app.workers.tasks.execution.*": {"queue": "execution"},
    },
)


@celery_app.task(name="app.workers.health.ping")
def worker_ping() -> dict[str, str]:
    """Liveness check task for Celery worker pools."""
    return {"status": "pong"}
