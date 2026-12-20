"""File management, MinIO object storage, processing jobs, and document endpoints."""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile, status
from fastapi.responses import Response as FastAPIResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db_session
from app.core.exceptions import AppError, NotFoundError
from app.core.minio_client import (
    build_object_key,
    delete_object,
    get_object_bytes,
    presign_get_url,
    presign_put_url,
    put_object_bytes,
)
from app.files.pipeline import run_processing_job
from app.files.validator import validate_and_scan_bytes, validate_extension_and_mime
from app.models.identity import AuditLog, Project, Workspace
from app.models.knowledge import (
    Document,
    DocumentChunk,
    FileProcessingJob,
    FileRecord,
    FileVersion,
)
from app.schemas.core_platform import (
    CompleteUploadRequest,
    DocumentChunkResponse,
    DocumentExtractionResponse,
    DocumentResponse,
    DocumentStatusResponse,
    FileProcessingJobResponse,
    FileResponse,
    FileVersionResponse,
    PresignUploadRequest,
    PresignUploadResponse,
)
from app.security.dependencies import CurrentUser, require_permissions
from app.workers.tasks.ingestion import _execute_job_async, process_file_pipeline

router = APIRouter(tags=["Files & Documents"])
_BACKGROUND_INGESTION_TASKS: set[asyncio.Task[dict[str, str]]] = set()


def _to_file_response(rec: FileRecord) -> FileResponse:
    return FileResponse(
        id=rec.id,
        tenant_id=rec.tenant_id,
        workspace_id=rec.workspace_id,
        project_id=rec.project_id,
        folder_path=rec.folder_path,
        filename=rec.filename,
        original_filename=rec.original_filename,
        mime_type=rec.mime_type,
        file_extension=rec.file_extension,
        size_bytes=rec.size_bytes,
        checksum_sha256=rec.checksum_sha256,
        storage_bucket=rec.storage_bucket,
        storage_key=rec.storage_key,
        current_version=rec.current_version,
        processing_status=rec.processing_status,
        tags_json=list(rec.tags_json or []),
        metadata_json=dict(rec.metadata_json or {}),
        created_at=rec.created_at,
        updated_at=rec.updated_at,
    )


def _enqueue_or_dispatch_job(job_id: str) -> str | None:
    try:
        task = process_file_pipeline.apply_async(args=[job_id], queue="ingestion")
        return str(task.id)
    except Exception:
        return None


def _dispatch_in_process_background(job_id: str) -> None:
    """Fallback async background execution so upload/reprocess APIs never block."""
    task = asyncio.create_task(_execute_job_async(job_id))
    _BACKGROUND_INGESTION_TASKS.add(task)
    task.add_done_callback(_BACKGROUND_INGESTION_TASKS.discard)


async def _verify_project_access(
    session: AsyncSession, tenant_id: str, workspace_id: str, project_id: str
) -> Project:
    proj = (
        await session.execute(
            select(Project).where(
                Project.id == project_id,
                Project.workspace_id == workspace_id,
                Project.tenant_id == tenant_id,
            )
        )
    ).scalar_one_or_none()
    if proj is None:
        raise NotFoundError("Project", project_id)
    return proj


@router.post("/files/presign-upload", response_model=PresignUploadResponse)
async def presign_upload(
    payload: PresignUploadRequest,
    current_user: CurrentUser = Depends(require_permissions("file:write")),
    session: AsyncSession = Depends(get_db_session),
) -> PresignUploadResponse:
    await _verify_project_access(
        session, current_user.tenant_id, payload.workspace_id, payload.project_id
    )
    safe_name, ext = validate_extension_and_mime(
        payload.filename, payload.mime_type, payload.size_bytes
    )

    settings = get_settings()
    file_id = str(uuid.uuid4())
    storage_key = build_object_key(
        tenant_id=current_user.tenant_id,
        project_id=payload.project_id,
        file_id=file_id,
        version=1,
        filename=safe_name,
    )
    upload_url = presign_put_url(
        bucket=settings.minio_default_bucket,
        object_key=storage_key,
        expires_seconds=900,
    )

    rec = FileRecord(
        id=file_id,
        tenant_id=current_user.tenant_id,
        workspace_id=payload.workspace_id,
        project_id=payload.project_id,
        uploaded_by_user_id=current_user.user_id,
        folder_path=payload.folder_path or "/",
        filename=safe_name,
        original_filename=payload.filename,
        mime_type=payload.mime_type,
        file_extension=ext,
        size_bytes=payload.size_bytes,
        checksum_sha256="pending",
        storage_bucket=settings.minio_default_bucket,
        storage_key=storage_key,
        current_version=1,
        processing_status="pending_upload",
        tags_json=payload.tags,
        metadata_json={},
    )
    session.add(rec)
    await session.commit()

    return PresignUploadResponse(
        file_id=file_id,
        upload_url=upload_url,
        storage_bucket=settings.minio_default_bucket,
        storage_key=storage_key,
        expires_in_seconds=900,
    )


