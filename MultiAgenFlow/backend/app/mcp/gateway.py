"""Centralized MCP Gateway with allowlisting, SSRF/stdio controls, credential isolation, and auditing."""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx
from mcp import ClientSession
from mcp.client.sse import sse_client
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.client.streamable_http import streamablehttp_client
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.exceptions import AppError, AuthorizationError, NotFoundError
from app.core.minio_client import build_object_key, put_object_bytes
from app.mcp.doc_tools import DOC_INTELLIGENCE_TOOL_NAMES, execute_doc_intelligence_mcp_tool
from app.models.knowledge import FileRecord, FileVersion
from app.models.mcp import MCPServer, MCPTool, ToolExecution
from app.observability.logging import get_correlation_id, get_logger
from app.security.secrets import decrypt_secret
from app.services.llm_gateway import validate_provider_url
from app.tools.builtin import BUILTIN_TOOLS_CATALOG, execute_builtin_tool
from app.tools.excel_export import build_excel_bytes

logger = get_logger("mcp_gateway")

ALLOWED_STDIO_EXECUTABLES = {"python", "python3", "node", "npx", "uvx"}


def _format_mcp_error(exc: BaseException) -> str:
    """Unwrap nested AnyIO/TaskGroup ExceptionGroups into readable root error messages."""
    sub = getattr(exc, "exceptions", None)
    if sub:
        parts = [_format_mcp_error(child) for child in sub]
        return "; ".join(p for p in parts if p)
    return f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__


def validate_mcp_server_target(
    *,
    transport: str,
    server_url: str | None,
    stdio_command: str | None,
) -> None:
    if transport in {"streamable_http", "sse"}:
        if not server_url:
            raise AppError(
                "MISSING_MCP_URL",
                f"server_url is required for transport '{transport}'.",
                400,
            )
        validate_provider_url(server_url)
    elif transport == "stdio":
        if not stdio_command:
            raise AppError("MISSING_STDIO_COMMAND", "stdio_command is required for stdio transport.", 400)
        exe = Path(stdio_command.strip()).name.lower()
        if exe.endswith(".exe"):
            exe = exe[:-4]
        if exe not in ALLOWED_STDIO_EXECUTABLES:
            raise AppError(
                "STDIO_COMMAND_BLOCKED",
                f"Stdio executable '{exe}' is not in the controlled allowlist: {sorted(ALLOWED_STDIO_EXECUTABLES)}",
                400,
            )


def _build_auth_headers(server: MCPServer) -> dict[str, str]:
    secret = decrypt_secret(server.encrypted_credentials)
    if not secret or server.auth_type == "none":
        return {}
    if server.auth_type == "bearer":
        return {"Authorization": f"Bearer {secret}"}
    if server.auth_type == "api_key":
        return {"X-API-Key": secret}
    if server.auth_type == "custom_headers":
        try:
            parsed = json.loads(secret)
            if isinstance(parsed, dict):
                return {str(k): str(v) for k, v in parsed.items()}
        except Exception:
            pass
    return {}


def _validate_tool_arguments(schema: dict[str, Any], arguments: dict[str, Any]) -> None:
    if not isinstance(arguments, dict):
        raise AppError("INVALID_TOOL_ARGS", "Tool arguments must be a JSON object.", 422)
    required = schema.get("required", []) if isinstance(schema, dict) else []
    missing = [req for req in required if req not in arguments]
    if missing:
        raise AppError(
            "INVALID_TOOL_ARGS",
            f"Missing required tool argument(s): {', '.join(missing)}",
            422,
        )


async def _with_mcp_session(server: MCPServer, coro_fn):
    """Open an authenticated MCP ClientSession using the official MCP SDK transport."""
    headers = _build_auth_headers(server)
    if server.transport == "streamable_http":
        url = validate_provider_url(server.server_url)
        async with streamablehttp_client(
            url, headers=headers, timeout=timedelta(seconds=server.timeout_seconds)
        ) as (read_stream, write_stream, _):
            async with ClientSession(read_stream, write_stream) as mcp_session:
                await mcp_session.initialize()
                return await coro_fn(mcp_session)
    elif server.transport == "sse":
        url = validate_provider_url(server.server_url)
        async with sse_client(
            url, headers=headers, timeout=float(server.timeout_seconds)
        ) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as mcp_session:
                await mcp_session.initialize()
                return await coro_fn(mcp_session)
    elif server.transport == "stdio":
        validate_mcp_server_target(
            transport="stdio", server_url=None, stdio_command=server.stdio_command
        )
        params = StdioServerParameters(
            command=server.stdio_command or "python",
            args=list(server.stdio_args_json or []),
        )
        async with stdio_client(params) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as mcp_session:
                await mcp_session.initialize()
                return await coro_fn(mcp_session)
    raise AppError("UNSUPPORTED_TRANSPORT", f"Unsupported MCP transport '{server.transport}'.", 400)


