"""Pydantic schemas for Phase 5 Replay and Phase 6 MCP Gateway & Tool Registry."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

MCPTransport = Literal["streamable_http", "sse", "stdio"]
MCPAuthType = Literal["none", "bearer", "api_key", "custom_headers"]


class MCPServerCreateRequest(BaseModel):
    workspace_id: str
    project_id: str
    name: str = Field(min_length=2, max_length=200)
    slug: str = Field(min_length=2, max_length=120, pattern=r"^[a-z0-9-]+$")
    description: str = ""
    transport: MCPTransport = "streamable_http"
    server_url: str | None = Field(default=None, max_length=500)
    stdio_command: str | None = Field(default=None, max_length=200)
    stdio_args_json: list[str] = Field(default_factory=list)
    auth_type: MCPAuthType = "none"
    credentials_secret: str = Field(default="", max_length=2000)
    allowlisted: bool = True
    network_policy_json: dict[str, Any] = Field(default_factory=dict)
    timeout_seconds: int = Field(default=30, ge=1, le=300)
    max_retries: int = Field(default=1, ge=0, le=5)
    requires_approval: bool = False


class MCPServerUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    description: str | None = None
    server_url: str | None = None
    credentials_secret: str | None = None
    allowlisted: bool | None = None
    timeout_seconds: int | None = Field(default=None, ge=1, le=300)
    max_retries: int | None = Field(default=None, ge=0, le=5)
    requires_approval: bool | None = None
    is_enabled: bool | None = None


class MCPToolResponse(BaseModel):
    id: str
    mcp_server_id: str
    name: str
    description: str
    input_schema_json: dict[str, Any]
    is_enabled: bool
    requires_approval: bool
    timeout_seconds: int
    max_retries: int
    created_at: datetime


class MCPToolUpdateRequest(BaseModel):
    is_enabled: bool | None = None
    requires_approval: bool | None = None
    timeout_seconds: int | None = Field(default=None, ge=1, le=300)
    max_retries: int | None = Field(default=None, ge=0, le=5)


class MCPServerResponse(BaseModel):
    id: str
    tenant_id: str
    workspace_id: str
    project_id: str
    name: str
    slug: str
    description: str
    transport: str
    server_url: str | None
    stdio_command: str | None
    stdio_args_json: list[str]
    auth_type: str
    has_credentials: bool
    credential_hint: str
    allowlisted: bool
    network_policy_json: dict[str, Any]
    timeout_seconds: int
    max_retries: int
    requires_approval: bool
    is_enabled: bool
    health_status: str
    last_checked_at: datetime | None
    tools: list[MCPToolResponse] = Field(default_factory=list)
    created_at: datetime


class MCPServerTestResponse(BaseModel):
    server_id: str
    healthy: bool
    health_status: str
    detail: str
    discovered_tools_count: int = 0


class InvokeToolRequest(BaseModel):
    arguments: dict[str, Any] = Field(default_factory=dict)
    approval_granted: bool = False
    agent_id: str | None = None
    execution_id: str | None = None


class ToolExecutionResponse(BaseModel):
    id: str
    tenant_id: str
    project_id: str
    execution_id: str | None
    agent_id: str | None
    mcp_server_id: str | None
    mcp_tool_id: str | None
    tool_name: str
    source_type: str
    correlation_id: str
    status: str
    input_arguments_json: dict[str, Any]
    output_payload_json: dict[str, Any]
    error_message: str | None
    duration_ms: int
    created_at: datetime


class BuiltinToolResponse(BaseModel):
    name: str
    description: str
    source_type: str = "builtin"
    input_schema_json: dict[str, Any]


class ExecutionReplayRequest(BaseModel):
    allow_side_effects: bool = False
    override_inputs: dict[str, Any] | None = None