@router.post("/files/{file_id}/complete-upload", response_model=FileProcessingJobResponse)
async def complete_presigned_upload(
    file_id: str,
    payload: CompleteUploadRequest,
    current_user: CurrentUser = Depends(require_permissions("file:write")),
    session: AsyncSession = Depends(get_db_session),
) -> FileProcessingJobResponse:
    rec = (
        await session.execute(
            select(FileRecord).where(
                FileRecord.id == file_id, FileRecord.tenant_id == current_user.tenant_id
            )
        )
    ).scalar_one_or_none()
    if rec is None:
        raise NotFoundError("File", file_id)

    rec.checksum_sha256 = payload.checksum_sha256
    rec.processing_status = "queued"
    session.add(
        FileVersion(
            file_id=rec.id,
            tenant_id=rec.tenant_id,
            version_number=rec.current_version,
            size_bytes=rec.size_bytes,
            checksum_sha256=rec.checksum_sha256,
            storage_bucket=rec.storage_bucket,
            storage_key=rec.storage_key,
            uploaded_by_user_id=current_user.user_id,
        )
    )

    job = FileProcessingJob(
        tenant_id=rec.tenant_id,
        file_id=rec.id,
        status="queued",
        current_stage="UPLOAD",
        chunk_size=payload.chunk_size,
        chunk_overlap=payload.chunk_overlap,
        stage_history_json=[
            {"stage": "UPLOAD", "status": "completed", "timestamp": datetime.now(timezone.utc).isoformat()}
        ],
    )
    session.add(job)
    await session.commit()
    await session.refresh(job)

    if payload.process_async:
        task_id = _enqueue_or_dispatch_job(job.id)
        if task_id:
            job.celery_task_id = task_id
            await session.commit()
            await session.refresh(job)
        else:
            _dispatch_in_process_background(job.id)
    else:
        job = await run_processing_job(session, job_id=job.id)

    return FileProcessingJobResponse(
        id=job.id,
        file_id=job.file_id,
        status=job.status,
        current_stage=job.current_stage,
        attempt_count=job.attempt_count,
        chunk_size=job.chunk_size,
        chunk_overlap=job.chunk_overlap,
        error_message=job.error_message,
        stage_history_json=list(job.stage_history_json or []),
        metrics_json=dict(job.metrics_json or {}),
        started_at=job.started_at,
        completed_at=job.completed_at,
        created_at=job.created_at,
    )


