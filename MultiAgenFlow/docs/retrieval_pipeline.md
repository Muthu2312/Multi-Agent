# Hybrid Retrieval, Reranking & Grounded RAG Pipeline

Implemented in `backend/app/rag/embeddings.py`, `backend/app/rag/retriever.py`, and `backend/app/rag/rag_service.py`.

## 1. Embeddings (`EmbeddingService`)
- Default provider: `LocalHashEmbeddingProvider` (`local-hash-384`, `maf-embed-v1`, **384 dimensions** matching `embeddings.embedding` `Vector(384)` + `ix_embeddings_hnsw_cosine`).
- Batches unique non-empty chunks (`EMBEDDING_BATCH_SIZE=32`), deduplicates via SHA-256 against existing hashes during reprocessing, skips whitespace-only chunks, retries HTTP `429`/5xx with exponential backoff, and validates 384-d finite vectors.
- Supports external OpenAI-compatible embedding providers via `OpenAICompatibleEmbeddingProvider` enforcing `dimensions=384`.

## 2. Hybrid Retrieval with Reciprocal Rank Fusion (`hybrid_retrieve`)
1. **Dense Vector Leg**: Cosine similarity via pgvector `<=>` operator on PostgreSQL (`ix_embeddings_hnsw_cosine`) or `cosine_similarity` in SQLite test mode.
2. **Keyword / Full-Text Leg**: PostgreSQL `to_tsvector('english', content) @@ plainto_tsquery('english', query)` ranked by `ts_rank_cd` using the GIN index (`ix_document_chunks_fts`), with lexical token-overlap parity on SQLite.
3. **Scoped Metadata Filtering**: Enforces `tenant_id` and `project_id` isolation plus optional `knowledge_base_id`, `document_ids`, `element_types`, and `page_numbers` filters.
4. **Reciprocal Rank Fusion (RRF)**: Combines vector rank (`vec_rank`) and full-text rank (`fts_rank`) using `1 / (60 + rank)` normalized and blended with dense/lexical scores.

## 3. Configurable Reranking
- Default `StructuralCrossSignalReranker` boosts exact contiguous query phrase hits, section heading path overlap, document title overlap, and structural alignment (`table` / `formula` boosts when queries ask about tabular values or equations).
- Custom rerankers can implement `BaseReranker` and register via `register_reranker(...)`.

## 4. Grounded Answer Generation (`answer_rag_query`)
- Assembles token-budgeted `<sources>` blocks (`build_rag_context`) containing `[Source N] Document | Page | Section | Type` and chunk content.
- Calls the tenant's configured active chat model via `llm_gateway.invoke_with_fallback`.
- If retrieval yields no matching chunks, returns `insufficient_evidence=true` and `citations=[]` without fabricating page numbers or document references.