async def discover_server_tools(
    session: AsyncSession, server: MCPServer
) -> tuple[bool, str, list[MCPTool]]:
    """Connect to an MCP server, initialize session, list tools, and sync mcp_tools table."""
    if not server.allowlisted or not server.is_enabled:
        raise AuthorizationError("MCP server is disabled or not allowlisted.")

    try:
        async def _list(mcp_sess: ClientSession):
            return await mcp_sess.list_tools()

        result = await asyncio.wait_for(
            _with_mcp_session(server, _list),
            timeout=float(server.timeout_seconds),
        )
        remote_tools = list(getattr(result, "tools", []) or [])
        existing_rows = (
            await session.execute(select(MCPTool).where(MCPTool.mcp_server_id == server.id))
        ).scalars().all()
        by_name = {t.name: t for t in existing_rows}

        synced: list[MCPTool] = []
        for rt in remote_tools:
            tname = getattr(rt, "name", "")
            tdesc = getattr(rt, "description", "") or ""
            tschema = getattr(rt, "inputSchema", None) or {}
            if tname in by_name:
                tool_row = by_name[tname]
                tool_row.description = tdesc
                tool_row.input_schema_json = dict(tschema)
            else:
                tool_row = MCPTool(
                    mcp_server_id=server.id,
                    tenant_id=server.tenant_id,
                    name=tname,
                    description=tdesc,
                    input_schema_json=dict(tschema),
                    is_enabled=True,
                    requires_approval=server.requires_approval,
                    timeout_seconds=server.timeout_seconds,
                    max_retries=server.max_retries,
                )
                session.add(tool_row)
            synced.append(tool_row)

        server.health_status = "healthy"
        server.last_checked_at = datetime.now(timezone.utc)
        await session.commit()
        for row in synced:
            await session.refresh(row)
        return True, f"Discovered {len(synced)} MCP tool(s)", synced

    except Exception as exc:
        server.health_status = "unreachable"
        server.last_checked_at = datetime.now(timezone.utc)
        await session.commit()
        return False, f"MCP connection failed: {_format_mcp_error(exc)}", []


