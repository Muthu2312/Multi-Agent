"""Document Intelligence Hybrid Retrieval and Grounded RAG Query endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db_session
from app.core.exceptions import NotFoundError
from app.models.identity import Project
from app.models.knowledge import KnowledgeBase
from app.rag.rag_service import answer_rag_query
from app.rag.retriever import hybrid_retrieve
from app.schemas.core_platform import (
    RAGQueryRequest,
    RAGQueryResponse,
    RAGRetrieveResponse,
)
from app.security.dependencies import CurrentUser, require_permissions

router = APIRouter(prefix="/rag", tags=["Document Intelligence & RAG"])


async def _verify_project(session: AsyncSession, tenant_id: str, project_id: str) -> None:
    proj = (
        await session.execute(
            select(Project).where(
                Project.id == project_id,
                Project.tenant_id == tenant_id,
            )
        )
    ).scalar_one_or_none()
    if proj is None:
        raise NotFoundError("Project", project_id)


@router.post("/retrieve", response_model=RAGRetrieveResponse)
async def rag_retrieve(
    payload: RAGQueryRequest,
    current_user: CurrentUser = Depends(require_permissions("kb:read")),
    session: AsyncSession = Depends(get_db_session),
) -> RAGRetrieveResponse:
    """Execute hybrid vector + full-text RRF retrieval with optional reranking."""
    await _verify_project(session, current_user.tenant_id, payload.project_id)
    kb: KnowledgeBase | None = None
    if payload.knowledge_base_id:
        kb = (
            await session.execute(
                select(KnowledgeBase).where(
                    KnowledgeBase.id == payload.knowledge_base_id,
                    KnowledgeBase.tenant_id == current_user.tenant_id,
                    KnowledgeBase.project_id == payload.project_id,
                )
            )
        ).scalar_one_or_none()
        if kb is None:
            raise NotFoundError("KnowledgeBase", payload.knowledge_base_id)

    bundle = await hybrid_retrieve(
        session,
        tenant_id=current_user.tenant_id,
        project_id=payload.project_id,
        kb=kb,
        query=payload.query,
        top_k=payload.top_k,
        similarity_threshold=payload.similarity_threshold,
        rerank=payload.rerank,
        document_ids=payload.document_ids,
        element_types=payload.element_types,
        page_numbers=payload.page_numbers,
        use_hybrid_rrf=True,
    )
    return RAGRetrieveResponse(
        query=payload.query,
        citations=bundle.citations,
        retrieval_latency_ms=bundle.retrieval_latency_ms,
        rerank_latency_ms=bundle.rerank_latency_ms,
    )


@router.post("/query", response_model=RAGQueryResponse)
async def rag_query(
    payload: RAGQueryRequest,
    current_user: CurrentUser = Depends(require_permissions("kb:read")),
    session: AsyncSession = Depends(get_db_session),
) -> RAGQueryResponse:
    """Retrieve grounded chunks via hybrid RRF + rerank and generate a cited LLM response."""
    await _verify_project(session, current_user.tenant_id, payload.project_id)
    return await answer_rag_query(
        session,
        tenant_id=current_user.tenant_id,
        payload=payload,
    )
