"""Tenant- and project-scoped MCP Document Intelligence tool handlers."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError, NotFoundError
from app.core.minio_client import get_object_bytes
from app.files.pipeline import run_processing_job
from app.models.knowledge import Document, DocumentChunk, FileProcessingJob, FileRecord
from app.rag.rag_service import answer_rag_query
from app.rag.retriever import hybrid_retrieve
from app.schemas.core_platform import RAGQueryRequest
from app.workers.tasks.ingestion import process_file_pipeline

DOC_INTELLIGENCE_TOOL_NAMES = {
    "get_document_status",
    "get_extracted_content",
    "get_document_chunks",
    "search_documents",
    "query_documents",
    "reprocess_document",
}


async def _get_scoped_doc(
    session: AsyncSession, *, tenant_id: str, project_id: str, document_id: str
) -> Document:
    doc = (
        await session.execute(
            select(Document).where(
                Document.id == document_id,
                Document.tenant_id == tenant_id,
                Document.project_id == project_id,
            )
        )
    ).scalar_one_or_none()
    if doc is None:
        raise NotFoundError("Document", document_id)
    return doc


async def execute_doc_intelligence_mcp_tool(
    session: AsyncSession,
    *,
    tool_name: str,
    arguments: dict[str, Any],
    tenant_id: str,
    project_id: str,
) -> dict[str, Any]:
    """Execute a document intelligence MCP tool enforcing project isolation and safe output."""
    if tool_name == "get_document_status":
        doc_id = str(arguments.get("document_id") or "").strip()
        if not doc_id:
            raise AppError("MISSING_ARGUMENT", "document_id is required.", 400)
        doc = await _get_scoped_doc(
            session, tenant_id=tenant_id, project_id=project_id, document_id=doc_id
        )
        file_rec = None
        latest_job = None
        if doc.file_id:
            file_rec = (
                await session.execute(select(FileRecord).where(FileRecord.id == doc.file_id))
            ).scalar_one_or_none()
            latest_job = (
                await session.execute(
                    select(FileProcessingJob)
                    .where(FileProcessingJob.file_id == doc.file_id)
                    .order_by(FileProcessingJob.created_at.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()

        return {
            "document_id": doc.id,
            "title": doc.title,
            "status": doc.status,
            "processing_status": file_rec.processing_status if file_rec else doc.status,
            "current_stage": latest_job.current_stage if latest_job else "MARK_AS_READY",
            "extraction_engine": doc.extraction_engine,
            "model_version": doc.model_version,
            "total_pages": doc.total_pages,
            "total_elements": doc.total_elements,
            "table_count": doc.table_count,
            "chunk_count": doc.chunk_count,
            "error_message": latest_job.error_message if latest_job else None,
        }

    if tool_name == "get_extracted_content":
        doc_id = str(arguments.get("document_id") or "").strip()
        if not doc_id:
            raise AppError("MISSING_ARGUMENT", "document_id is required.", 400)
        include_doclang = bool(arguments.get("include_doclang", False))
        doc = await _get_scoped_doc(
            session, tenant_id=tenant_id, project_id=project_id, document_id=doc_id
        )
        artifact_data: dict[str, Any] = {}
        if doc.artifact_bucket and doc.artifact_key:
            try:
                raw = get_object_bytes(bucket=doc.artifact_bucket, object_key=doc.artifact_key)
                artifact_data = json.loads(raw.decode("utf-8"))
            except Exception:
                artifact_data = {}

        elements = list(artifact_data.get("elements") or [])
        tables = [el for el in elements if el.get("element_type") == "table" and el.get("table")]
        markdown = str(artifact_data.get("markdown") or "")
        if not markdown:
            chunk_rows = (
                await session.execute(
                    select(DocumentChunk)
                    .where(DocumentChunk.document_id == doc.id)
                    .order_by(DocumentChunk.chunk_index.asc())
                )
            ).scalars().all()
            markdown = "\n\n".join(c.content for c in chunk_rows)

        return {
            "document_id": doc.id,
            "title": doc.title,
            "extraction_engine": doc.extraction_engine,
            "total_pages": doc.total_pages,
            "table_count": doc.table_count,
            "markdown": markdown,
            "doclang_xml": artifact_data.get("doclang_xml") if include_doclang else None,
            "tables": tables,
        }

    if tool_name == "get_document_chunks":
        doc_id = str(arguments.get("document_id") or "").strip()
        if not doc_id:
            raise AppError("MISSING_ARGUMENT", "document_id is required.", 400)
        doc = await _get_scoped_doc(
            session, tenant_id=tenant_id, project_id=project_id, document_id=doc_id
        )
        limit = max(1, min(100, int(arguments.get("limit", 20))))
        offset = max(0, int(arguments.get("offset", 0)))
        stmt = select(DocumentChunk).where(
            DocumentChunk.document_id == doc.id,
            DocumentChunk.tenant_id == tenant_id,
        )
        if arguments.get("element_type"):
            stmt = stmt.where(DocumentChunk.element_type == str(arguments["element_type"]))
        if arguments.get("page_number") is not None:
            stmt = stmt.where(DocumentChunk.page_number == int(arguments["page_number"]))
        rows = (
            await session.execute(
                stmt.order_by(DocumentChunk.chunk_index.asc()).offset(offset).limit(limit)
            )
        ).scalars().all()
        return {
            "document_id": doc.id,
            "title": doc.title,
            "chunks": [
                {
                    "chunk_id": c.id,
                    "chunk_index": c.chunk_index,
                    "page_number": c.page_number,
                    "section_title": c.section_title,
                    "heading_path": list(c.heading_path_json or []),
                    "element_type": c.element_type,
                    "content": c.content,
                }
                for c in rows
            ],
        }

    if tool_name == "search_documents":
        query = str(arguments.get("query") or "").strip()
        if not query:
            raise AppError("MISSING_ARGUMENT", "query is required.", 400)
        bundle = await hybrid_retrieve(
            session,
            tenant_id=tenant_id,
            project_id=project_id,
            query=query,
            top_k=max(1, min(20, int(arguments.get("top_k", 5)))),
            document_ids=arguments.get("document_ids"),
            element_types=arguments.get("element_types"),
            page_numbers=arguments.get("page_numbers"),
            use_hybrid_rrf=True,
        )
        return {
            "query": query,
            "retrieval_latency_ms": bundle.retrieval_latency_ms,
            "rerank_latency_ms": bundle.rerank_latency_ms,
            "results": [
                {
                    "chunk_id": c.chunk_id,
                    "document_id": c.document_id,
                    "document_title": c.document_title,
                    "page_number": c.page_number,
                    "section_title": c.section_title,
                    "element_type": c.element_type,
                    "score": c.combined_score,
                    "content": c.content,
                }
                for c in bundle.citations
            ],
        }

    if tool_name == "query_documents":
        query = str(arguments.get("query") or "").strip()
        if not query:
            raise AppError("MISSING_ARGUMENT", "query is required.", 400)
        rag_res = await answer_rag_query(
            session,
            tenant_id=tenant_id,
            payload=RAGQueryRequest(
                query=query,
                project_id=project_id,
                knowledge_base_id=arguments.get("knowledge_base_id"),
                top_k=max(1, min(20, int(arguments.get("top_k", 5)))),
                document_ids=arguments.get("document_ids"),
                element_types=arguments.get("element_types"),
                page_numbers=arguments.get("page_numbers"),
                model_id=arguments.get("model_id"),
            ),
        )
        return rag_res.model_dump()

    if tool_name == "reprocess_document":
        doc_id = str(arguments.get("document_id") or "").strip()
        if not doc_id:
            raise AppError("MISSING_ARGUMENT", "document_id is required.", 400)
        doc = await _get_scoped_doc(
            session, tenant_id=tenant_id, project_id=project_id, document_id=doc_id
        )
        if not doc.file_id:
            raise NotFoundError("File", doc_id)
        job = FileProcessingJob(
            tenant_id=tenant_id,
            file_id=doc.file_id,
            status="queued",
            current_stage="UPLOAD",
            stage_history_json=[
                {
                    "stage": "UPLOAD",
                    "status": "mcp_reprocess_queued",
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                }
            ],
        )
        session.add(job)
        await session.commit()
        await session.refresh(job)

        if bool(arguments.get("process_async", True)):
            try:
                task = process_file_pipeline.apply_async(args=[job.id], queue="ingestion")
                job.celery_task_id = str(task.id)
                await session.commit()
            except Exception:
                job = await run_processing_job(session, job_id=job.id)
        else:
            job = await run_processing_job(session, job_id=job.id)

        return {
            "document_id": doc.id,
            "job_id": job.id,
            "status": job.status,
            "current_stage": job.current_stage,
        }

    raise NotFoundError("Tool", tool_name)
