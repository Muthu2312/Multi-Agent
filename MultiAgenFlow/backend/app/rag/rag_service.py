"""Grounded RAG context builder and citation-enforcing LLM answer generation."""

from __future__ import annotations

import time

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError, NotFoundError
from app.models.agents import LLMProvider, ModelConfiguration
from app.models.knowledge import KnowledgeBase
from app.observability.logging import get_logger
from app.rag.retriever import RetrievalResultBundle, hybrid_retrieve
from app.schemas.core_platform import RAGQueryRequest, RAGQueryResponse, RetrievedChunkCitation
from app.services.llm_gateway import invoke_with_fallback

logger = get_logger("rag_service")


def build_rag_context(
    citations: list[RetrievedChunkCitation],
    *,
    max_context_tokens: int = 3000,
) -> tuple[str, list[RetrievedChunkCitation]]:
    """Construct compact source-attributed context blocks within the token budget."""
    blocks: list[str] = []
    included: list[RetrievedChunkCitation] = []
    used_tokens = 0

    for idx, cite in enumerate(citations, start=1):
        page_str = f"Page {cite.page_number}" if cite.page_number else "Page N/A"
        section_str = " > ".join(cite.heading_path) if cite.heading_path else (cite.section_title or "General")
        header = (
            f"[Source {idx}] Document: {cite.document_title} | {page_str} | "
            f"Section: {section_str} | Type: {cite.element_type}"
        )
        block = f"{header}\n{cite.content.strip()}"
        block_tokens = max(1, len(block.split()))
        if included and (used_tokens + block_tokens) > max_context_tokens:
            break
        blocks.append(block)
        included.append(cite)
        used_tokens += block_tokens

    return "\n\n---\n\n".join(blocks), included


async def _resolve_chat_model(
    session: AsyncSession,
    *,
    tenant_id: str,
    model_id: str | None,
) -> tuple[ModelConfiguration, LLMProvider]:
    if model_id:
        model = (
            await session.execute(
                select(ModelConfiguration).where(
                    ModelConfiguration.id == model_id,
                    ModelConfiguration.tenant_id == tenant_id,
                    ModelConfiguration.is_enabled.is_(True),
                )
            )
        ).scalar_one_or_none()
        if model is None:
            raise NotFoundError("ModelConfiguration", model_id)
    else:
        model = (
            await session.execute(
                select(ModelConfiguration)
                .where(
                    ModelConfiguration.tenant_id == tenant_id,
                    ModelConfiguration.model_type == "chat",
                    ModelConfiguration.is_enabled.is_(True),
                )
                .order_by(ModelConfiguration.created_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if model is None:
            raise AppError(
                code="NO_CHAT_MODEL_CONFIGURED",
                message="Configure an active chat model in Model Providers to generate grounded RAG answers.",
                status_code=422,
            )

    provider = (
        await session.execute(
            select(LLMProvider).where(
                LLMProvider.id == model.provider_id,
                LLMProvider.tenant_id == tenant_id,
                LLMProvider.is_enabled.is_(True),
            )
        )
    ).scalar_one_or_none()
    if provider is None:
        raise AppError(
            code="PROVIDER_DISABLED",
            message="The LLM provider backing the selected chat model is disabled or missing.",
            status_code=422,
        )
    return model, provider


async def answer_rag_query(
    session: AsyncSession,
    *,
    tenant_id: str,
    payload: RAGQueryRequest,
) -> RAGQueryResponse:
    """Retrieve relevant document chunks via hybrid RRF and generate a grounded cited answer."""
    kb: KnowledgeBase | None = None
    if payload.knowledge_base_id:
        kb = (
            await session.execute(
                select(KnowledgeBase).where(
                    KnowledgeBase.id == payload.knowledge_base_id,
                    KnowledgeBase.tenant_id == tenant_id,
                    KnowledgeBase.project_id == payload.project_id,
                )
            )
        ).scalar_one_or_none()
        if kb is None:
            raise NotFoundError("KnowledgeBase", payload.knowledge_base_id)

    bundle: RetrievalResultBundle = await hybrid_retrieve(
        session,
        tenant_id=tenant_id,
        project_id=payload.project_id,
        query=payload.query,
        kb=kb,
        top_k=payload.top_k,
        similarity_threshold=payload.similarity_threshold,
        rerank=payload.rerank,
        document_ids=payload.document_ids,
        element_types=payload.element_types,
        page_numbers=payload.page_numbers,
        use_hybrid_rrf=True,
    )

    if not bundle.citations:
        return RAGQueryResponse(
            query=payload.query,
            answer=(
                "I could not find relevant information in the authorized documents for your query. "
                "No supporting chunks matched the search criteria."
            ),
            grounded=False,
            insufficient_evidence=True,
            citations=[],
            retrieval_latency_ms=bundle.retrieval_latency_ms,
            rerank_latency_ms=bundle.rerank_latency_ms,
            generation_latency_ms=0,
            total_tokens=0,
        )

    context_text, included_citations = build_rag_context(
        bundle.citations, max_context_tokens=payload.max_context_tokens
    )
    model, provider = await _resolve_chat_model(
        session, tenant_id=tenant_id, model_id=payload.model_id
    )

    system_prompt = (
        "You are an enterprise Document Intelligence RAG assistant.\n"
        "Answer the user's question using ONLY the provided authorized <sources> below.\n"
        "Strict rules:\n"
        "1. Cite every factual claim with its exact source tag, filename, and page number "
        "(e.g. [Source 1: filename.pdf, Page 2]).\n"
        "2. Never invent or guess page numbers, table values, or document names not shown in <sources>.\n"
        "3. If the answer is missing or only partially supported by <sources>, explicitly state what is uncertain or absent."
    )
    user_prompt = (
        f"Question:\n{payload.query}\n\n"
        f"<sources>\n{context_text}\n</sources>"
    )

    gen_start_ns = time.perf_counter()
    llm_res = await invoke_with_fallback(
        primary=(provider, model),
        fallback=None,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        temperature=0.1,
        max_tokens=min(2048, model.max_output_tokens or 1024),
        timeout_seconds=int((provider.settings_json or {}).get("timeout_seconds", 60)),
        max_retries=1,
    )
    gen_latency_ms = int((time.perf_counter() - gen_start_ns) * 1000)

    logger.info(
        "rag_query_completed",
        project_id=payload.project_id,
        citations=len(included_citations),
        retrieval_ms=bundle.retrieval_latency_ms,
        rerank_ms=bundle.rerank_latency_ms,
        generation_ms=gen_latency_ms,
        tokens=llm_res.total_tokens,
    )
    return RAGQueryResponse(
        query=payload.query,
        answer=llm_res.content,
        grounded=True,
        insufficient_evidence=False,
        model_used=llm_res.model_name,
        provider_used=llm_res.provider_name,
        citations=included_citations,
        retrieval_latency_ms=bundle.retrieval_latency_ms,
        rerank_latency_ms=bundle.rerank_latency_ms,
        generation_latency_ms=gen_latency_ms,
        total_tokens=llm_res.total_tokens,
    )
