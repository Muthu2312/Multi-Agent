"""Celery background tasks for document ingestion and processing."""

from __future__ import annotations

import asyncio

from app.core.database import get_session_factory
from app.files.pipeline import run_processing_job
from app.workers.celery_app import celery_app


async def _execute_job_async(job_id: str) -> dict[str, str]:
    factory = get_session_factory()
    async with factory() as session:
        job = await run_processing_job(session, job_id=job_id)
        return {"job_id": job.id, "status": job.status, "stage": job.current_stage}


@celery_app.task(
    name="app.workers.tasks.ingestion.process_file_pipeline",
    bind=True,
    max_retries=2,
)
def process_file_pipeline(self, job_id: str) -> dict[str, str]:
    """Run the 11-stage document processing pipeline inside a Celery worker."""
    try:
        return asyncio.run(_execute_job_async(job_id))
    except Exception as exc:
        raise self.retry(exc=exc, countdown=5)
