"""Hybrid vector + full-text RAG retrieval with Reciprocal Rank Fusion (RRF) and reranking."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from pgvector.sqlalchemy import Vector
from sqlalchemy import Float, bindparam, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.knowledge import (
    EMBEDDING_DIMENSIONS,
    Document,
    DocumentChunk,
    EmbeddingRecord,
    KnowledgeBase,
    KnowledgeBaseDocument,
)
from app.observability.logging import get_logger
from app.observability.metrics import RAG_RETRIEVAL_DURATION_SECONDS
from app.rag.embeddings import cosine_similarity, get_embedding_provider
from app.schemas.core_platform import RetrievedChunkCitation

logger = get_logger("hybrid_retriever")
WORD_RE = re.compile(r"[a-z0-9_]+")
RRF_K = 60


@dataclass(slots=True)
class RetrievalCandidate:
    chunk: DocumentChunk
    document: Document
    vector_score: float = 0.0
    lexical_score: float = 0.0
    vector_rank: int | None = None
    lexical_rank: int | None = None
    rrf_score: float = 0.0
    rerank_score: float = 0.0
    combined_score: float = 0.0


@runtime_checkable
class BaseReranker(Protocol):
    """Configurable extension point for cross-encoder or structural rerankers."""

    def rerank(self, query: str, candidates: list[RetrievalCandidate]) -> list[RetrievalCandidate]: ...


def _lexical_overlap_score(query: str, content: str) -> float:
    q_tokens = set(WORD_RE.findall(query.lower()))
    if not q_tokens:
        return 0.0
    c_tokens = set(WORD_RE.findall(content.lower()))
    if not c_tokens:
        return 0.0
    overlap = len(q_tokens & c_tokens) / len(q_tokens)
    phrase_bonus = 0.25 if query.strip().lower() in content.lower() else 0.0
    return min(1.0, overlap + phrase_bonus)


class StructuralCrossSignalReranker:
    """Reranker combining exact phrase, section heading, document title, and element type signals."""

    TABLE_HINTS = {"table", "price", "cost", "quantity", "amount", "row", "column", "total", "budget", "limit"}
    FORMULA_HINTS = {"formula", "equation", "calculate", "ratio", "score", "rate"}

    def rerank(self, query: str, candidates: list[RetrievalCandidate]) -> list[RetrievalCandidate]:
        q_lower = query.strip().lower()
        q_terms = set(WORD_RE.findall(q_lower))
        wants_table = bool(q_terms & self.TABLE_HINTS)
        wants_formula = bool(q_terms & self.FORMULA_HINTS)

        for cand in candidates:
            title_lex = _lexical_overlap_score(query, cand.document.title)
            heading_text = " ".join(cand.chunk.heading_path_json or [])
            heading_lex = _lexical_overlap_score(query, heading_text)
            exact_hit = 0.15 if q_lower and q_lower in cand.chunk.content.lower() else 0.0
            struct_bonus = 0.0
            if wants_table and cand.chunk.element_type == "table":
                struct_bonus = 0.12
            elif wants_formula and cand.chunk.element_type == "formula":
                struct_bonus = 0.12

            cand.rerank_score = min(
                1.0,
                (0.70 * cand.combined_score)
                + (0.15 * heading_lex)
                + (0.10 * title_lex)
                + exact_hit
                + struct_bonus,
            )
            cand.combined_score = cand.rerank_score
        return candidates


_active_reranker: BaseReranker = StructuralCrossSignalReranker()


def register_reranker(reranker: BaseReranker) -> None:
    """Register a custom reranker implementation globally."""
    global _active_reranker
    _active_reranker = reranker


def get_reranker() -> BaseReranker:
    return _active_reranker


@dataclass(slots=True)
class RetrievalResultBundle:
    citations: list[RetrievedChunkCitation]
    retrieval_latency_ms: int
    rerank_latency_ms: int


def _apply_common_filters(
    stmt,
    *,
    tenant_id: str,
    project_id: str,
    kb_id: str | None = None,
    document_ids: list[str] | None = None,
    element_types: list[str] | None = None,
    page_numbers: list[int] | None = None,
):
    if kb_id is not None:
        stmt = stmt.join(KnowledgeBaseDocument, KnowledgeBaseDocument.document_id == Document.id).where(
            KnowledgeBaseDocument.knowledge_base_id == kb_id,
            KnowledgeBaseDocument.tenant_id == tenant_id,
        )
    stmt = stmt.where(
        Document.tenant_id == tenant_id,
        Document.project_id == project_id,
        Document.status == "ready",
    )
    if document_ids:
        stmt = stmt.where(Document.id.in_(document_ids))
    if element_types:
        stmt = stmt.where(DocumentChunk.element_type.in_(element_types))
    if page_numbers:
        stmt = stmt.where(DocumentChunk.page_number.in_(page_numbers))
    return stmt


async def hybrid_retrieve(
    session: AsyncSession,
    *,
    tenant_id: str,
    project_id: str,
    query: str,
    kb: KnowledgeBase | None = None,
    top_k: int = 5,
    similarity_threshold: float = 0.0,
    rerank: bool | None = None,
    document_ids: list[str] | None = None,
    element_types: list[str] | None = None,
    page_numbers: list[int] | None = None,
    use_hybrid_rrf: bool = True,
) -> RetrievalResultBundle:
    """Execute tenant- and project-scoped hybrid vector + FTS retrieval with RRF & reranking."""
    settings = get_settings()
    effective_rerank = (
        rerank
        if rerank is not None
        else (kb.rerank_enabled if kb is not None else settings.reranker_enabled)
    )
    embedding_provider_name = kb.embedding_provider if kb is not None else "local-hash-384"
    provider = get_embedding_provider(embedding_provider_name)
    query_vec = provider.embed_text(query)

    t_ret_start = time.perf_counter()
    is_postgres = settings.database_url.startswith("postgresql")
    candidate_limit = max(top_k * 4, 24)
    candidates_by_chunk: dict[str, RetrievalCandidate] = {}

    if is_postgres:
        # 1. Dense pgvector similarity leg
        distance_expr = EmbeddingRecord.embedding.op("<=>", return_type=Float)(
            bindparam("qvec", query_vec, type_=Vector(EMBEDDING_DIMENSIONS))
        )
        vec_stmt = (
            select(DocumentChunk, Document, (1.0 - distance_expr).label("vector_score"))
            .join(EmbeddingRecord, EmbeddingRecord.chunk_id == DocumentChunk.id)
            .join(Document, Document.id == DocumentChunk.document_id)
        )
        vec_stmt = _apply_common_filters(
            vec_stmt,
            tenant_id=tenant_id,
            project_id=project_id,
            kb_id=kb.id if kb else None,
            document_ids=document_ids,
            element_types=element_types,
            page_numbers=page_numbers,
        ).order_by(distance_expr.asc()).limit(candidate_limit)

        vec_rows = (await session.execute(vec_stmt)).all()
        for rank, (chunk, doc, vec_score) in enumerate(vec_rows, start=1):
            candidates_by_chunk[chunk.id] = RetrievalCandidate(
                chunk=chunk,
                document=doc,
                vector_score=float(vec_score or 0.0),
                vector_rank=rank,
            )

        # 2. Full-Text Search leg using ix_document_chunks_fts GIN index
        if use_hybrid_rrf and query.strip():
            ts_vec = func.to_tsvector("english", DocumentChunk.content)
            ts_query = func.plainto_tsquery("english", query)
            fts_rank_expr = func.ts_rank_cd(ts_vec, ts_query)
            fts_stmt = (
                select(DocumentChunk, Document, fts_rank_expr.label("fts_score"))
                .join(Document, Document.id == DocumentChunk.document_id)
                .where(ts_vec.op("@@")(ts_query))
            )
            fts_stmt = _apply_common_filters(
                fts_stmt,
                tenant_id=tenant_id,
                project_id=project_id,
                kb_id=kb.id if kb else None,
                document_ids=document_ids,
                element_types=element_types,
                page_numbers=page_numbers,
            ).order_by(fts_rank_expr.desc()).limit(candidate_limit)

            fts_rows = (await session.execute(fts_stmt)).all()
            for rank, (chunk, doc, fts_score) in enumerate(fts_rows, start=1):
                cand = candidates_by_chunk.get(chunk.id)
                if cand is None:
                    cand = RetrievalCandidate(chunk=chunk, document=doc, vector_score=0.0)
                    candidates_by_chunk[chunk.id] = cand
                cand.lexical_rank = rank
                cand.lexical_score = min(1.0, float(fts_score or 0.0))
    else:
        stmt = (
            select(DocumentChunk, Document, EmbeddingRecord)
            .join(EmbeddingRecord, EmbeddingRecord.chunk_id == DocumentChunk.id)
            .join(Document, Document.id == DocumentChunk.document_id)
        )
        stmt = _apply_common_filters(
            stmt,
            tenant_id=tenant_id,
            project_id=project_id,
            kb_id=kb.id if kb else None,
            document_ids=document_ids,
            element_types=element_types,
            page_numbers=page_numbers,
        )
        rows = (await session.execute(stmt)).all()
        for chunk, doc, emb in rows:
            vec_score = cosine_similarity(query_vec, list(emb.embedding or []))
            lex_score = _lexical_overlap_score(query, chunk.content)
            candidates_by_chunk[chunk.id] = RetrievalCandidate(
                chunk=chunk,
                document=doc,
                vector_score=vec_score,
                lexical_score=lex_score,
            )

        # Assign dense & lexical ranks for RRF parity on SQLite
        by_vec = sorted(candidates_by_chunk.values(), key=lambda c: c.vector_score, reverse=True)
        for rank, cand in enumerate(by_vec, start=1):
            cand.vector_rank = rank
        by_lex = sorted(
            [c for c in candidates_by_chunk.values() if c.lexical_score > 0.0],
            key=lambda c: c.lexical_score,
            reverse=True,
        )
        for rank, cand in enumerate(by_lex, start=1):
            cand.lexical_rank = rank

    # Compute lexical score + Reciprocal Rank Fusion across both legs
    max_rrf = 2.0 / (RRF_K + 1)
    all_candidates = list(candidates_by_chunk.values())
    for cand in all_candidates:
        if cand.lexical_score == 0.0:
            cand.lexical_score = _lexical_overlap_score(query, cand.chunk.content)
        else:
            cand.lexical_score = max(
                cand.lexical_score, _lexical_overlap_score(query, cand.chunk.content)
            )
        rrf_raw = 0.0
        if cand.vector_rank is not None:
            rrf_raw += 1.0 / (RRF_K + cand.vector_rank)
        if cand.lexical_rank is not None:
            rrf_raw += 1.0 / (RRF_K + cand.lexical_rank)
        cand.rrf_score = min(1.0, rrf_raw / max_rrf) if use_hybrid_rrf else 0.0

        dense_lex = (0.65 * max(0.0, cand.vector_score)) + (0.35 * cand.lexical_score)
        cand.combined_score = (
            min(1.0, (0.70 * dense_lex) + (0.30 * cand.rrf_score))
            if use_hybrid_rrf
            else dense_lex
        )

    retrieval_latency_ms = int((time.perf_counter() - t_ret_start) * 1000)
    RAG_RETRIEVAL_DURATION_SECONDS.labels(
        mode="hybrid_rrf" if use_hybrid_rrf else "vector"
    ).observe(retrieval_latency_ms / 1000.0)

    t_rerank_start = time.perf_counter()
    if effective_rerank and all_candidates:
        all_candidates = get_reranker().rerank(query, all_candidates)
    rerank_latency_ms = int((time.perf_counter() - t_rerank_start) * 1000)

    citations: list[RetrievedChunkCitation] = []
    for cand in all_candidates:
        if cand.combined_score < similarity_threshold and cand.lexical_score == 0.0:
            continue
        meta = dict(cand.chunk.metadata_json or {})
        page_no = cand.chunk.page_number if cand.chunk.page_number is not None else meta.get("page_number")
        heading_path = list(cand.chunk.heading_path_json or meta.get("heading_path") or [])
        section_title = cand.chunk.section_title or meta.get("section_title")
        element_type = cand.chunk.element_type or meta.get("element_type") or "text"

        citations.append(
            RetrievedChunkCitation(
                chunk_id=cand.chunk.id,
                document_id=cand.document.id,
                document_title=cand.document.title,
                file_id=cand.document.file_id,
                chunk_index=cand.chunk.chunk_index,
                content=cand.chunk.content,
                page_number=page_no,
                section_title=section_title,
                heading_path=heading_path,
                element_type=element_type,
                vector_score=round(cand.vector_score, 4),
                lexical_score=round(cand.lexical_score, 4),
                rrf_score=round(cand.rrf_score, 4),
                rerank_score=round(cand.rerank_score, 4),
                combined_score=round(cand.combined_score, 4),
                metadata_json=meta,
            )
        )

    citations.sort(key=lambda item: item.combined_score, reverse=True)
    return RetrievalResultBundle(
        citations=citations[:top_k],
        retrieval_latency_ms=retrieval_latency_ms,
        rerank_latency_ms=rerank_latency_ms,
    )


async def query_knowledge_base(
    session: AsyncSession,
    *,
    kb: KnowledgeBase,
    query: str,
    top_k: int | None = None,
    similarity_threshold: float | None = None,
    rerank: bool | None = None,
    document_ids: list[str] | None = None,
    element_types: list[str] | None = None,
    page_numbers: list[int] | None = None,
    use_hybrid_rrf: bool = True,
) -> list[RetrievedChunkCitation]:
    """Execute tenant- and KB-scoped hybrid retrieval returning ranked chunk citations."""
    bundle = await hybrid_retrieve(
        session,
        tenant_id=kb.tenant_id,
        project_id=kb.project_id,
        query=query,
        kb=kb,
        top_k=top_k if top_k is not None else kb.top_k,
        similarity_threshold=(
            similarity_threshold if similarity_threshold is not None else kb.similarity_threshold
        ),
        rerank=rerank if rerank is not None else kb.rerank_enabled,
        document_ids=document_ids,
        element_types=element_types,
        page_numbers=page_numbers,
        use_hybrid_rrf=use_hybrid_rrf,
    )
    return bundle.citations
