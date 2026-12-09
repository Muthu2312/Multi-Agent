"""Asynchronous 11-stage document processing pipeline."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.minio_client import get_object_bytes
from app.files.extractor import chunk_text, extract_content
from app.files.validator import validate_and_scan_bytes
from app.models.knowledge import (
    Document,
    DocumentChunk,
    EmbeddingRecord,
    FileProcessingJob,
    FileRecord,
)
from app.observability.logging import get_logger
from app.rag.embeddings import get_embedding_provider

logger = get_logger("doc_pipeline")

PIPELINE_STAGES = [
    "UPLOAD",
    "VALIDATE",
    "SECURITY_SCAN",
    "STORE_IN_MINIO",
    "EXTRACT_CONTENT",
    "NORMALIZE_CONTENT",
    "CHUNK_DOCUMENT",
    "GENERATE_EMBEDDINGS",
    "STORE_VECTORS",
    "INDEX_DOCUMENT",
    "MARK_AS_READY",
]


def _append_stage(job: FileProcessingJob, stage: str, detail: str = "completed") -> None:
    history = list(job.stage_history_json or [])
    history.append(
        {
            "stage": stage,
            "status": detail,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
    )
    job.current_stage = stage
    job.stage_history_json = history


async def run_processing_job(
    session: AsyncSession,
    *,
    job_id: str,
    raw_bytes: bytes | None = None,
) -> FileProcessingJob:
    """Execute the full document processing pipeline for a queued FileProcessingJob."""
    job = (
        await session.execute(select(FileProcessingJob).where(FileProcessingJob.id == job_id))
    ).scalar_one()
    file_rec = (
        await session.execute(select(FileRecord).where(FileRecord.id == job.file_id))
    ).scalar_one()

    job.status = "running"
    job.attempt_count += 1
    job.started_at = datetime.now(timezone.utc)
    job.error_message = None
    file_rec.processing_status = "processing"
    await session.commit()

    try:
        content_bytes = raw_bytes
        if content_bytes is None:
            content_bytes = get_object_bytes(
                bucket=file_rec.storage_bucket, object_key=file_rec.storage_key
            )

        _append_stage(job, "VALIDATE")
        validation = validate_and_scan_bytes(
            filename=file_rec.original_filename,
            mime_type=file_rec.mime_type,
            data=content_bytes,
        )
        _append_stage(
            job,
            "SECURITY_SCAN",
            detail="clean" if not validation.scan_findings else ",".join(validation.scan_findings),
        )
        _append_stage(job, "STORE_IN_MINIO", detail=file_rec.storage_key)

        extracted = extract_content(
            file_rec.file_extension, content_bytes, file_rec.original_filename
        )
        _append_stage(job, "EXTRACT_CONTENT", detail=f"doc_type={extracted.doc_type}")
        _append_stage(job, "NORMALIZE_CONTENT", detail=f"chars={len(extracted.text)}")

        chunks = chunk_text(
            extracted.text,
            chunk_size=job.chunk_size,
            chunk_overlap=job.chunk_overlap,
        )
        _append_stage(job, "CHUNK_DOCUMENT", detail=f"chunks={len(chunks)}")

        provider = get_embedding_provider()
        vectors = [provider.embed_text(c) for c in chunks]
        _append_stage(job, "GENERATE_EMBEDDINGS", detail=f"vectors={len(vectors)}")

        # Replace any prior document/chunks for this file on reprocess
        existing_doc = (
            await session.execute(
                select(Document).where(
                    Document.file_id == file_rec.id,
                    Document.tenant_id == file_rec.tenant_id,
                )
            )
        ).scalar_one_or_none()
        if existing_doc is None:
            existing_doc = Document(
                tenant_id=file_rec.tenant_id,
                workspace_id=file_rec.workspace_id,
                project_id=file_rec.project_id,
                file_id=file_rec.id,
                title=file_rec.filename,
                doc_type=extracted.doc_type,
                status="indexing",
            )
            session.add(existing_doc)
            await session.flush()
        else:
            await session.execute(
                delete(DocumentChunk).where(DocumentChunk.document_id == existing_doc.id)
            )
            existing_doc.doc_type = extracted.doc_type
            existing_doc.status = "indexing"

        for idx, (chunk_str, vec) in enumerate(zip(chunks, vectors)):
            chunk_row = DocumentChunk(
                tenant_id=file_rec.tenant_id,
                project_id=file_rec.project_id,
                document_id=existing_doc.id,
                chunk_index=idx,
                content=chunk_str,
                token_estimate=max(1, len(chunk_str.split())),
                metadata_json={"source": file_rec.filename, "chunk_index": idx},
            )
            session.add(chunk_row)
            await session.flush()

            session.add(
                EmbeddingRecord(
                    tenant_id=file_rec.tenant_id,
                    project_id=file_rec.project_id,
                    chunk_id=chunk_row.id,
                    provider_name=provider.provider_name,
                    model_name=provider.model_name,
                    embedding=vec,
                )
            )

        _append_stage(job, "STORE_VECTORS", detail="persisted")
        _append_stage(job, "INDEX_DOCUMENT", detail=f"document_id={existing_doc.id}")

        existing_doc.word_count = len(extracted.text.split())
        existing_doc.chunk_count = len(chunks)
        existing_doc.extracted_metadata_json = extracted.metadata
        existing_doc.status = "ready"

        file_rec.processing_status = "ready"
        file_rec.metadata_json = {**file_rec.metadata_json, **extracted.metadata}

        _append_stage(job, "MARK_AS_READY")
        job.status = "completed"
        job.completed_at = datetime.now(timezone.utc)
        await session.commit()
        await session.refresh(job)
        logger.info("file_pipeline_completed", file_id=file_rec.id, chunks=len(chunks))
        return job

    except Exception as exc:
        logger.error("file_pipeline_failed", file_id=file_rec.id, error=str(exc))
        job.status = "failed"
        job.error_message = str(exc)
        job.completed_at = datetime.now(timezone.utc)
        file_rec.processing_status = "failed"
        await session.commit()
        await session.refresh(job)
        return job
