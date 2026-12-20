# Document Ingestion & Normalization Pipeline

## Pipeline Stages (`backend/app/files/pipeline.py`)

1. `UPLOAD` — File uploaded via `POST /api/v1/files/upload`, `/api/v1/documents/upload`, or presigned S3 upload.
2. `VALIDATE` — Extension allowlist, size limit (`MAX_UPLOAD_SIZE_BYTES`), MIME check, OOXML ZIP bomb protection, executable signature block (`validator.py`).
3. `SECURITY_SCAN` — Signature & script-tag inspection.
4. `STORE_IN_MINIO` — Versioned binary persisted to MinIO / Upstash Blob (`tenants/{tenant_id}/projects/{project_id}/files/{file_id}/v{version}/{filename}`).
5. `EXTRACT_CONTENT` — `ExtractionService.extract_and_store` invokes `DoclingService.extract_bytes` and stores `extraction.json`, `document.doclang.xml`, and `document.md`.
6. `NORMALIZE_CONTENT` — `normalize_docling_document` walks `DoclingDocument.iterate_items()` in reading order, building `NormalizedElement` records with `page_number`, `heading_hierarchy`, `BoundingBoxData`, and `TableStructure`.
7. `CHUNK_DOCUMENT` — `StructureAwareChunker` splits into heading-, page-, formula-, code-, and table-aware chunks.
8. `GENERATE_EMBEDDINGS` — `EmbeddingService` batches unique non-empty chunks, deduplicates via SHA-256 against existing chunks on reprocess, retries `429`/5xx, and validates 384-d vectors.
9. `STORE_VECTORS` — Transactional replacement of `DocumentChunk` + `EmbeddingRecord` rows preserving existing `KnowledgeBaseDocument` links.
10. `INDEX_DOCUMENT` — Updates `Document` telemetry (`total_pages`, `total_elements`, `table_count`, `extraction_engine`, `artifact_key`).
11. `MARK_AS_READY` — Sets `FileRecord.processing_status = "ready"` and records job `metrics_json`.

## Background Processing & Safety (`backend/app/workers/tasks/ingestion.py`)

- Distributed Redis lock (`maf:doc_lock:{file_id}`) prevents concurrent duplicate indexing.
- Completed jobs return idempotently without re-execution.
- Non-retryable `AppError` (`4xx`) marks the job `failed` immediately; transient errors retry with exponential backoff up to `max_retries=2`.
- `SoftTimeLimitExceeded` safely transitions both `FileProcessingJob` and `FileRecord` to `failed`.
