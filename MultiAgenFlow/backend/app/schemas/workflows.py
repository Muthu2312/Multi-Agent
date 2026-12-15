"""Pydantic schemas for Phase 4 Workflows, Graph Validation, Versioning, and Executions."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

WorkflowNodeType = Literal[
    "start",
    "end",
    "agent",
    "supervisor",
    "llm",
    "mcp_tool",
    "api_request",
    "file_input",
    "document_parser",
    "knowledge_retrieval",
    "conditional_branch",
    "router",
    "parallel_execution",
    "merge",
    "loop",
    "human_approval",
    "guardrail",
    "code_execution",
    "data_transformation",
    "retry",
    "error_handler",
]


class WorkflowNodeInput(BaseModel):
    node_key: str = Field(min_length=1, max_length=120)
    node_type: WorkflowNodeType
    label: str = Field(min_length=1, max_length=200)
    position_x: float = 0.0
    position_y: float = 0.0
    config_json: dict[str, Any] = Field(default_factory=dict)
    input_mapping_json: dict[str, Any] = Field(default_factory=dict)
    output_mapping_json: dict[str, Any] = Field(default_factory=dict)


class WorkflowEdgeInput(BaseModel):
    edge_key: str = Field(min_length=1, max_length=120)
    source_node_key: str = Field(min_length=1, max_length=120)
    target_node_key: str = Field(min_length=1, max_length=120)
    source_handle: str | None = None
    target_handle: str | None = None
    condition_expr: str | None = None
    input_mapping_json: dict[str, Any] = Field(default_factory=dict)
    label: str = ""


class WorkflowGraphPayload(BaseModel):
    max_iterations: int = Field(default=25, ge=1, le=200)
    timeout_seconds: int = Field(default=300, ge=5, le=3600)
    cycle_policy: Literal["disallow", "allow_bounded"] = "disallow"
    input_schema_json: dict[str, Any] = Field(default_factory=dict)
    output_schema_json: dict[str, Any] = Field(default_factory=dict)
    graph_metadata_json: dict[str, Any] = Field(default_factory=dict)
    nodes: list[WorkflowNodeInput] = Field(default_factory=list)
    edges: list[WorkflowEdgeInput] = Field(default_factory=list)


class WorkflowCreateRequest(BaseModel):
    workspace_id: str
    project_id: str
    name: str = Field(min_length=2, max_length=200)
    slug: str = Field(min_length=2, max_length=120, pattern=r"^[a-z0-9-]+$")
    description: str = ""
    graph: WorkflowGraphPayload = Field(default_factory=WorkflowGraphPayload)


class WorkflowUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    description: str | None = None
    create_new_version: bool = False
    graph: WorkflowGraphPayload | None = None


class WorkflowRollbackRequest(BaseModel):
    version_number: int = Field(ge=1)


class WorkflowNodeResponse(WorkflowNodeInput):
    id: str


class WorkflowEdgeResponse(WorkflowEdgeInput):
    id: str


class WorkflowVersionResponse(BaseModel):
    id: str
    workflow_id: str
    version_number: int
    status: str
    max_iterations: int
    timeout_seconds: int
    cycle_policy: str
    input_schema_json: dict[str, Any]
    output_schema_json: dict[str, Any]
    graph_metadata_json: dict[str, Any]
    nodes: list[WorkflowNodeResponse]
    edges: list[WorkflowEdgeResponse]
    published_at: datetime | None
    created_at: datetime


class WorkflowResponse(BaseModel):
    id: str
    tenant_id: str
    workspace_id: str
    project_id: str
    name: str
    slug: str
    description: str
    status: str
    current_version: int
    published_version: int | None
    active_version: WorkflowVersionResponse | None = None
    created_at: datetime
    updated_at: datetime


class WorkflowValidationIssue(BaseModel):
    severity: Literal["error", "warning"]
    code: str
    message: str
    node_key: str | None = None
    edge_key: str | None = None


class WorkflowValidationResponse(BaseModel):
    valid: bool
    issues: list[WorkflowValidationIssue] = Field(default_factory=list)


class ExecuteWorkflowRequest(BaseModel):
    input_payload: dict[str, Any] = Field(default_factory=dict)
    version_number: int | None = None
    execute_async: bool = False


class ExecutionApprovalRequest(BaseModel):
    approved: bool
    comment: str = ""


class ExecutionStepResponse(BaseModel):
    id: str
    node_key: str
    node_type: str
    agent_id: str | None
    status: str
    iteration: int
    input_payload_json: dict[str, Any]
    output_payload_json: dict[str, Any]
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    estimated_cost_usd: float
    duration_ms: int
    error_message: str | None
    started_at: datetime
    completed_at: datetime | None


class ExecutionEventResponse(BaseModel):
    id: str
    event_type: str
    node_key: str | None
    message: str
    payload_json: dict[str, Any]
    created_at: datetime


class ExecutionCheckpointResponse(BaseModel):
    id: str
    step_index: int
    node_key: str
    state_snapshot_json: dict[str, Any]
    created_at: datetime


class ExecutionResponse(BaseModel):
    id: str
    tenant_id: str
    workspace_id: str
    project_id: str
    workflow_id: str
    workflow_version_id: str
    correlation_id: str
    status: str
    input_payload_json: dict[str, Any]
    output_payload_json: dict[str, Any]
    state_json: dict[str, Any]
    total_tokens: int
    estimated_cost_usd: float
    duration_ms: int
    error_message: str | None
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime
    steps: list[ExecutionStepResponse] = Field(default_factory=list)
    events: list[ExecutionEventResponse] = Field(default_factory=list)
    checkpoints: list[ExecutionCheckpointResponse] = Field(default_factory=list)