@router.post("/files/upload", response_model=FileResponse, status_code=status.HTTP_201_CREATED)
async def upload_file_direct(
    workspace_id: str = Form(...),
    project_id: str = Form(...),
    folder_path: str = Form("/"),
    tags_json: str = Form("[]"),
    chunk_size: int = Form(800),
    chunk_overlap: int = Form(120),
    process_async: bool = Form(True),
    file: UploadFile = File(...),
    current_user: CurrentUser = Depends(require_permissions("file:write")),
    session: AsyncSession = Depends(get_db_session),
) -> FileResponse:
    await _verify_project_access(session, current_user.tenant_id, workspace_id, project_id)
    raw_bytes = await file.read()
    mime_type = file.content_type or "application/octet-stream"
    validation = validate_and_scan_bytes(
        filename=file.filename or "upload.txt",
        mime_type=mime_type,
        data=raw_bytes,
    )

    try:
        tags = json.loads(tags_json) if tags_json else []
        if not isinstance(tags, list):
            tags = []
    except Exception:
        tags = []

    # Check duplicate checksum in same project -> create new version on existing file or store cleanly
    dup = (
        await session.execute(
            select(FileRecord).where(
                FileRecord.tenant_id == current_user.tenant_id,
                FileRecord.project_id == project_id,
                FileRecord.filename == validation.safe_filename,
            )
        )
    ).scalar_one_or_none()

    settings = get_settings()
    if dup is not None:
        next_ver = dup.current_version + 1
        storage_key = build_object_key(
            tenant_id=current_user.tenant_id,
            project_id=project_id,
            file_id=dup.id,
            version=next_ver,
            filename=validation.safe_filename,
        )
        put_object_bytes(
            bucket=settings.minio_default_bucket,
            object_key=storage_key,
            data=raw_bytes,
            content_type=validation.mime_type,
        )
        dup.current_version = next_ver
        dup.size_bytes = validation.size_bytes
        dup.checksum_sha256 = validation.checksum_sha256
        dup.storage_key = storage_key
        dup.processing_status = "queued"
        dup.tags_json = [str(t) for t in tags]
        rec = dup
    else:
        file_id = str(uuid.uuid4())
        storage_key = build_object_key(
            tenant_id=current_user.tenant_id,
            project_id=project_id,
            file_id=file_id,
            version=1,
            filename=validation.safe_filename,
        )
        put_object_bytes(
            bucket=settings.minio_default_bucket,
            object_key=storage_key,
            data=raw_bytes,
            content_type=validation.mime_type,
        )
        rec = FileRecord(
            id=file_id,
            tenant_id=current_user.tenant_id,
            workspace_id=workspace_id,
            project_id=project_id,
            uploaded_by_user_id=current_user.user_id,
            folder_path=folder_path or "/",
            filename=validation.safe_filename,
            original_filename=file.filename or validation.safe_filename,
            mime_type=validation.mime_type,
            file_extension=validation.extension,
            size_bytes=validation.size_bytes,
            checksum_sha256=validation.checksum_sha256,
            storage_bucket=settings.minio_default_bucket,
            storage_key=storage_key,
            current_version=1,
            processing_status="queued",
            tags_json=[str(t) for t in tags],
            metadata_json={"scan_findings": validation.scan_findings},
        )
        session.add(rec)
        await session.flush()

    session.add(
        FileVersion(
            file_id=rec.id,
            tenant_id=rec.tenant_id,
            version_number=rec.current_version,
            size_bytes=rec.size_bytes,
            checksum_sha256=rec.checksum_sha256,
            storage_bucket=rec.storage_bucket,
            storage_key=rec.storage_key,
            uploaded_by_user_id=current_user.user_id,
        )
    )

    job = FileProcessingJob(
        tenant_id=rec.tenant_id,
        file_id=rec.id,
        status="queued",
        current_stage="UPLOAD",
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        stage_history_json=[
            {"stage": "UPLOAD", "status": "completed", "timestamp": datetime.now(timezone.utc).isoformat()}
        ],
    )
    session.add(job)
    session.add(
        AuditLog(
            tenant_id=current_user.tenant_id,
            actor_user_id=current_user.user_id,
            action="file.upload",
            resource_type="file",
            resource_id=rec.id,
            details_json={"filename": rec.filename, "version": rec.current_version},
        )
    )
    await session.commit()
    await session.refresh(job)

    if process_async:
        task_id = _enqueue_or_dispatch_job(job.id)
        if task_id:
            job.celery_task_id = task_id
            await session.commit()
        else:
            _dispatch_in_process_background(job.id)
    else:
        await run_processing_job(session, job_id=job.id, raw_bytes=raw_bytes)

    await session.refresh(rec)
    return _to_file_response(rec)


@router.get("/files", response_model=list[FileResponse])
async def list_files(
    project_id: str | None = Query(default=None),
    folder_path: str | None = Query(default=None),
    search: str | None = Query(default=None),
    current_user: CurrentUser = Depends(require_permissions("file:read")),
    session: AsyncSession = Depends(get_db_session),
) -> list[FileResponse]:
    stmt = select(FileRecord).where(FileRecord.tenant_id == current_user.tenant_id)
    if project_id:
        stmt = stmt.where(FileRecord.project_id == project_id)
    if folder_path:
        stmt = stmt.where(FileRecord.folder_path == folder_path)
    if search:
        stmt = stmt.where(FileRecord.filename.ilike(f"%{search}%"))
    rows = (await session.execute(stmt.order_by(FileRecord.created_at.desc()))).scalars().all()
    return [_to_file_response(r) for r in rows]


