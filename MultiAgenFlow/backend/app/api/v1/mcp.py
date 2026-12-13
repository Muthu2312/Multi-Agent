"""MCP Servers, MCP Tools, Built-in Tool Registry, and Tool Execution Audit endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db_session
from app.core.exceptions import ConflictError, NotFoundError
from app.mcp.gateway import (
    discover_server_tools,
    invoke_tool_through_gateway,
    validate_mcp_server_target,
)
from app.models.identity import AuditLog, Project
from app.models.mcp import MCPServer, MCPTool, ToolExecution
from app.schemas.mcp import (
    BuiltinToolResponse,
    InvokeToolRequest,
    MCPServerCreateRequest,
    MCPServerResponse,
    MCPServerTestResponse,
    MCPServerUpdateRequest,
    MCPToolResponse,
    MCPToolUpdateRequest,
    ToolExecutionResponse,
)
from app.security.dependencies import CurrentUser, require_permissions
from app.security.secrets import encrypt_secret, mask_secret
from app.tools.builtin import BUILTIN_TOOLS_CATALOG

router = APIRouter(tags=["MCP & Tools"])


def _to_tool_resp(t: MCPTool) -> MCPToolResponse:
    return MCPToolResponse(
        id=t.id,
        mcp_server_id=t.mcp_server_id,
        name=t.name,
        description=t.description,
        input_schema_json=dict(t.input_schema_json or {}),
        is_enabled=t.is_enabled,
        requires_approval=t.requires_approval,
        timeout_seconds=t.timeout_seconds,
        max_retries=t.max_retries,
        created_at=t.created_at,
    )


def _to_server_resp(s: MCPServer, tools: list[MCPTool]) -> MCPServerResponse:
    return MCPServerResponse(
        id=s.id,
        tenant_id=s.tenant_id,
        workspace_id=s.workspace_id,
        project_id=s.project_id,
        name=s.name,
        slug=s.slug,
        description=s.description,
        transport=s.transport,
        server_url=s.server_url,
        stdio_command=s.stdio_command,
        stdio_args_json=list(s.stdio_args_json or []),
        auth_type=s.auth_type,
        has_credentials=bool(s.encrypted_credentials),
        credential_hint=s.credential_hint,
        allowlisted=s.allowlisted,
        network_policy_json=dict(s.network_policy_json or {}),
        timeout_seconds=s.timeout_seconds,
        max_retries=s.max_retries,
        requires_approval=s.requires_approval,
        is_enabled=s.is_enabled,
        health_status=s.health_status,
        last_checked_at=s.last_checked_at,
        tools=[_to_tool_resp(t) for t in tools],
        created_at=s.created_at,
    )


def _to_tool_exec_resp(r: ToolExecution) -> ToolExecutionResponse:
    return ToolExecutionResponse(
        id=r.id,
        tenant_id=r.tenant_id,
        project_id=r.project_id,
        execution_id=r.execution_id,
        agent_id=r.agent_id,
        mcp_server_id=r.mcp_server_id,
        mcp_tool_id=r.mcp_tool_id,
        tool_name=r.tool_name,
        source_type=r.source_type,
        correlation_id=r.correlation_id,
        status=r.status,
        input_arguments_json=dict(r.input_arguments_json or {}),
        output_payload_json=dict(r.output_payload_json or {}),
        error_message=r.error_message,
        duration_ms=r.duration_ms,
        created_at=r.created_at,
    )


@router.get("/mcp-servers", response_model=list[MCPServerResponse])
async def list_mcp_servers(
    project_id: str | None = Query(default=None),
    current_user: CurrentUser = Depends(require_permissions("mcp:read")),
    session: AsyncSession = Depends(get_db_session),
) -> list[MCPServerResponse]:
    stmt = select(MCPServer).where(MCPServer.tenant_id == current_user.tenant_id)
    if project_id:
        stmt = stmt.where(MCPServer.project_id == project_id)
    servers = (await session.execute(stmt.order_by(MCPServer.created_at.desc()))).scalars().all()
    tools = (
        await session.execute(select(MCPTool).where(MCPTool.tenant_id == current_user.tenant_id))
    ).scalars().all()
    by_server: dict[str, list[MCPTool]] = {}
    for t in tools:
        by_server.setdefault(t.mcp_server_id, []).append(t)
    return [_to_server_resp(s, by_server.get(s.id, [])) for s in servers]


@router.post("/mcp-servers", response_model=MCPServerResponse, status_code=status.HTTP_201_CREATED)
async def create_mcp_server(
    payload: MCPServerCreateRequest,
    current_user: CurrentUser = Depends(require_permissions("mcp:write")),
    session: AsyncSession = Depends(get_db_session),
) -> MCPServerResponse:
    proj = (
        await session.execute(
            select(Project).where(
                Project.id == payload.project_id,
                Project.workspace_id == payload.workspace_id,
                Project.tenant_id == current_user.tenant_id,
            )
        )
    ).scalar_one_or_none()
    if proj is None:
        raise NotFoundError("Project", payload.project_id)

    dup = (
        await session.execute(
            select(MCPServer).where(
                MCPServer.project_id == proj.id, MCPServer.slug == payload.slug
            )
        )
    ).scalar_one_or_none()
    if dup is not None:
        raise ConflictError(f"MCP Server slug '{payload.slug}' already exists in this project.")

    validate_mcp_server_target(
        transport=payload.transport,
        server_url=payload.server_url,
        stdio_command=payload.stdio_command,
    )

    srv = MCPServer(
        tenant_id=current_user.tenant_id,
        workspace_id=payload.workspace_id,
        project_id=payload.project_id,
        name=payload.name,
        slug=payload.slug,
        description=payload.description,
        transport=payload.transport,
        server_url=payload.server_url,
        stdio_command=payload.stdio_command,
        stdio_args_json=payload.stdio_args_json,
        auth_type=payload.auth_type,
        encrypted_credentials=(
            encrypt_secret(payload.credentials_secret) if payload.credentials_secret else ""
        ),
        credential_hint=(
            mask_secret(payload.credentials_secret) if payload.credentials_secret else ""
        ),
        allowlisted=payload.allowlisted,
        network_policy_json=payload.network_policy_json,
        timeout_seconds=payload.timeout_seconds,
        max_retries=payload.max_retries,
        requires_approval=payload.requires_approval,
    )
    session.add(srv)
    await session.flush()
    session.add(
        AuditLog(
            tenant_id=current_user.tenant_id,
            actor_user_id=current_user.user_id,
            action="mcp_server.create",
            resource_type="mcp_server",
            resource_id=srv.id,
            details_json={"slug": srv.slug, "transport": srv.transport},
        )
    )
    await session.commit()
    await session.refresh(srv)
    return _to_server_resp(srv, [])


@router.patch("/mcp-servers/{server_id}", response_model=MCPServerResponse)
async def update_mcp_server(
    server_id: str,
    payload: MCPServerUpdateRequest,
    current_user: CurrentUser = Depends(require_permissions("mcp:write")),
    session: AsyncSession = Depends(get_db_session),
) -> MCPServerResponse:
    srv = (
        await session.execute(
            select(MCPServer).where(
                MCPServer.id == server_id, MCPServer.tenant_id == current_user.tenant_id
            )
        )
    ).scalar_one_or_none()
    if srv is None:
        raise NotFoundError("MCPServer", server_id)

    if payload.name is not None:
        srv.name = payload.name
    if payload.description is not None:
        srv.description = payload.description
    if payload.server_url is not None:
        validate_mcp_server_target(
            transport=srv.transport, server_url=payload.server_url, stdio_command=srv.stdio_command
        )
        srv.server_url = payload.server_url
    if payload.credentials_secret is not None:
        srv.encrypted_credentials = encrypt_secret(payload.credentials_secret)
        srv.credential_hint = mask_secret(payload.credentials_secret)
    if payload.allowlisted is not None:
        srv.allowlisted = payload.allowlisted
    if payload.timeout_seconds is not None:
        srv.timeout_seconds = payload.timeout_seconds
    if payload.max_retries is not None:
        srv.max_retries = payload.max_retries
    if payload.requires_approval is not None:
        srv.requires_approval = payload.requires_approval
    if payload.is_enabled is not None:
        srv.is_enabled = payload.is_enabled

    await session.commit()
    await session.refresh(srv)
    tools = (
        await session.execute(select(MCPTool).where(MCPTool.mcp_server_id == srv.id))
    ).scalars().all()
    return _to_server_resp(srv, list(tools))


@router.post("/mcp-servers/{server_id}/discover", response_model=MCPServerTestResponse)
@router.post("/mcp-servers/{server_id}/test", response_model=MCPServerTestResponse)
async def discover_and_test_mcp_server(
    server_id: str,
    current_user: CurrentUser = Depends(require_permissions("mcp:read")),
    session: AsyncSession = Depends(get_db_session),
) -> MCPServerTestResponse:
    srv = (
        await session.execute(
            select(MCPServer).where(
                MCPServer.id == server_id, MCPServer.tenant_id == current_user.tenant_id
            )
        )
    ).scalar_one_or_none()
    if srv is None:
        raise NotFoundError("MCPServer", server_id)

    ok, detail, tools = await discover_server_tools(session, srv)
    return MCPServerTestResponse(
        server_id=srv.id,
        healthy=ok,
        health_status=srv.health_status,
        detail=detail,
        discovered_tools_count=len(tools),
    )


@router.delete("/mcp-servers/{server_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_mcp_server(
    server_id: str,
    current_user: CurrentUser = Depends(require_permissions("mcp:write")),
    session: AsyncSession = Depends(get_db_session),
) -> Response:
    srv = (
        await session.execute(
            select(MCPServer).where(
                MCPServer.id == server_id, MCPServer.tenant_id == current_user.tenant_id
            )
        )
    ).scalar_one_or_none()
    if srv is None:
        raise NotFoundError("MCPServer", server_id)
    await session.delete(srv)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/mcp-tools", response_model=list[MCPToolResponse])
async def list_mcp_tools(
    server_id: str | None = Query(default=None),
    current_user: CurrentUser = Depends(require_permissions("mcp:read")),
    session: AsyncSession = Depends(get_db_session),
) -> list[MCPToolResponse]:
    stmt = select(MCPTool).where(MCPTool.tenant_id == current_user.tenant_id)
    if server_id:
        stmt = stmt.where(MCPTool.mcp_server_id == server_id)
    rows = (await session.execute(stmt.order_by(MCPTool.name.asc()))).scalars().all()
    return [_to_tool_resp(r) for r in rows]


@router.patch("/mcp-tools/{tool_id}", response_model=MCPToolResponse)
async def update_mcp_tool(
    tool_id: str,
    payload: MCPToolUpdateRequest,
    current_user: CurrentUser = Depends(require_permissions("mcp:write")),
    session: AsyncSession = Depends(get_db_session),
) -> MCPToolResponse:
    tool = (
        await session.execute(
            select(MCPTool).where(
                MCPTool.id == tool_id, MCPTool.tenant_id == current_user.tenant_id
            )
        )
    ).scalar_one_or_none()
    if tool is None:
        raise NotFoundError("MCPTool", tool_id)
    if payload.is_enabled is not None:
        tool.is_enabled = payload.is_enabled
    if payload.requires_approval is not None:
        tool.requires_approval = payload.requires_approval
    if payload.timeout_seconds is not None:
        tool.timeout_seconds = payload.timeout_seconds
    if payload.max_retries is not None:
        tool.max_retries = payload.max_retries
    await session.commit()
    await session.refresh(tool)
    return _to_tool_resp(tool)


@router.post("/mcp-tools/{tool_id}/test", response_model=ToolExecutionResponse)
async def test_mcp_tool(
    tool_id: str,
    payload: InvokeToolRequest,
    current_user: CurrentUser = Depends(require_permissions("mcp:read")),
    session: AsyncSession = Depends(get_db_session),
) -> ToolExecutionResponse:
    row = (
        await session.execute(
            select(MCPTool, MCPServer)
            .join(MCPServer, MCPTool.mcp_server_id == MCPServer.id)
            .where(MCPTool.id == tool_id, MCPServer.tenant_id == current_user.tenant_id)
        )
    ).first()
    if row is None:
        raise NotFoundError("MCPTool", tool_id)
    tool, srv = row

    rec = await invoke_tool_through_gateway(
        session,
        tenant_id=current_user.tenant_id,
        workspace_id=srv.workspace_id,
        project_id=srv.project_id,
        tool_name=tool.name,
        arguments=payload.arguments,
        user_id=current_user.user_id,
        agent_id=payload.agent_id,
        execution_id=payload.execution_id,
        mcp_tool_id=tool.id,
        approval_granted=payload.approval_granted,
    )
    return _to_tool_exec_resp(rec)


@router.get("/tools/builtin", response_model=list[BuiltinToolResponse])
async def list_builtin_tools(
    _current_user: CurrentUser = Depends(require_permissions("mcp:read")),
) -> list[BuiltinToolResponse]:
    return [BuiltinToolResponse(**item) for item in BUILTIN_TOOLS_CATALOG]


@router.post("/tools/builtin/{tool_name}/test", response_model=ToolExecutionResponse)
async def test_builtin_tool(
    tool_name: str,
    payload: InvokeToolRequest,
    workspace_id: str = Query(...),
    project_id: str = Query(...),
    current_user: CurrentUser = Depends(require_permissions("mcp:read")),
    session: AsyncSession = Depends(get_db_session),
) -> ToolExecutionResponse:
    rec = await invoke_tool_through_gateway(
        session,
        tenant_id=current_user.tenant_id,
        workspace_id=workspace_id,
        project_id=project_id,
        tool_name=tool_name,
        arguments=payload.arguments,
        user_id=current_user.user_id,
        agent_id=payload.agent_id,
        execution_id=payload.execution_id,
        approval_granted=True,
    )
    return _to_tool_exec_resp(rec)


@router.get("/tool-executions", response_model=list[ToolExecutionResponse])
async def list_tool_executions(
    project_id: str | None = Query(default=None),
    current_user: CurrentUser = Depends(require_permissions("mcp:read")),
    session: AsyncSession = Depends(get_db_session),
) -> list[ToolExecutionResponse]:
    stmt = select(ToolExecution).where(ToolExecution.tenant_id == current_user.tenant_id)
    if project_id:
        stmt = stmt.where(ToolExecution.project_id == project_id)
    rows = (
        await session.execute(stmt.order_by(ToolExecution.created_at.desc()).limit(50))
    ).scalars().all()
    return [_to_tool_exec_resp(r) for r in rows]
