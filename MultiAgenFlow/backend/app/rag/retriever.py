"""Tenant- and project-scoped hybrid vector + lexical RAG retrieval with reranking."""

from __future__ import annotations

import re

from pgvector.sqlalchemy import Vector
from sqlalchemy import Float, bindparam, select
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
from app.rag.embeddings import cosine_similarity, get_embedding_provider
from app.schemas.core_platform import RetrievedChunkCitation

WORD_RE = re.compile(r"[a-z0-9_]+")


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


async def query_knowledge_base(
    session: AsyncSession,
    *,
    kb: KnowledgeBase,
    query: str,
    top_k: int | None = None,
    similarity_threshold: float | None = None,
    rerank: bool | None = None,
) -> list[RetrievedChunkCitation]:
    """Execute tenant- and KB-scoped hybrid retrieval returning ranked chunk citations."""
    effective_top_k = top_k if top_k is not None else kb.top_k
    effective_threshold = (
        similarity_threshold if similarity_threshold is not None else kb.similarity_threshold
    )
    effective_rerank = rerank if rerank is not None else kb.rerank_enabled

    provider = get_embedding_provider(kb.embedding_provider)
    query_vec = provider.embed_text(query)

    settings = get_settings()
    is_postgres = settings.database_url.startswith("postgresql")

    candidates: list[tuple[DocumentChunk, Document, float]] = []

    if is_postgres:
        distance_expr = EmbeddingRecord.embedding.op("<=>", return_type=Float)(
            bindparam("qvec", query_vec, type_=Vector(EMBEDDING_DIMENSIONS))
        )
        stmt = (
            select(DocumentChunk, Document, (1.0 - distance_expr).label("vector_score"))
            .join(EmbeddingRecord, EmbeddingRecord.chunk_id == DocumentChunk.id)
            .join(Document, Document.id == DocumentChunk.document_id)
            .join(KnowledgeBaseDocument, KnowledgeBaseDocument.document_id == Document.id)
            .where(
                KnowledgeBaseDocument.knowledge_base_id == kb.id,
                KnowledgeBaseDocument.tenant_id == kb.tenant_id,
                Document.tenant_id == kb.tenant_id,
                Document.project_id == kb.project_id,
                Document.status == "ready",
            )
            .order_by(distance_expr.asc())
            .limit(max(effective_top_k * 4, 20))
        )
        rows = (await session.execute(stmt)).all()
        for chunk, doc, vec_score in rows:
            candidates.append((chunk, doc, float(vec_score or 0.0)))
    else:
        stmt = (
            select(DocumentChunk, Document, EmbeddingRecord)
            .join(EmbeddingRecord, EmbeddingRecord.chunk_id == DocumentChunk.id)
            .join(Document, Document.id == DocumentChunk.document_id)
            .join(KnowledgeBaseDocument, KnowledgeBaseDocument.document_id == Document.id)
            .where(
                KnowledgeBaseDocument.knowledge_base_id == kb.id,
                KnowledgeBaseDocument.tenant_id == kb.tenant_id,
                Document.tenant_id == kb.tenant_id,
                Document.project_id == kb.project_id,
                Document.status == "ready",
            )
        )
        rows = (await session.execute(stmt)).all()
        for chunk, doc, emb in rows:
            vec_score = cosine_similarity(query_vec, list(emb.embedding or []))
            candidates.append((chunk, doc, vec_score))

    scored: list[RetrievedChunkCitation] = []
    for chunk, doc, vec_score in candidates:
        lex_score = _lexical_overlap_score(query, chunk.content)
        combined = (0.65 * max(0.0, vec_score)) + (0.35 * lex_score)
        if effective_rerank:
            # Boost exact multi-word contiguous matches & title alignment
            title_lex = _lexical_overlap_score(query, doc.title)
            combined = min(1.0, (0.85 * combined) + (0.15 * title_lex))
        if combined < effective_threshold and lex_score == 0.0:
            continue
        scored.append(
            RetrievedChunkCitation(
                chunk_id=chunk.id,
                document_id=doc.id,
                document_title=doc.title,
                file_id=doc.file_id,
                chunk_index=chunk.chunk_index,
                content=chunk.content,
                vector_score=round(vec_score, 4),
                lexical_score=round(lex_score, 4),
                combined_score=round(combined, 4),
                metadata_json=dict(chunk.metadata_json or {}),
            )
        )

    scored.sort(key=lambda item: item.combined_score, reverse=True)
    return scored[:effective_top_k]
