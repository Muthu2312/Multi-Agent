# System Architecture — Granite Docling V2 & Hybrid RAG

## Overview

MultiAgentFlow integrates **IBM Granite Docling V2** into its multi-tenant enterprise RAG & orchestration architecture while preserving clean service boundaries across Next.js 15, FastAPI, Celery + Redis, MinIO / Upstash Blob, and PostgreSQL + pgvector.

```
[Next.js 15 UI]
   │  (Files & Document Intelligence Inspector / Knowledge Bases & Grounded RAG)
   ▼
[FastAPI API Service (/api/v1)]
   ├─► Auth & RBAC (JWT, Argon2, Tenant/Project RLS)
   ├─► File & Document API (/files/*, /documents/*)
   ├─► Hybrid RAG API (/rag/retrieve, /rag/query, /knowledge-bases/*)
   └─► MCP Gateway & Tools (/mcp-servers/*, /tools/*)
   │
   ├──► [MinIO / Upstash Blob]
   │      • Raw uploaded files (v1, v2, ...)
   │      • Granite Docling V2 artifacts (extraction.json, document.doclang.xml, document.md)
   │
   ├──► [Celery Worker + Redis] (queues: ingestion, parsing, embedding, execution)
   │      └─► DoclingService (VlmPipeline / Structured Backend)
   │            └─► DocumentNormalizer (DocLang + Provenance + Tables)
   │                  └─► StructureAwareChunker
   │                        └─► EmbeddingService (384-d batched + dedup)
   │
   └──► [PostgreSQL 16 + pgvector]
          • files, file_versions, file_processing_jobs
          • documents, document_chunks (GIN FTS + page/section/element provenance)
          • embeddings (Vector(384) + HNSW cosine index)
```

## Database Responsibilities

- **PostgreSQL + pgvector** (`backend/app/models/knowledge.py`, migration `0006_granite_docling_rag`):
  - Relational identity, RBAC, upload versions, processing job stage histories/metrics, normalized document summaries, structure-aware chunks (`page_number`, `section_title`, `heading_path_json`, `element_type`, `previous_chunk_id`, `next_chunk_id`), GIN full-text index (`ix_document_chunks_fts`), and `Vector(384)` HNSW index (`ix_embeddings_hnsw_cosine`).
- **MinIO / Upstash Blob** (`backend/app/core/minio_client.py`):
  - Original uploaded binaries plus full Docling `extraction.json`, `document.doclang.xml`, and `document.md` artifacts.
- **Redis** (`backend/app/core/redis_client.py`, `backend/app/workers/celery_app.py`):
  - Celery task broker/result backend (`rediss://` Upstash or local Redis), rate limiting, and distributed file-ingestion locks (`maf:doc_lock:{file_id}`).
