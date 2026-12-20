"""Pydantic schemas for Phase 2 Core Platform (Workspaces, Projects, Users, Files, RAG, Metrics)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, EmailStr, Field


class TenantSummaryResponse(BaseModel):
    id: str
    name: str
    slug: str
    status: str
    plan_tier: str
    quotas_json: dict[str, Any]
    created_at: datetime


class WorkspaceCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    slug: str = Field(min_length=2, max_length=120, pattern=r"^[a-z0-9-]+$")
    description: str = Field(default="", max_length=2000)


class WorkspaceUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    status: str | None = Field(default=None, pattern=r"^(active|archived)$")


class WorkspaceResponse(BaseModel):
    id: str
    tenant_id: str
    name: str
    slug: str
    description: str
    status: str
    project_count: int = 0
    created_at: datetime
    updated_at: datetime


class ProjectCreateRequest(BaseModel):
    workspace_id: str
    name: str = Field(min_length=2, max_length=200)
    slug: str = Field(min_length=2, max_length=120, pattern=r"^[a-z0-9-]+$")
    description: str = Field(default="", max_length=2000)
    settings_json: dict[str, Any] = Field(default_factory=dict)


class ProjectUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    settings_json: dict[str, Any] | None = None
    status: str | None = Field(default=None, pattern=r"^(active|archived)$")


class ProjectResponse(BaseModel):
    id: str
    tenant_id: str
    workspace_id: str
    name: str
    slug: str
    description: str
    settings_json: dict[str, Any]
    status: str
    created_at: datetime
    updated_at: datetime


class TenantUserCreateRequest(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=2, max_length=200)
    password: str = Field(min_length=10, max_length=128)
    role_name: str = Field(default="developer")
    scope_type: str = Field(default="tenant", pattern=r"^(tenant|workspace|project)$")
    scope_id: str | None = None


class AssignRoleRequest(BaseModel):
    role_name: str
    scope_type: str = Field(default="tenant", pattern=r"^(tenant|workspace|project)$")
    scope_id: str | None = None


class TenantUserResponse(BaseModel):
    id: str
    tenant_id: str
    email: str
    full_name: str
    is_active: bool
    is_superuser: bool
    roles: list[str]
    last_login_at: datetime | None
    created_at: datetime


class PresignUploadRequest(BaseModel):
    workspace_id: str
    project_id: str
    filename: str = Field(min_length=1, max_length=300)
    mime_type: str = Field(min_length=3, max_length=150)
    size_bytes: int = Field(gt=0)
    folder_path: str = Field(default="/", max_length=500)
    tags: list[str] = Field(default_factory=list)


class PresignUploadResponse(BaseModel):
    file_id: str
    upload_url: str
    storage_bucket: str
    storage_key: str
    expires_in_seconds: int


class CompleteUploadRequest(BaseModel):
    checksum_sha256: str = Field(min_length=64, max_length=64)
    chunk_size: int = Field(default=800, ge=100, le=4000)
    chunk_overlap: int = Field(default=120, ge=0, le=1000)
    process_async: bool = True


class FileVersionResponse(BaseModel):
    id: str
    version_number: int
    size_bytes: int
    checksum_sha256: str
    storage_key: str
    created_at: datetime


class FileProcessingJobResponse(BaseModel):
    id: str
    file_id: str
    status: str
    current_stage: str
    attempt_count: int
    chunk_size: int
    chunk_overlap: int
    error_message: str | None
    stage_history_json: list[dict[str, Any]]
    metrics_json: dict[str, Any] = Field(default_factory=dict)
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime


class FileResponse(BaseModel):
    id: str
    tenant_id: str
    workspace_id: str
    project_id: str
    folder_path: str
    filename: str
    original_filename: str
    mime_type: str
    file_extension: str
    size_bytes: int
    checksum_sha256: str
    storage_bucket: str
    storage_key: str
    current_version: int
    processing_status: str
    tags_json: list[str]
    metadata_json: dict[str, Any]
    created_at: datetime
    updated_at: datetime


class DocumentChunkResponse(BaseModel):
    id: str
    chunk_index: int
    content: str
    token_estimate: int
    page_number: int | None = None
    section_title: str | None = None
    heading_path_json: list[str] = Field(default_factory=list)
    element_type: str = "text"
    previous_chunk_id: str | None = None
    next_chunk_id: str | None = None
    metadata_json: dict[str, Any]


class DocumentResponse(BaseModel):
    id: str
    tenant_id: str
    workspace_id: str
    project_id: str
    file_id: str | None
    title: str
    doc_type: str
    status: str
    word_count: int
    chunk_count: int
    extraction_engine: str | None = None
    model_version: str | None = None
    total_pages: int = 0
    total_elements: int = 0
    table_count: int = 0
    processing_duration_ms: int = 0
    artifact_key: str | None = None
    extracted_metadata_json: dict[str, Any]
    created_at: datetime
    updated_at: datetime


class DocumentStatusResponse(BaseModel):
    document_id: str
    file_id: str | None = None
    filename: str
    status: str
    processing_status: str
    current_stage: str
    attempt_count: int = 0
    extraction_engine: str | None = None
    model_version: str | None = None
    total_pages: int = 0
    total_elements: int = 0
    table_count: int = 0
    chunk_count: int = 0
    error_message: str | None = None
    stage_history_json: list[dict[str, Any]] = Field(default_factory=list)
    metrics_json: dict[str, Any] = Field(default_factory=dict)
    updated_at: datetime


class DocumentExtractionResponse(BaseModel):
    document_id: str
    title: str
    doc_type: str
    extraction_engine: str | None = None
    model_version: str | None = None
    total_pages: int = 0
    total_elements: int = 0
    table_count: int = 0
    processing_duration_ms: int = 0
    artifact_key: str | None = None
    markdown: str = ""
    doclang_xml: str | None = None
    elements: list[dict[str, Any]] = Field(default_factory=list)
    tables: list[dict[str, Any]] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class KnowledgeBaseCreateRequest(BaseModel):
    workspace_id: str
    project_id: str
    name: str = Field(min_length=2, max_length=200)
    description: str = Field(default="", max_length=2000)
    embedding_provider: str = Field(default="local-hash-384")
    chunk_strategy: str = Field(default="recursive")
    chunk_size: int = Field(default=800, ge=100, le=4000)
    chunk_overlap: int = Field(default=120, ge=0, le=1000)
    top_k: int = Field(default=5, ge=1, le=50)
    similarity_threshold: float = Field(default=0.05, ge=0.0, le=1.0)
    rerank_enabled: bool = True


class KnowledgeBaseUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    description: str | None = None
    top_k: int | None = Field(default=None, ge=1, le=50)
    similarity_threshold: float | None = Field(default=None, ge=0.0, le=1.0)
    rerank_enabled: bool | None = None


class KnowledgeBaseResponse(BaseModel):
    id: str
    tenant_id: str
    workspace_id: str
    project_id: str
    name: str
    description: str
    embedding_provider: str
    chunk_strategy: str
    chunk_size: int
    chunk_overlap: int
    top_k: int
    similarity_threshold: float
    rerank_enabled: bool
    status: str
    document_count: int = 0
    document_ids: list[str] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class AttachDocumentsRequest(BaseModel):
    document_ids: list[str] = Field(min_length=1)


class KnowledgeQueryRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    top_k: int | None = Field(default=None, ge=1, le=50)
    similarity_threshold: float | None = Field(default=None, ge=0.0, le=1.0)
    rerank: bool | None = None
    document_ids: list[str] | None = None
    element_types: list[str] | None = None
    page_numbers: list[int] | None = None
    use_hybrid_rrf: bool = True


class RetrievedChunkCitation(BaseModel):
    chunk_id: str
    document_id: str
    document_title: str
    file_id: str | None
    chunk_index: int
    content: str
    page_number: int | None = None
    section_title: str | None = None
    heading_path: list[str] = Field(default_factory=list)
    element_type: str = "text"
    vector_score: float
    lexical_score: float
    rrf_score: float = 0.0
    rerank_score: float = 0.0
    combined_score: float
    metadata_json: dict[str, Any]


class KnowledgeQueryResponse(BaseModel):
    knowledge_base_id: str
    query: str
    results: list[RetrievedChunkCitation]
    retrieval_latency_ms: int = 0
    rerank_latency_ms: int = 0


class RAGQueryRequest(BaseModel):
    query: str = Field(min_length=1, max_length=4000)
    project_id: str
    knowledge_base_id: str | None = None
    document_ids: list[str] | None = None
    element_types: list[str] | None = None
    page_numbers: list[int] | None = None
    top_k: int = Field(default=5, ge=1, le=30)
    similarity_threshold: float = Field(default=0.0, ge=0.0, le=1.0)
    rerank: bool | None = None
    model_id: str | None = None
    max_context_tokens: int = Field(default=3000, ge=300, le=16000)


class RAGQueryResponse(BaseModel):
    query: str
    answer: str
    grounded: bool
    insufficient_evidence: bool
    model_used: str | None = None
    provider_used: str | None = None
    citations: list[RetrievedChunkCitation]
    retrieval_latency_ms: int = 0
    rerank_latency_ms: int = 0
    generation_latency_ms: int = 0
    total_tokens: int = 0


class RAGRetrieveResponse(BaseModel):
    query: str
    citations: list[RetrievedChunkCitation]
    retrieval_latency_ms: int = 0
    rerank_latency_ms: int = 0


class DashboardMetricsResponse(BaseModel):
    workspaces_count: int
    projects_count: int
    files_count: int
    file_storage_bytes: int
    documents_count: int
    ready_documents_count: int
    knowledge_bases_count: int
    users_count: int
    agents_count: int = 0
    active_workflows_count: int = 0
    total_executions_count: int = 0
    successful_executions_count: int = 0
    failed_executions_count: int = 0
