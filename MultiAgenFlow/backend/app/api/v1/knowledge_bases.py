"""Knowledge Base management, document attachment, and hybrid RAG retrieval endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db_session
from app.core.exceptions import NotFoundError
from app.models.identity import AuditLog, Project
from app.models.knowledge import Document, KnowledgeBase, KnowledgeBaseDocument
from app.rag.retriever import hybrid_retrieve, query_knowledge_base
from app.schemas.core_platform import (
    AttachDocumentsRequest,
    KnowledgeBaseCreateRequest,
    KnowledgeBaseResponse,
    KnowledgeBaseUpdateRequest,
    KnowledgeQueryRequest,
    KnowledgeQueryResponse,
)
from app.security.dependencies import CurrentUser, require_permissions

router = APIRouter(prefix="/knowledge-bases", tags=["Knowledge Bases & RAG"])


async def _kb_doc_ids(session: AsyncSession, kb_id: str) -> list[str]:
    rows = (
        await session.execute(
            select(KnowledgeBaseDocument.document_id).where(
                KnowledgeBaseDocument.knowledge_base_id == kb_id
            )
        )
    ).scalars().all()
    return list(rows)


def _to_kb_response(kb: KnowledgeBase, doc_ids: list[str]) -> KnowledgeBaseResponse:
    return KnowledgeBaseResponse(
        id=kb.id,
        tenant_id=kb.tenant_id,
        workspace_id=kb.workspace_id,
        project_id=kb.project_id,
        name=kb.name,
        description=kb.description,
        embedding_provider=kb.embedding_provider,
        chunk_strategy=kb.chunk_strategy,
        chunk_size=kb.chunk_size,
        chunk_overlap=kb.chunk_overlap,
        top_k=kb.top_k,
        similarity_threshold=kb.similarity_threshold,
        rerank_enabled=kb.rerank_enabled,
        status=kb.status,
        document_count=len(doc_ids),
        document_ids=doc_ids,
        created_at=kb.created_at,
        updated_at=kb.updated_at,
    )


@router.get("", response_model=list[KnowledgeBaseResponse])
async def list_knowledge_bases(
    project_id: str | None = Query(default=None),
    current_user: CurrentUser = Depends(require_permissions("kb:read")),
    session: AsyncSession = Depends(get_db_session),
) -> list[KnowledgeBaseResponse]:
    stmt = select(KnowledgeBase).where(KnowledgeBase.tenant_id == current_user.tenant_id)
    if project_id:
        stmt = stmt.where(KnowledgeBase.project_id == project_id)
    kbs = (await session.execute(stmt.order_by(KnowledgeBase.created_at.desc()))).scalars().all()

    link_rows = (
        await session.execute(
            select(
                KnowledgeBaseDocument.knowledge_base_id,
                KnowledgeBaseDocument.document_id,
            ).where(KnowledgeBaseDocument.tenant_id == current_user.tenant_id)
        )
    ).all()
    doc_ids_by_kb: dict[str, list[str]] = {}
    for kbid, docid in link_rows:
        doc_ids_by_kb.setdefault(kbid, []).append(docid)
    return [_to_kb_response(kb, doc_ids_by_kb.get(kb.id, [])) for kb in kbs]


@router.post("", response_model=KnowledgeBaseResponse, status_code=status.HTTP_201_CREATED)
async def create_knowledge_base(
    payload: KnowledgeBaseCreateRequest,
    current_user: CurrentUser = Depends(require_permissions("kb:write")),
    session: AsyncSession = Depends(get_db_session),
) -> KnowledgeBaseResponse:
    proj = (
        await session.execute(
            select(Project).where(
                Project.id == payload.project_id,
                Project.workspace_id == payload.workspace_id,
                Project.tenant_id == current_user.tenant_id,
            )
        )
    ).scalar_one_or_none()
    if proj is None:
        raise NotFoundError("Project", payload.project_id)

    kb = KnowledgeBase(
        tenant_id=current_user.tenant_id,
        workspace_id=payload.workspace_id,
        project_id=payload.project_id,
        name=payload.name,
        description=payload.description,
        embedding_provider=payload.embedding_provider,
        chunk_strategy=payload.chunk_strategy,
        chunk_size=payload.chunk_size,
        chunk_overlap=payload.chunk_overlap,
        top_k=payload.top_k,
        similarity_threshold=payload.similarity_threshold,
        rerank_enabled=payload.rerank_enabled,
        status="active",
    )
    session.add(kb)
    await session.flush()
    session.add(
        AuditLog(
            tenant_id=current_user.tenant_id,
            actor_user_id=current_user.user_id,
            action="knowledge_base.create",
            resource_type="knowledge_base",
            resource_id=kb.id,
            details_json={"name": kb.name, "project_id": kb.project_id},
        )
    )
    await session.commit()
    await session.refresh(kb)
    return _to_kb_response(kb, [])


@router.patch("/{kb_id}", response_model=KnowledgeBaseResponse)
async def update_knowledge_base(
    kb_id: str,
    payload: KnowledgeBaseUpdateRequest,
    current_user: CurrentUser = Depends(require_permissions("kb:write")),
    session: AsyncSession = Depends(get_db_session),
) -> KnowledgeBaseResponse:
    kb = (
        await session.execute(
            select(KnowledgeBase).where(
                KnowledgeBase.id == kb_id, KnowledgeBase.tenant_id == current_user.tenant_id
            )
        )
    ).scalar_one_or_none()
    if kb is None:
        raise NotFoundError("KnowledgeBase", kb_id)

    if payload.name is not None:
        kb.name = payload.name
    if payload.description is not None:
        kb.description = payload.description
    if payload.top_k is not None:
        kb.top_k = payload.top_k
    if payload.similarity_threshold is not None:
        kb.similarity_threshold = payload.similarity_threshold
    if payload.rerank_enabled is not None:
        kb.rerank_enabled = payload.rerank_enabled
    await session.commit()
    await session.refresh(kb)
    return _to_kb_response(kb, await _kb_doc_ids(session, kb.id))


@router.post("/{kb_id}/documents", response_model=KnowledgeBaseResponse)
async def attach_documents(
    kb_id: str,
    payload: AttachDocumentsRequest,
    current_user: CurrentUser = Depends(require_permissions("kb:write")),
    session: AsyncSession = Depends(get_db_session),
) -> KnowledgeBaseResponse:
    kb = (
        await session.execute(
            select(KnowledgeBase).where(
                KnowledgeBase.id == kb_id, KnowledgeBase.tenant_id == current_user.tenant_id
            )
        )
    ).scalar_one_or_none()
    if kb is None:
        raise NotFoundError("KnowledgeBase", kb_id)

    for doc_id in payload.document_ids:
        doc = (
            await session.execute(
                select(Document).where(
                    Document.id == doc_id,
                    Document.tenant_id == current_user.tenant_id,
                    Document.project_id == kb.project_id,
                )
            )
        ).scalar_one_or_none()
        if doc is None:
            raise NotFoundError("Document", doc_id)

        existing = (
            await session.execute(
                select(KnowledgeBaseDocument).where(
                    KnowledgeBaseDocument.knowledge_base_id == kb.id,
                    KnowledgeBaseDocument.document_id == doc.id,
                )
            )
        ).scalar_one_or_none()
        if existing is None:
            session.add(
                KnowledgeBaseDocument(
                    knowledge_base_id=kb.id,
                    document_id=doc.id,
                    tenant_id=current_user.tenant_id,
                )
            )

    await session.commit()
    return _to_kb_response(kb, await _kb_doc_ids(session, kb.id))


@router.delete("/{kb_id}/documents/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
async def detach_document(
    kb_id: str,
    document_id: str,
    current_user: CurrentUser = Depends(require_permissions("kb:write")),
    session: AsyncSession = Depends(get_db_session),
) -> Response:
    await session.execute(
        delete(KnowledgeBaseDocument).where(
            KnowledgeBaseDocument.knowledge_base_id == kb_id,
            KnowledgeBaseDocument.document_id == document_id,
            KnowledgeBaseDocument.tenant_id == current_user.tenant_id,
        )
    )
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{kb_id}/query", response_model=KnowledgeQueryResponse)
async def query_kb(
    kb_id: str,
    payload: KnowledgeQueryRequest,
    current_user: CurrentUser = Depends(require_permissions("kb:read")),
    session: AsyncSession = Depends(get_db_session),
) -> KnowledgeQueryResponse:
    kb = (
        await session.execute(
            select(KnowledgeBase).where(
                KnowledgeBase.id == kb_id, KnowledgeBase.tenant_id == current_user.tenant_id
            )
        )
    ).scalar_one_or_none()
    if kb is None:
        raise NotFoundError("KnowledgeBase", kb_id)

    bundle = await hybrid_retrieve(
        session,
        tenant_id=kb.tenant_id,
        project_id=kb.project_id,
        kb=kb,
        query=payload.query,
        top_k=payload.top_k if payload.top_k is not None else kb.top_k,
        similarity_threshold=(
            payload.similarity_threshold
            if payload.similarity_threshold is not None
            else kb.similarity_threshold
        ),
        rerank=payload.rerank if payload.rerank is not None else kb.rerank_enabled,
        document_ids=payload.document_ids,
        element_types=payload.element_types,
        page_numbers=payload.page_numbers,
        use_hybrid_rrf=payload.use_hybrid_rrf,
    )
    return KnowledgeQueryResponse(
        knowledge_base_id=kb.id,
        query=payload.query,
        results=bundle.citations,
        retrieval_latency_ms=bundle.retrieval_latency_ms,
        rerank_latency_ms=bundle.rerank_latency_ms,
    )


@router.delete("/{kb_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_knowledge_base(
    kb_id: str,
    current_user: CurrentUser = Depends(require_permissions("kb:write")),
    session: AsyncSession = Depends(get_db_session),
) -> Response:
    kb = (
        await session.execute(
            select(KnowledgeBase).where(
                KnowledgeBase.id == kb_id, KnowledgeBase.tenant_id == current_user.tenant_id
            )
        )
    ).scalar_one_or_none()
    if kb is None:
        raise NotFoundError("KnowledgeBase", kb_id)
    await session.delete(kb)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
