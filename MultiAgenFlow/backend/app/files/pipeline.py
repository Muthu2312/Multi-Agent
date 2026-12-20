"""Asynchronous Granite Docling V2 document ingestion, chunking, embedding, and indexing pipeline."""

from __future__ import annotations

import hashlib
import time
import uuid
from datetime import datetime, timezone

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.minio_client import get_object_bytes
from app.files.validator import validate_and_scan_bytes
from app.models.knowledge import (
    Document,
    DocumentChunk,
    EmbeddingRecord,
    FileProcessingJob,
    FileRecord,
)
from app.observability.logging import get_logger
from app.observability.metrics import (
    DOC_CHUNKS_CREATED_TOTAL,
    DOC_EMBEDDING_DURATION_SECONDS,
    DOC_EXTRACTION_DURATION_SECONDS,
    DOC_TABLES_EXTRACTED_TOTAL,
)
from app.rag.embeddings import EmbeddingService, get_embedding_provider
from app.services.document_processing import (
    ChunkingConfig,
    ExtractionService,
    StructureAwareChunker,
)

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


def _safe_public_error(exc: Exception) -> str:
    """Return an error summary safe for persistence without leaking secrets or stack paths."""
    msg = str(exc).strip() or exc.__class__.__name__
    return msg[:600]


