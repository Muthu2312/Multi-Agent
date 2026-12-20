# Document Intelligence & Grounded RAG API Reference

All endpoints require Bearer JWT authentication (`Authorization: Bearer <token>`) and enforce tenant + project RBAC.

## Document Endpoints (`/api/v1/documents`)

- **`POST /api/v1/documents/upload`** (`file:write`)
  - Multipart upload (`workspace_id`, `project_id`, `folder_path`, `tags_json`, `process_async`, `file`). Queues Granite Docling V2 extraction + chunking + embedding without blocking.
- **`GET /api/v1/documents/{document_id}`** (`kb:read`)
  - Returns normalized document summary (`extraction_engine`, `model_version`, `total_pages`, `total_elements`, `table_count`, `chunk_count`, `artifact_key`).
- **`GET /api/v1/documents/{document_id}/status`** (`kb:read`)
  - Returns `status`, `processing_status`, `current_stage`, `attempt_count`, `stage_history_json`, `metrics_json`, and sanitized `error_message`.
- **`GET /api/v1/documents/{document_id}/extraction?include_doclang=false`** (`kb:read`)
  - Returns extracted `markdown`, structured `elements`, extracted `tables`, `metadata`, and optional `doclang_xml`.
- **`GET /api/v1/documents/{document_id}/chunks?limit=100&offset=0&element_type=&page_number=`** (`kb:read`)
  - Returns paginated structure-aware chunks with `X-Total-Count` response header.
- **`POST /api/v1/documents/{document_id}/reprocess?process_async=true`** (`file:write`)
  - Re-runs extraction and re-indexes chunks/embeddings while preserving `KnowledgeBaseDocument` links.
- **`DELETE /api/v1/documents/{document_id}`** (`file:write`)
  - Deletes document, chunks, embeddings, and stored Docling artifacts.

## Grounded RAG Endpoints (`/api/v1/rag`)

- **`POST /api/v1/rag/retrieve`** (`kb:read`)
  ```json
  {
    "query": "What is the GPU server price?",
    "project_id": "<project-uuid>",
    "knowledge_base_id": "<optional-kb-uuid>",
    "element_types": ["table"],
    "page_numbers": [3],
    "top_k": 5,
    "rerank": true
  }
  ```
- **`POST /api/v1/rag/query`** (`kb:read`)
  - Same request body (plus optional `model_id` and `max_context_tokens`). Returns `answer`, `grounded`, `insufficient_evidence`, `citations`, `retrieval_latency_ms`, `rerank_latency_ms`, `generation_latency_ms`, and `total_tokens`.

## MCP Document Intelligence Tools

Available via the centralized MCP Gateway (`/api/v1/tools/builtin/{tool_name}/test` and agent execution):
- `get_document_status`, `get_extracted_content`, `get_document_chunks`, `search_documents`, `query_documents`, `reprocess_document`.
