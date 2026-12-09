"""Pydantic schemas for Phase 3 Model Providers and Agent Management."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

ProviderType = Literal[
    "openai",
    "anthropic",
    "google_gemini",
    "azure_openai",
    "ollama",
    "vllm",
    "openai_compatible",
]

AgentType = Literal[
    "supervisor",
    "research",
    "document_analysis",
    "data_extraction",
    "coding",
    "sql",
    "rag",
    "validation",
    "summarization",
    "custom",
]


class ModelConfigCreateRequest(BaseModel):
    model_name: str = Field(min_length=1, max_length=150)
    display_name: str = Field(min_length=1, max_length=200)
    model_type: Literal["chat", "embedding", "rerank"] = "chat"
    context_window: int = Field(default=128000, ge=512, le=2000000)
    max_output_tokens: int = Field(default=4096, ge=64, le=128000)
    input_cost_per_1k: float = Field(default=0.0, ge=0.0)
    output_cost_per_1k: float = Field(default=0.0, ge=0.0)
    is_default: bool = False
    settings_json: dict[str, Any] = Field(default_factory=dict)


class ModelConfigResponse(BaseModel):
    id: str
    provider_id: str
    model_name: str
    display_name: str
    model_type: str
    context_window: int
    max_output_tokens: int
    input_cost_per_1k: float
    output_cost_per_1k: float
    is_default: bool
    is_enabled: bool
    settings_json: dict[str, Any]
    created_at: datetime


class ProviderCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=150)
    provider_type: ProviderType
    base_url: str | None = Field(default=None, max_length=500)
    api_key: str = Field(default="", max_length=500)
    is_default: bool = False
    rate_limit_rpm: int = Field(default=60, ge=1, le=100000)
    settings_json: dict[str, Any] = Field(default_factory=dict)


class ProviderUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=150)
    base_url: str | None = None
    api_key: str | None = None
    is_enabled: bool | None = None
    is_default: bool | None = None
    rate_limit_rpm: int | None = Field(default=None, ge=1, le=100000)
    settings_json: dict[str, Any] | None = None


class ProviderResponse(BaseModel):
    id: str
    tenant_id: str
    name: str
    provider_type: str
    base_url: str | None
    has_api_key: bool
    key_hint: str
    is_enabled: bool
    is_default: bool
    rate_limit_rpm: int
    settings_json: dict[str, Any]
    last_health_status: str
    last_checked_at: datetime | None
    models: list[ModelConfigResponse] = Field(default_factory=list)
    created_at: datetime


class ProviderTestResponse(BaseModel):
    provider_id: str
    healthy: bool
    status: str
    detail: str
    discovered_models: list[str] = Field(default_factory=list)


class AgentVersionPayload(BaseModel):
    system_instructions: str = ""
    role_responsibilities: str = ""
    model_config_id: str | None = None
    fallback_model_config_id: str | None = None
    temperature: float = Field(default=0.2, ge=0.0, le=2.0)
    max_tokens: int = Field(default=2048, ge=16, le=128000)
    context_window: int = Field(default=128000, ge=512, le=2000000)
    memory_config_json: dict[str, Any] = Field(
        default_factory=lambda: {"type": "window", "max_messages": 12}
    )
    tool_permissions_json: list[str] = Field(default_factory=list)
    mcp_server_permissions_json: list[str] = Field(default_factory=list)
    knowledge_base_ids_json: list[str] = Field(default_factory=list)
    file_access_json: dict[str, Any] = Field(
        default_factory=lambda: {"mode": "scoped", "file_ids": []}
    )
    input_schema_json: dict[str, Any] = Field(
        default_factory=lambda: {
            "type": "object",
            "properties": {"query": {"type": "string"}},
            "required": ["query"],
        }
    )
    output_schema_json: dict[str, Any] = Field(
        default_factory=lambda: {
            "type": "object",
            "properties": {"answer": {"type": "string"}, "citations": {"type": "array"}},
        }
    )
    retry_config_json: dict[str, Any] = Field(
        default_factory=lambda: {"max_retries": 2, "backoff_seconds": 1.0}
    )
    timeout_seconds: int = Field(default=60, ge=5, le=600)
    execution_limits_json: dict[str, Any] = Field(
        default_factory=lambda: {"max_iterations": 8, "max_cost_usd": 1.0}
    )
    guardrails_config_json: dict[str, Any] = Field(
        default_factory=lambda: {
            "prompt_injection_check": True,
            "pii_redaction": True,
            "untrusted_data_isolation": True,
        }
    )
    human_approval_required: bool = False
    ui_graph_json: dict[str, Any] = Field(default_factory=dict)


class AgentCreateRequest(BaseModel):
    workspace_id: str
    project_id: str
    name: str = Field(min_length=2, max_length=200)
    slug: str = Field(min_length=2, max_length=120, pattern=r"^[a-z0-9-]+$")
    description: str = ""
    agent_type: AgentType = "custom"
    config: AgentVersionPayload = Field(default_factory=AgentVersionPayload)


class AgentUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    description: str | None = None
    agent_type: AgentType | None = None
    create_new_version: bool = False
    config: AgentVersionPayload | None = None


class AgentVersionResponse(BaseModel):
    id: str
    agent_id: str
    version_number: int
    status: str
    system_instructions: str
    role_responsibilities: str
    model_config_id: str | None
    fallback_model_config_id: str | None
    temperature: float
    max_tokens: int
    context_window: int
    memory_config_json: dict[str, Any]
    tool_permissions_json: list[str]
    mcp_server_permissions_json: list[str]
    knowledge_base_ids_json: list[str]
    file_access_json: dict[str, Any]
    input_schema_json: dict[str, Any]
    output_schema_json: dict[str, Any]
    retry_config_json: dict[str, Any]
    timeout_seconds: int
    execution_limits_json: dict[str, Any]
    guardrails_config_json: dict[str, Any]
    human_approval_required: bool
    ui_graph_json: dict[str, Any]
    published_at: datetime | None
    created_at: datetime


class AgentResponse(BaseModel):
    id: str
    tenant_id: str
    workspace_id: str
    project_id: str
    name: str
    slug: str
    description: str
    agent_type: str
    status: str
    current_version: int
    published_version: int | None
    active_config: AgentVersionResponse | None = None
    created_at: datetime
    updated_at: datetime


class AgentCloneRequest(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    slug: str = Field(min_length=2, max_length=120, pattern=r"^[a-z0-9-]+$")


class AgentTestRequest(BaseModel):
    input_payload: dict[str, Any] = Field(default_factory=dict)
    version_number: int | None = None


class AgentTestRunResponse(BaseModel):
    id: str
    agent_id: str
    agent_version_id: str
    correlation_id: str
    status: str
    input_payload_json: dict[str, Any]
    output_payload_json: dict[str, Any]
    context_summary_json: dict[str, Any]
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    estimated_cost_usd: float
    latency_ms: int
    error_message: str | None
    logs_json: list[dict[str, Any]]
    started_at: datetime
    completed_at: datetime | None