@router.get("/files/{file_id}", response_model=FileResponse)
async def get_file(
    file_id: str,
    current_user: CurrentUser = Depends(require_permissions("file:read")),
    session: AsyncSession = Depends(get_db_session),
) -> FileResponse:
    rec = (
        await session.execute(
            select(FileRecord).where(
                FileRecord.id == file_id, FileRecord.tenant_id == current_user.tenant_id
            )
        )
    ).scalar_one_or_none()
    if rec is None:
        raise NotFoundError("File", file_id)
    return _to_file_response(rec)


@router.get("/files/{file_id}/download")
async def download_file(
    file_id: str,
    current_user: CurrentUser = Depends(require_permissions("file:read")),
    session: AsyncSession = Depends(get_db_session),
) -> FastAPIResponse:
    rec = (
        await session.execute(
            select(FileRecord).where(
                FileRecord.id == file_id, FileRecord.tenant_id == current_user.tenant_id
            )
        )
    ).scalar_one_or_none()
    if rec is None:
        raise NotFoundError("File", file_id)
    data = get_object_bytes(bucket=rec.storage_bucket, object_key=rec.storage_key)
    return FastAPIResponse(
        content=data,
        media_type=rec.mime_type,
        headers={"Content-Disposition": f'attachment; filename="{rec.filename}"'},
    )


