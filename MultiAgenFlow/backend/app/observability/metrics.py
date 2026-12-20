"""Prometheus metrics definitions for HTTP, auth, and platform health."""

from __future__ import annotations

from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

HTTP_REQUESTS_TOTAL = Counter(
    "maf_http_requests_total",
    "Total HTTP requests processed",
    ["method", "path", "status_code"],
)

HTTP_REQUEST_DURATION_SECONDS = Histogram(
    "maf_http_request_duration_seconds",
    "HTTP request duration in seconds",
    ["method", "path"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
)

AUTH_EVENTS_TOTAL = Counter(
    "maf_auth_events_total",
    "Authentication and authorization events",
    ["event_type", "outcome"],
)

DOC_EXTRACTION_DURATION_SECONDS = Histogram(
    "maf_doc_extraction_duration_seconds",
    "Document extraction latency in seconds",
    ["engine", "extension"],
    buckets=(0.05, 0.25, 0.5, 1.0, 2.5, 5.0, 15.0, 30.0, 60.0, 180.0),
)

DOC_EMBEDDING_DURATION_SECONDS = Histogram(
    "maf_doc_embedding_duration_seconds",
    "Chunk embedding batch latency in seconds",
    ["provider"],
    buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 15.0),
)

DOC_CHUNKS_CREATED_TOTAL = Counter(
    "maf_doc_chunks_created_total",
    "Total structure-aware document chunks indexed",
    ["element_type"],
)

DOC_TABLES_EXTRACTED_TOTAL = Counter(
    "maf_doc_tables_extracted_total",
    "Total structured tables extracted from documents",
)

RAG_RETRIEVAL_DURATION_SECONDS = Histogram(
    "maf_rag_retrieval_duration_seconds",
    "Hybrid RAG retrieval and reranking duration in seconds",
    ["mode"],
    buckets=(0.005, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5),
)


def render_prometheus_metrics() -> tuple[bytes, str]:
    return generate_latest(), CONTENT_TYPE_LATEST