async def invoke_tool_through_gateway(
    session: AsyncSession,
    *,
    tenant_id: str,
    workspace_id: str,
    project_id: str,
    tool_name: str,
    arguments: dict[str, Any],
    user_id: str | None = None,
    agent_id: str | None = None,
    execution_id: str | None = None,
    mcp_tool_id: str | None = None,
    allowed_tools: list[str] | None = None,
    allowed_mcp_servers: list[str] | None = None,
    approval_granted: bool = False,
) -> ToolExecution:
    """Centralized MCP & Built-in Tool Gateway enforcing policy, schemas, retries, and auditing."""
    corr_id = get_correlation_id() or f"tool_{uuid.uuid4().hex[:12]}"
    t0 = time.perf_counter()

    # Enforce per-agent tool permission list when caller specifies one
    if allowed_tools is not None and tool_name not in allowed_tools:
        rec = ToolExecution(
            tenant_id=tenant_id,
            workspace_id=workspace_id,
            project_id=project_id,
            execution_id=execution_id,
            agent_id=agent_id,
            tool_name=tool_name,
            source_type="policy",
            correlation_id=corr_id,
            status="denied",
            input_arguments_json=arguments,
            error_message=f"Tool '{tool_name}' is not in the authorized tool allowlist.",
            executed_by_user_id=user_id,
        )
        session.add(rec)
        await session.commit()
        await session.refresh(rec)
        raise AuthorizationError(rec.error_message or "Tool denied.")

    # Check if built-in tool
    builtin_meta = next((b for b in BUILTIN_TOOLS_CATALOG if b["name"] == tool_name), None)
    if builtin_meta is not None and mcp_tool_id is None:
        try:
            _validate_tool_arguments(builtin_meta["input_schema_json"], arguments)
            if tool_name == "export_excel":
                import hashlib

                settings = get_settings()
                filename = str(arguments.get("filename") or "extracted_report.xlsx").strip()
                if not filename.lower().endswith(".xlsx"):
                    filename = f"{filename}.xlsx"
                sheet_name = str(arguments.get("sheet_name") or "Extracted Data")
                summary_text = str(arguments.get("summary_text") or "")
                xlsx_bytes, rows_written, cols = build_excel_bytes(
                    rows=arguments.get("rows", []),
                    columns=arguments.get("columns"),
                    sheet_name=sheet_name,
                    summary_text=summary_text,
                )
                file_id = str(uuid.uuid4())
                mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                storage_key = build_object_key(
                    tenant_id=tenant_id,
                    project_id=project_id,
                    file_id=file_id,
                    version=1,
                    filename=filename,
                )
                put_object_bytes(
                    bucket=settings.minio_default_bucket,
                    object_key=storage_key,
                    data=xlsx_bytes,
                    content_type=mime,
                )
                sha = hashlib.sha256(xlsx_bytes).hexdigest()
                f_rec = FileRecord(
                    id=file_id,
                    tenant_id=tenant_id,
                    workspace_id=workspace_id,
                    project_id=project_id,
                    uploaded_by_user_id=user_id,
                    folder_path=str(arguments.get("folder_path") or "/exports"),
                    filename=filename,
                    original_filename=filename,
                    mime_type=mime,
                    file_extension="xlsx",
                    size_bytes=len(xlsx_bytes),
                    checksum_sha256=sha,
                    storage_bucket=settings.minio_default_bucket,
                    storage_key=storage_key,
                    current_version=1,
                    processing_status="ready",
                    tags_json=["excel-export", "multi-agent-flow"],
                    metadata_json={"rows_written": rows_written, "columns": cols},
                )
                session.add(f_rec)
                await session.flush()
                session.add(
                    FileVersion(
                        file_id=f_rec.id,
                        tenant_id=tenant_id,
                        version_number=1,
                        size_bytes=len(xlsx_bytes),
                        checksum_sha256=sha,
                        storage_bucket=settings.minio_default_bucket,
                        storage_key=storage_key,
                        uploaded_by_user_id=user_id,
                    )
                )
                out = {
                    "file_id": f_rec.id,
                    "filename": filename,
                    "storage_key": storage_key,
                    "sheet_name": sheet_name,
                    "rows_written": rows_written,
                    "columns": cols,
                    "size_bytes": len(xlsx_bytes),
                    "download_path": f"/api/v1/files/{f_rec.id}/download",
                }
            elif tool_name in DOC_INTELLIGENCE_TOOL_NAMES:
                out = await execute_doc_intelligence_mcp_tool(
                    session,
                    tool_name=tool_name,
                    arguments=arguments,
                    tenant_id=tenant_id,
                    project_id=project_id,
                )
            else:
                out = execute_builtin_tool(tool_name, arguments)
            dur = int((time.perf_counter() - t0) * 1000)
            rec = ToolExecution(
                tenant_id=tenant_id,
                workspace_id=workspace_id,
                project_id=project_id,
                execution_id=execution_id,
                agent_id=agent_id,
                tool_name=tool_name,
                source_type="builtin",
                correlation_id=corr_id,
                status="completed",
                input_arguments_json=arguments,
                output_payload_json=out,
                duration_ms=dur,
                executed_by_user_id=user_id,
            )
            session.add(rec)
            await session.commit()
            await session.refresh(rec)
            return rec
        except Exception as exc:
            dur = int((time.perf_counter() - t0) * 1000)
            rec = ToolExecution(
                tenant_id=tenant_id,
                workspace_id=workspace_id,
                project_id=project_id,
                execution_id=execution_id,
                agent_id=agent_id,
                tool_name=tool_name,
                source_type="builtin",
                correlation_id=corr_id,
                status="failed",
                input_arguments_json=arguments,
                error_message=str(exc),
                duration_ms=dur,
                executed_by_user_id=user_id,
            )
            session.add(rec)
            await session.commit()
            await session.refresh(rec)
            raise

    # Resolve MCP tool & server in tenant/project
    if mcp_tool_id:
        row = (
            await session.execute(
                select(MCPTool, MCPServer)
                .join(MCPServer, MCPTool.mcp_server_id == MCPServer.id)
                .where(
                    MCPTool.id == mcp_tool_id,
                    MCPServer.tenant_id == tenant_id,
                    MCPServer.project_id == project_id,
                )
            )
        ).first()
    else:
        row = (
            await session.execute(
                select(MCPTool, MCPServer)
                .join(MCPServer, MCPTool.mcp_server_id == MCPServer.id)
                .where(
                    MCPTool.name == tool_name,
                    MCPServer.tenant_id == tenant_id,
                    MCPServer.project_id == project_id,
                )
            )
        ).first()

    if row is None:
        raise NotFoundError("Tool", mcp_tool_id or tool_name)

    mcp_tool, server = row

    if not server.allowlisted or not server.is_enabled or not mcp_tool.is_enabled:
        raise AuthorizationError(f"MCP tool '{mcp_tool.name}' or server '{server.name}' is disabled/not allowlisted.")

    if allowed_mcp_servers is not None and server.slug not in allowed_mcp_servers and server.id not in allowed_mcp_servers:
        raise AuthorizationError(f"Agent is not authorized to access MCP server '{server.name}'.")

    if (server.requires_approval or mcp_tool.requires_approval) and not approval_granted:
        rec = ToolExecution(
            tenant_id=tenant_id,
            workspace_id=workspace_id,
            project_id=project_id,
            execution_id=execution_id,
            agent_id=agent_id,
            mcp_server_id=server.id,
            mcp_tool_id=mcp_tool.id,
            tool_name=mcp_tool.name,
            source_type="mcp",
            correlation_id=corr_id,
            status="pending_approval",
            input_arguments_json=arguments,
            error_message="Tool invocation requires explicit human approval.",
            executed_by_user_id=user_id,
        )
        session.add(rec)
        await session.commit()
        await session.refresh(rec)
        raise AppError(
            "TOOL_APPROVAL_REQUIRED",
            f"MCP tool '{mcp_tool.name}' requires human approval before execution.",
            403,
        )

    _validate_tool_arguments(mcp_tool.input_schema_json, arguments)

    last_err: Exception | None = None
    attempts = max(1, (mcp_tool.max_retries or server.max_retries) + 1)
    timeout_s = float(mcp_tool.timeout_seconds or server.timeout_seconds)

    for _ in range(attempts):
        try:
            async def _call(mcp_sess: ClientSession):
                return await mcp_sess.call_tool(mcp_tool.name, arguments=arguments)

            call_res = await asyncio.wait_for(_with_mcp_session(server, _call), timeout=timeout_s)
            content_items = []
            for item in getattr(call_res, "content", []) or []:
                if hasattr(item, "text"):
                    content_items.append({"type": "text", "text": item.text})
                else:
                    content_items.append({"type": getattr(item, "type", "unknown"), "raw": str(item)})

            out_payload = {
                "is_error": bool(getattr(call_res, "isError", False)),
                "content": content_items,
                "untrusted_source": f"mcp:{server.slug}:{mcp_tool.name}",
            }
            dur = int((time.perf_counter() - t0) * 1000)
            rec = ToolExecution(
                tenant_id=tenant_id,
                workspace_id=workspace_id,
                project_id=project_id,
                execution_id=execution_id,
                agent_id=agent_id,
                mcp_server_id=server.id,
                mcp_tool_id=mcp_tool.id,
                tool_name=mcp_tool.name,
                source_type="mcp",
                correlation_id=corr_id,
                status="failed" if out_payload["is_error"] else "completed",
                input_arguments_json=arguments,
                output_payload_json=out_payload,
                duration_ms=dur,
                executed_by_user_id=user_id,
            )
            session.add(rec)
            await session.commit()
            await session.refresh(rec)
            return rec
        except Exception as exc:
            last_err = exc

    dur = int((time.perf_counter() - t0) * 1000)
    rec = ToolExecution(
        tenant_id=tenant_id,
        workspace_id=workspace_id,
        project_id=project_id,
        execution_id=execution_id,
        agent_id=agent_id,
        mcp_server_id=server.id,
        mcp_tool_id=mcp_tool.id,
        tool_name=mcp_tool.name,
        source_type="mcp",
        correlation_id=corr_id,
        status="failed",
        input_arguments_json=arguments,
        error_message=_format_mcp_error(last_err) if last_err else "Unknown MCP error",
        duration_ms=dur,
        executed_by_user_id=user_id,
    )
    session.add(rec)
    await session.commit()
    await session.refresh(rec)
    detail = _format_mcp_error(last_err) if last_err else "Unknown MCP error"
    raise AppError("MCP_TOOL_EXECUTION_FAILED", f"MCP tool call failed: {detail}", 502)