@router.get("/files/{file_id}/presign-download")
async def presign_download(
    file_id: str,
    current_user: CurrentUser = Depends(require_permissions("file:read")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, str | int]:
    rec = (
        await session.execute(
            select(FileRecord).where(
                FileRecord.id == file_id, FileRecord.tenant_id == current_user.tenant_id
            )
        )
    ).scalar_one_or_none()
    if rec is None:
        raise NotFoundError("File", file_id)
    url = presign_get_url(bucket=rec.storage_bucket, object_key=rec.storage_key, expires_seconds=900)
    return {"download_url": url, "expires_in_seconds": 900}


@router.get("/files/{file_id}/versions", response_model=list[FileVersionResponse])
async def list_file_versions(
    file_id: str,
    current_user: CurrentUser = Depends(require_permissions("file:read")),
    session: AsyncSession = Depends(get_db_session),
) -> list[FileVersionResponse]:
    rows = (
        await session.execute(
            select(FileVersion)
            .where(FileVersion.file_id == file_id, FileVersion.tenant_id == current_user.tenant_id)
            .order_by(FileVersion.version_number.desc())
        )
    ).scalars().all()
    return [
        FileVersionResponse(
            id=v.id,
            version_number=v.version_number,
            size_bytes=v.size_bytes,
            checksum_sha256=v.checksum_sha256,
            storage_key=v.storage_key,
            created_at=v.created_at,
        )
        for v in rows
    ]


@router.get("/files/{file_id}/jobs", response_model=list[FileProcessingJobResponse])
async def list_file_jobs(
    file_id: str,
    current_user: CurrentUser = Depends(require_permissions("file:read")),
    session: AsyncSession = Depends(get_db_session),
) -> list[FileProcessingJobResponse]:
    rows = (
        await session.execute(
            select(FileProcessingJob)
            .where(
                FileProcessingJob.file_id == file_id,
                FileProcessingJob.tenant_id == current_user.tenant_id,
            )
            .order_by(FileProcessingJob.created_at.desc())
        )
    ).scalars().all()
    return [
        FileProcessingJobResponse(
            id=j.id,
            file_id=j.file_id,
            status=j.status,
            current_stage=j.current_stage,
            attempt_count=j.attempt_count,
            chunk_size=j.chunk_size,
            chunk_overlap=j.chunk_overlap,
            error_message=j.error_message,
            stage_history_json=list(j.stage_history_json or []),
            metrics_json=dict(j.metrics_json or {}),
            started_at=j.started_at,
            completed_at=j.completed_at,
            created_at=j.created_at,
        )
        for j in rows
    ]


@router.post("/files/{file_id}/reprocess", response_model=FileProcessingJobResponse)
async def reprocess_file(
    file_id: str,
    process_async: bool = Query(default=True),
    current_user: CurrentUser = Depends(require_permissions("file:write")),
    session: AsyncSession = Depends(get_db_session),
) -> FileProcessingJobResponse:
    rec = (
        await session.execute(
            select(FileRecord).where(
                FileRecord.id == file_id, FileRecord.tenant_id == current_user.tenant_id
            )
        )
    ).scalar_one_or_none()
    if rec is None:
        raise NotFoundError("File", file_id)

    job = FileProcessingJob(
        tenant_id=rec.tenant_id,
        file_id=rec.id,
        status="queued",
        current_stage="UPLOAD",
        stage_history_json=[
            {"stage": "UPLOAD", "status": "reprocess_queued", "timestamp": datetime.now(timezone.utc).isoformat()}
        ],
    )
    rec.processing_status = "queued"
    session.add(job)
    await session.commit()
    await session.refresh(job)

    if process_async:
        task_id = _enqueue_or_dispatch_job(job.id)
        if task_id:
            job.celery_task_id = task_id
            await session.commit()
        else:
            _dispatch_in_process_background(job.id)
    else:
        job = await run_processing_job(session, job_id=job.id)

    return FileProcessingJobResponse(
        id=job.id,
        file_id=job.file_id,
        status=job.status,
        current_stage=job.current_stage,
        attempt_count=job.attempt_count,
        chunk_size=job.chunk_size,
        chunk_overlap=job.chunk_overlap,
        error_message=job.error_message,
        stage_history_json=list(job.stage_history_json or []),
        metrics_json=dict(job.metrics_json or {}),
        started_at=job.started_at,
        completed_at=job.completed_at,
        created_at=job.created_at,
    )


@router.delete("/files/{file_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_file(
    file_id: str,
    current_user: CurrentUser = Depends(require_permissions("file:write")),
    session: AsyncSession = Depends(get_db_session),
) -> Response:
    rec = (
        await session.execute(
            select(FileRecord).where(
                FileRecord.id == file_id, FileRecord.tenant_id == current_user.tenant_id
            )
        )
    ).scalar_one_or_none()
    if rec is None:
        raise NotFoundError("File", file_id)

    versions = (
        await session.execute(select(FileVersion).where(FileVersion.file_id == rec.id))
    ).scalars().all()
    for ver in versions:
        try:
            delete_object(bucket=ver.storage_bucket, object_key=ver.storage_key)
        except Exception:
            pass

    docs = (
        await session.execute(select(Document).where(Document.file_id == rec.id))
    ).scalars().all()
    for doc in docs:
        for key in (doc.artifact_key, doc.doclang_artifact_key, doc.markdown_artifact_key):
            if key and doc.artifact_bucket:
                try:
                    delete_object(bucket=doc.artifact_bucket, object_key=key)
                except Exception:
                    pass

    await session.delete(rec)
    session.add(
        AuditLog(
            tenant_id=current_user.tenant_id,
            actor_user_id=current_user.user_id,
            action="file.delete",
            resource_type="file",
            resource_id=file_id,
            details_json={"filename": rec.filename},
        )
    )
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _to_document_response(d: Document) -> DocumentResponse:
    return DocumentResponse(
        id=d.id,
        tenant_id=d.tenant_id,
        workspace_id=d.workspace_id,
        project_id=d.project_id,
        file_id=d.file_id,
        title=d.title,
        doc_type=d.doc_type,
        status=d.status,
        word_count=d.word_count,
        chunk_count=d.chunk_count,
        extraction_engine=d.extraction_engine,
        model_version=d.model_version,
        total_pages=d.total_pages,
        total_elements=d.total_elements,
        table_count=d.table_count,
        processing_duration_ms=d.processing_duration_ms,
        artifact_key=d.artifact_key,
        extracted_metadata_json=dict(d.extracted_metadata_json or {}),
        created_at=d.created_at,
        updated_at=d.updated_at,
    )


async def _get_doc_or_404(session: AsyncSession, tenant_id: str, document_id: str) -> Document:
    doc = (
        await session.execute(
            select(Document).where(
                Document.id == document_id,
                Document.tenant_id == tenant_id,
            )
        )
    ).scalar_one_or_none()
    if doc is None:
        raise NotFoundError("Document", document_id)
    return doc


@router.post("/documents/upload", response_model=FileResponse, status_code=status.HTTP_201_CREATED)
async def upload_document_alias(
    workspace_id: str = Form(...),
    project_id: str = Form(...),
    folder_path: str = Form("/"),
    tags_json: str = Form("[]"),
    chunk_size: int = Form(800),
    chunk_overlap: int = Form(120),
    process_async: bool = Form(True),
    file: UploadFile = File(...),
    current_user: CurrentUser = Depends(require_permissions("file:write")),
    session: AsyncSession = Depends(get_db_session),
) -> FileResponse:
    """Document-scoped upload endpoint delegating to the unified file ingestion workflow."""
    return await upload_file_direct(
        workspace_id=workspace_id,
        project_id=project_id,
        folder_path=folder_path,
        tags_json=tags_json,
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        process_async=process_async,
        file=file,
        current_user=current_user,
        session=session,
    )


@router.get("/documents", response_model=list[DocumentResponse])
async def list_documents(
    project_id: str | None = Query(default=None),
    current_user: CurrentUser = Depends(require_permissions("kb:read")),
    session: AsyncSession = Depends(get_db_session),
) -> list[DocumentResponse]:
    stmt = select(Document).where(Document.tenant_id == current_user.tenant_id)
    if project_id:
        stmt = stmt.where(Document.project_id == project_id)
    rows = (await session.execute(stmt.order_by(Document.created_at.desc()))).scalars().all()
    return [_to_document_response(d) for d in rows]


@router.get("/documents/{document_id}", response_model=DocumentResponse)
async def get_document(
    document_id: str,
    current_user: CurrentUser = Depends(require_permissions("kb:read")),
    session: AsyncSession = Depends(get_db_session),
) -> DocumentResponse:
    doc = await _get_doc_or_404(session, current_user.tenant_id, document_id)
    return _to_document_response(doc)


@router.get("/documents/{document_id}/status", response_model=DocumentStatusResponse)
async def get_document_status(
    document_id: str,
    current_user: CurrentUser = Depends(require_permissions("kb:read")),
    session: AsyncSession = Depends(get_db_session),
) -> DocumentStatusResponse:
    doc = await _get_doc_or_404(session, current_user.tenant_id, document_id)
    file_rec = None
    latest_job = None
    if doc.file_id:
        file_rec = (
            await session.execute(
                select(FileRecord).where(
                    FileRecord.id == doc.file_id,
                    FileRecord.tenant_id == current_user.tenant_id,
                )
            )
        ).scalar_one_or_none()
        latest_job = (
            await session.execute(
                select(FileProcessingJob)
                .where(
                    FileProcessingJob.file_id == doc.file_id,
                    FileProcessingJob.tenant_id == current_user.tenant_id,
                )
                .order_by(FileProcessingJob.created_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()

    return DocumentStatusResponse(
        document_id=doc.id,
        file_id=doc.file_id,
        filename=file_rec.filename if file_rec else doc.title,
        status=doc.status,
        processing_status=file_rec.processing_status if file_rec else doc.status,
        current_stage=latest_job.current_stage if latest_job else "MARK_AS_READY",
        attempt_count=latest_job.attempt_count if latest_job else 0,
        extraction_engine=doc.extraction_engine,
        model_version=doc.model_version,
        total_pages=doc.total_pages,
        total_elements=doc.total_elements,
        table_count=doc.table_count,
        chunk_count=doc.chunk_count,
        error_message=latest_job.error_message if latest_job else None,
        stage_history_json=list(latest_job.stage_history_json or []) if latest_job else [],
        metrics_json=dict(latest_job.metrics_json or {}) if latest_job else {},
        updated_at=doc.updated_at,
    )


@router.get("/documents/{document_id}/extraction", response_model=DocumentExtractionResponse)
async def get_document_extraction(
    document_id: str,
    include_doclang: bool = Query(default=False),
    current_user: CurrentUser = Depends(require_permissions("kb:read")),
    session: AsyncSession = Depends(get_db_session),
) -> DocumentExtractionResponse:
    doc = await _get_doc_or_404(session, current_user.tenant_id, document_id)
    artifact_data: dict = {}
    if doc.artifact_bucket and doc.artifact_key:
        try:
            raw_json = get_object_bytes(
                bucket=doc.artifact_bucket, object_key=doc.artifact_key
            )
            artifact_data = json.loads(raw_json.decode("utf-8"))
        except Exception:
            artifact_data = {}

    elements = list(artifact_data.get("elements") or [])
    tables = [el for el in elements if el.get("element_type") == "table" and el.get("table")]
    markdown = str(artifact_data.get("markdown") or "")
    if not markdown and not elements:
        # Graceful fallback for legacy records ingested before Docling artifacts existed
        chunk_rows = (
            await session.execute(
                select(DocumentChunk)
                .where(DocumentChunk.document_id == doc.id)
                .order_by(DocumentChunk.chunk_index.asc())
            )
        ).scalars().all()
        markdown = "\n\n".join(c.content for c in chunk_rows)

    return DocumentExtractionResponse(
        document_id=doc.id,
        title=doc.title,
        doc_type=doc.doc_type,
        extraction_engine=doc.extraction_engine,
        model_version=doc.model_version,
        total_pages=doc.total_pages,
        total_elements=doc.total_elements,
        table_count=doc.table_count,
        processing_duration_ms=doc.processing_duration_ms,
        artifact_key=doc.artifact_key,
        markdown=markdown,
        doclang_xml=artifact_data.get("doclang_xml") if include_doclang else None,
        elements=elements,
        tables=tables,
        metadata=dict(artifact_data.get("metadata") or doc.extracted_metadata_json or {}),
    )


@router.get("/documents/{document_id}/chunks", response_model=list[DocumentChunkResponse])
async def list_document_chunks(
    document_id: str,
    response: Response,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    element_type: str | None = Query(default=None),
    page_number: int | None = Query(default=None, ge=1),
    current_user: CurrentUser = Depends(require_permissions("kb:read")),
    session: AsyncSession = Depends(get_db_session),
) -> list[DocumentChunkResponse]:
    await _get_doc_or_404(session, current_user.tenant_id, document_id)
    base_where = [
        DocumentChunk.document_id == document_id,
        DocumentChunk.tenant_id == current_user.tenant_id,
    ]
    if element_type:
        base_where.append(DocumentChunk.element_type == element_type)
    if page_number is not None:
        base_where.append(DocumentChunk.page_number == page_number)

    total_count = (
        await session.execute(select(func.count()).select_from(DocumentChunk).where(*base_where))
    ).scalar_one()
    response.headers["X-Total-Count"] = str(int(total_count or 0))

    rows = (
        await session.execute(
            select(DocumentChunk)
            .where(*base_where)
            .order_by(DocumentChunk.chunk_index.asc())
            .offset(offset)
            .limit(limit)
        )
    ).scalars().all()
    return [
        DocumentChunkResponse(
            id=c.id,
            chunk_index=c.chunk_index,
            content=c.content,
            token_estimate=c.token_estimate,
            page_number=c.page_number,
            section_title=c.section_title,
            heading_path_json=list(c.heading_path_json or []),
            element_type=c.element_type,
            previous_chunk_id=c.previous_chunk_id,
            next_chunk_id=c.next_chunk_id,
            metadata_json=dict(c.metadata_json or {}),
        )
        for c in rows
    ]


@router.post("/documents/{document_id}/reprocess", response_model=FileProcessingJobResponse)
async def reprocess_document(
    document_id: str,
    process_async: bool = Query(default=True),
    current_user: CurrentUser = Depends(require_permissions("file:write")),
    session: AsyncSession = Depends(get_db_session),
) -> FileProcessingJobResponse:
    doc = await _get_doc_or_404(session, current_user.tenant_id, document_id)
    if not doc.file_id:
        raise NotFoundError("File", document_id)
    return await reprocess_file(
        file_id=doc.file_id,
        process_async=process_async,
        current_user=current_user,
        session=session,
    )


@router.delete("/documents/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document(
    document_id: str,
    current_user: CurrentUser = Depends(require_permissions("file:write")),
    session: AsyncSession = Depends(get_db_session),
) -> Response:
    doc = await _get_doc_or_404(session, current_user.tenant_id, document_id)
    for key in (doc.artifact_key, doc.doclang_artifact_key, doc.markdown_artifact_key):
        if key and doc.artifact_bucket:
            try:
                delete_object(bucket=doc.artifact_bucket, object_key=key)
            except Exception:
                pass
    await session.delete(doc)
    session.add(
        AuditLog(
            tenant_id=current_user.tenant_id,
            actor_user_id=current_user.user_id,
            action="document.delete",
            resource_type="document",
            resource_id=document_id,
            details_json={"title": doc.title},
        )
    )
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
