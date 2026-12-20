"""Celery background tasks for idempotent, retry-safe Granite Docling V2 document ingestion."""

from __future__ import annotations

import asyncio

from celery.exceptions import SoftTimeLimitExceeded
from sqlalchemy import select

from app.core.config import get_settings
from app.core.database import get_session_factory
from app.core.exceptions import AppError
from app.core.redis_client import get_redis_client
from app.files.pipeline import run_processing_job
from app.models.knowledge import FileProcessingJob, FileRecord
from app.observability.logging import get_logger
from app.workers.celery_app import celery_app

logger = get_logger("ingestion_worker")


async def _acquire_file_lock(file_id: str, ttl_seconds: int) -> tuple[bool, bool]:
    """Acquire best-effort Redis lock for file_id; returns (acquired, redis_used)."""
    try:
        client = get_redis_client()
        ok = await client.set(f"maf:doc_lock:{file_id}", "locked", nx=True, ex=ttl_seconds)
        return bool(ok), True
    except Exception:
        # Proceed if Redis is unavailable (e.g., isolated unit test env)
        return True, False


async def _release_file_lock(file_id: str, redis_used: bool) -> None:
    if not redis_used:
        return
    try:
        client = get_redis_client()
        await client.delete(f"maf:doc_lock:{file_id}")
    except Exception:
        pass


async def _mark_job_failed_safely(job_id: str, reason: str) -> None:
    factory = get_session_factory()
    async with factory() as session:
        job = (
            await session.execute(select(FileProcessingJob).where(FileProcessingJob.id == job_id))
        ).scalar_one_or_none()
        if job is None:
            return
        file_rec = (
            await session.execute(select(FileRecord).where(FileRecord.id == job.file_id))
        ).scalar_one_or_none()
        job.status = "failed"
        job.error_message = reason[:500]
        if file_rec is not None:
            file_rec.processing_status = "failed"
        await session.commit()


async def _execute_job_async(job_id: str) -> dict[str, str]:
    settings = get_settings()
    factory = get_session_factory()
    async with factory() as session:
        job = (
            await session.execute(select(FileProcessingJob).where(FileProcessingJob.id == job_id))
        ).scalar_one_or_none()
        if job is None:
            return {"job_id": job_id, "status": "missing", "stage": "UNKNOWN"}

        # Idempotency guard: skip already completed jobs
        if job.status == "completed":
            return {"job_id": job.id, "status": "completed", "stage": job.current_stage}

        # Duplicate guard: check if another job for the same file is already running
        other_running = (
            await session.execute(
                select(FileProcessingJob).where(
                    FileProcessingJob.file_id == job.file_id,
                    FileProcessingJob.id != job.id,
                    FileProcessingJob.status == "running",
                )
            )
        ).scalar_one_or_none()
        if other_running is not None:
            logger.info("duplicate_ingestion_skipped", job_id=job.id, active_job_id=other_running.id)
            return {"job_id": job.id, "status": "skipped_duplicate", "stage": job.current_stage}

        file_id = job.file_id

    lock_ttl = max(120, int(settings.docling_timeout) + 60)
    acquired, redis_used = await _acquire_file_lock(file_id, lock_ttl)
    if not acquired:
        logger.info("ingestion_lock_held", job_id=job_id, file_id=file_id)
        return {"job_id": job_id, "status": "skipped_locked", "stage": "LOCKED"}

    try:
        async with factory() as session:
            job = await run_processing_job(session, job_id=job_id)
            return {"job_id": job.id, "status": job.status, "stage": job.current_stage}
    finally:
        await _release_file_lock(file_id, redis_used)


@celery_app.task(
    name="app.workers.tasks.ingestion.process_file_pipeline",
    bind=True,
    max_retries=2,
)
def process_file_pipeline(self, job_id: str) -> dict[str, str]:
    """Run the Granite Docling V2 document processing pipeline inside a Celery worker."""
    try:
        return asyncio.run(_execute_job_async(job_id))
    except SoftTimeLimitExceeded as exc:
        logger.error("ingestion_soft_timeout", job_id=job_id)
        asyncio.run(_mark_job_failed_safely(job_id, "Document processing timed out in worker."))
        return {"job_id": job_id, "status": "failed", "stage": "TIMEOUT"}
    except AppError as exc:
        # Non-retryable client/validation/unsupported format errors
        if exc.status_code < 500:
            asyncio.run(_mark_job_failed_safely(job_id, exc.message))
            return {"job_id": job_id, "status": "failed", "stage": "VALIDATION_ERROR"}
        countdown = min(60, 5 * (2 ** self.request.retries))
        raise self.retry(exc=exc, countdown=countdown)
    except Exception as exc:
        if self.request.retries >= self.max_retries:
            asyncio.run(_mark_job_failed_safely(job_id, f"Worker failed after retries: {exc}"))
            return {"job_id": job_id, "status": "failed", "stage": "FAILED"}
        countdown = min(60, 5 * (2 ** self.request.retries))
        raise self.retry(exc=exc, countdown=countdown)