def _resolve_chunking_config(job: FileProcessingJob) -> ChunkingConfig:
    settings = get_settings()
    base = ChunkingConfig.from_settings(settings)
    # Honor explicit caller overrides if different from legacy 800/120 form defaults
    if job.chunk_size and job.chunk_size != 800:
        base.max_tokens = max(32, int(job.chunk_size))
    if job.chunk_overlap is not None and job.chunk_overlap != 120:
        base.overlap_tokens = max(0, min(int(job.chunk_overlap), base.max_tokens // 2))
    return base


async def run_processing_job(
    session: AsyncSession,
    *,
    job_id: str,
    raw_bytes: bytes | None = None,
) -> FileProcessingJob:
    """Execute the Granite Docling V2 document pipeline for a queued FileProcessingJob."""
    pipeline_start_ns = time.perf_counter()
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
    file_rec.processing_status = "validating"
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

        # Look up or pre-allocate stable Document ID so artifact keys and chunk IDs align
        existing_doc = (
            await session.execute(
                select(Document).where(
                    Document.file_id == file_rec.id,
                    Document.tenant_id == file_rec.tenant_id,
                )
            )
        ).scalar_one_or_none()
        doc_id = existing_doc.id if existing_doc is not None else str(uuid.uuid4())

        # Collect existing chunk embeddings by hash for deduplication during reprocessing
        existing_by_hash: dict[str, list[float]] = {}
        if existing_doc is not None:
            prior_rows = (
                await session.execute(
                    select(DocumentChunk.content_hash, EmbeddingRecord.embedding)
                    .join(EmbeddingRecord, EmbeddingRecord.chunk_id == DocumentChunk.id)
                    .where(DocumentChunk.document_id == existing_doc.id)
                )
            ).all()
            for chash, vec in prior_rows:
                if chash and vec:
                    existing_by_hash[chash] = list(vec)

        file_rec.processing_status = "extracting"
        await session.commit()

        settings = get_settings()
        extraction_svc = ExtractionService(settings=settings)
        bundle = extraction_svc.extract_and_store(
            tenant_id=file_rec.tenant_id,
            project_id=file_rec.project_id,
            document_id=doc_id,
            version=file_rec.current_version,
            filename=file_rec.original_filename,
            extension=file_rec.file_extension,
            mime_type=file_rec.mime_type,
            data=content_bytes,
            storage_bucket=file_rec.storage_bucket,
            persist_artifacts=True,
        )
        normalized = bundle.normalized

        DOC_EXTRACTION_DURATION_SECONDS.labels(
            engine=normalized.extraction_engine,
            extension=file_rec.file_extension.lower(),
        ).observe(normalized.processing_duration_ms / 1000.0)
        if normalized.table_count:
            DOC_TABLES_EXTRACTED_TOTAL.inc(normalized.table_count)

        _append_stage(
            job,
            "EXTRACT_CONTENT",
            detail=f"engine={normalized.extraction_engine},pages={normalized.total_pages}",
        )
        _append_stage(
            job,
            "NORMALIZE_CONTENT",
            detail=f"elements={normalized.total_elements},tables={normalized.table_count}",
        )

        file_rec.processing_status = "chunking"
        await session.commit()

        chunk_start_ns = time.perf_counter()
        chunker = StructureAwareChunker(_resolve_chunking_config(job))
        structured_chunks = chunker.chunk_document(normalized)
        chunk_duration_ms = int((time.perf_counter() - chunk_start_ns) * 1000)
        _append_stage(job, "CHUNK_DOCUMENT", detail=f"chunks={len(structured_chunks)}")

        file_rec.processing_status = "embedding"
        await session.commit()

        provider = get_embedding_provider()
        embed_svc = EmbeddingService(provider=provider, settings=settings)
        embed_res = embed_svc.embed_texts(
            [c.content for c in structured_chunks],
            existing_by_hash=existing_by_hash,
        )
        DOC_EMBEDDING_DURATION_SECONDS.labels(provider=embed_res.provider_name).observe(
            embed_res.duration_ms / 1000.0
        )
        _append_stage(
            job,
            "GENERATE_EMBEDDINGS",
            detail=f"vectors={len(embed_res.vectors)},dedup={embed_res.deduplicated_hits}",
        )

        file_rec.processing_status = "indexing"
        db_start_ns = time.perf_counter()
        plain_text = normalized.to_plain_text()
        content_checksum = hashlib.sha256(plain_text.encode("utf-8")).hexdigest()

        if existing_doc is None:
            existing_doc = Document(
                id=doc_id,
                tenant_id=file_rec.tenant_id,
                workspace_id=file_rec.workspace_id,
                project_id=file_rec.project_id,
                file_id=file_rec.id,
                title=file_rec.filename,
                doc_type=normalized.doc_type,
                status="indexing",
            )
            session.add(existing_doc)
            await session.flush()
        else:
            old_chunk_ids = select(DocumentChunk.id).where(
                DocumentChunk.document_id == existing_doc.id
            )
            await session.execute(
                delete(EmbeddingRecord).where(EmbeddingRecord.chunk_id.in_(old_chunk_ids))
            )
            await session.execute(
                delete(DocumentChunk).where(DocumentChunk.document_id == existing_doc.id)
            )
            await session.flush()
            existing_doc.doc_type = normalized.doc_type
            existing_doc.status = "indexing"

        for idx, (sc, vec, chash) in enumerate(
            zip(structured_chunks, embed_res.vectors, embed_res.content_hashes)
        ):
            chunk_row = DocumentChunk(
                id=sc.chunk_id,
                tenant_id=file_rec.tenant_id,
                project_id=file_rec.project_id,
                document_id=existing_doc.id,
                chunk_index=idx,
                content=sc.content,
                token_estimate=sc.token_count,
                page_number=sc.page_number,
                section_title=sc.section_title,
                heading_path_json=sc.heading_path,
                element_type=sc.element_type,
                source_element_ids_json=sc.source_element_ids,
                previous_chunk_id=sc.previous_chunk_id,
                next_chunk_id=sc.next_chunk_id,
                content_hash=chash,
                metadata_json={
                    **sc.metadata,
                    "source": file_rec.filename,
                    "chunk_index": idx,
                },
            )
            session.add(chunk_row)
            await session.flush()

            session.add(
                EmbeddingRecord(
                    tenant_id=file_rec.tenant_id,
                    project_id=file_rec.project_id,
                    chunk_id=chunk_row.id,
                    provider_name=embed_res.provider_name,
                    model_name=embed_res.model_name,
                    embedding=vec,
                )
            )
            DOC_CHUNKS_CREATED_TOTAL.labels(element_type=sc.element_type).inc()

        db_insert_duration_ms = int((time.perf_counter() - db_start_ns) * 1000)
        _append_stage(job, "STORE_VECTORS", detail="persisted")
        _append_stage(job, "INDEX_DOCUMENT", detail=f"document_id={existing_doc.id}")

        total_duration_ms = int((time.perf_counter() - pipeline_start_ns) * 1000)
        existing_doc.word_count = len(plain_text.split())
        existing_doc.chunk_count = len(structured_chunks)
        existing_doc.extraction_engine = normalized.extraction_engine
        existing_doc.model_version = normalized.model_version
        existing_doc.total_pages = normalized.total_pages
        existing_doc.total_elements = normalized.total_elements
        existing_doc.table_count = normalized.table_count
        existing_doc.processing_duration_ms = normalized.processing_duration_ms
        existing_doc.artifact_bucket = bundle.artifact_bucket
        existing_doc.artifact_key = bundle.artifact_key
        existing_doc.doclang_artifact_key = bundle.doclang_artifact_key
        existing_doc.markdown_artifact_key = bundle.markdown_artifact_key
        existing_doc.content_checksum = content_checksum
        existing_doc.extracted_metadata_json = normalized.metadata
        existing_doc.status = "ready"

        file_rec.processing_status = "ready"
        file_rec.metadata_json = {
            **file_rec.metadata_json,
            **normalized.metadata,
            "artifact_key": bundle.artifact_key,
            "doclang_artifact_key": bundle.doclang_artifact_key,
        }

        job.metrics_json = {
            "extract_duration_ms": normalized.processing_duration_ms,
            "chunk_duration_ms": chunk_duration_ms,
            "embed_duration_ms": embed_res.duration_ms,
            "db_insert_duration_ms": db_insert_duration_ms,
            "total_duration_ms": total_duration_ms,
            "pages": normalized.total_pages,
            "elements": normalized.total_elements,
            "tables": normalized.table_count,
            "chunks": len(structured_chunks),
            "unique_embedded": embed_res.unique_computed,
            "deduplicated_hits": embed_res.deduplicated_hits,
            "extraction_engine": normalized.extraction_engine,
            "model_version": normalized.model_version,
        }

        _append_stage(job, "MARK_AS_READY")
        job.status = "completed"
        job.completed_at = datetime.now(timezone.utc)
        await session.commit()
        await session.refresh(job)
        logger.info(
            "file_pipeline_completed",
            file_id=file_rec.id,
            engine=normalized.extraction_engine,
            pages=normalized.total_pages,
            tables=normalized.table_count,
            chunks=len(structured_chunks),
            duration_ms=total_duration_ms,
        )
        return job

    except Exception as exc:
        logger.error("file_pipeline_failed", file_id=file_rec.id, error=str(exc))
        await session.rollback()
        # Re-load after rollback to safely persist failed status
        job = (
            await session.execute(select(FileProcessingJob).where(FileProcessingJob.id == job_id))
        ).scalar_one()
        file_rec = (
            await session.execute(select(FileRecord).where(FileRecord.id == job.file_id))
        ).scalar_one()
        job.status = "failed"
        job.error_message = _safe_public_error(exc)
        job.completed_at = datetime.now(timezone.utc)
        file_rec.processing_status = "failed"
        await session.commit()
        await session.refresh(job)
        return job
