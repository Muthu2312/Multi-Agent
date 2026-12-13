"""Workflow Execution monitoring, control (cancel/retry/approve), SSE, and WebSocket endpoints."""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db_session, get_session_factory
from app.core.exceptions import AppError, NotFoundError
from app.models.workflows import (
    Execution,
    ExecutionCheckpoint,
    ExecutionEvent,
    ExecutionStep,
    WorkflowEdge,
)
from app.schemas.mcp import ExecutionReplayRequest
from app.schemas.workflows import (
    ExecutionApprovalRequest,
    ExecutionCheckpointResponse,
    ExecutionEventResponse,
    ExecutionResponse,
    ExecutionStepResponse,
)
from app.security.crypto import decode_token
from app.security.dependencies import CurrentUser, require_permissions
from app.workflows.engine import run_workflow_execution

router = APIRouter(prefix="/executions", tags=["Executions & Monitoring"])


async def build_execution_response(
    session: AsyncSession, ex: Execution
) -> ExecutionResponse:
    steps = (
        await session.execute(
            select(ExecutionStep)
            .where(ExecutionStep.execution_id == ex.id)
            .order_by(ExecutionStep.started_at.asc())
        )
    ).scalars().all()
    events = (
        await session.execute(
            select(ExecutionEvent)
            .where(ExecutionEvent.execution_id == ex.id)
            .order_by(ExecutionEvent.created_at.asc())
        )
    ).scalars().all()
    checkpoints = (
        await session.execute(
            select(ExecutionCheckpoint)
            .where(ExecutionCheckpoint.execution_id == ex.id)
            .order_by(ExecutionCheckpoint.step_index.asc())
        )
    ).scalars().all()

    return ExecutionResponse(
        id=ex.id,
        tenant_id=ex.tenant_id,
        workspace_id=ex.workspace_id,
        project_id=ex.project_id,
        workflow_id=ex.workflow_id,
        workflow_version_id=ex.workflow_version_id,
        correlation_id=ex.correlation_id,
        status=ex.status,
        input_payload_json=dict(ex.input_payload_json or {}),
        output_payload_json=dict(ex.output_payload_json or {}),
        state_json=dict(ex.state_json or {}),
        total_tokens=ex.total_tokens,
        estimated_cost_usd=ex.estimated_cost_usd,
        duration_ms=ex.duration_ms,
        error_message=ex.error_message,
        started_at=ex.started_at,
        completed_at=ex.completed_at,
        created_at=ex.created_at,
        steps=[
            ExecutionStepResponse(
                id=s.id,
                node_key=s.node_key,
                node_type=s.node_type,
                agent_id=s.agent_id,
                status=s.status,
                iteration=s.iteration,
                input_payload_json=dict(s.input_payload_json or {}),
                output_payload_json=dict(s.output_payload_json or {}),
                prompt_tokens=s.prompt_tokens,
                completion_tokens=s.completion_tokens,
                total_tokens=s.total_tokens,
                estimated_cost_usd=s.estimated_cost_usd,
                duration_ms=s.duration_ms,
                error_message=s.error_message,
                started_at=s.started_at,
                completed_at=s.completed_at,
            )
            for s in steps
        ],
        events=[
            ExecutionEventResponse(
                id=e.id,
                event_type=e.event_type,
                node_key=e.node_key,
                message=e.message,
                payload_json=dict(e.payload_json or {}),
                created_at=e.created_at,
            )
            for e in events
        ],
        checkpoints=[
            ExecutionCheckpointResponse(
                id=c.id,
                step_index=c.step_index,
                node_key=c.node_key,
                state_snapshot_json=dict(c.state_snapshot_json or {}),
                created_at=c.created_at,
            )
            for c in checkpoints
        ],
    )


async def _get_exec_or_404(
    session: AsyncSession, tenant_id: str, execution_id: str
) -> Execution:
    ex = (
        await session.execute(
            select(Execution).where(
                Execution.id == execution_id, Execution.tenant_id == tenant_id
            )
        )
    ).scalar_one_or_none()
    if ex is None:
        raise NotFoundError("Execution", execution_id)
    return ex


@router.get("", response_model=list[ExecutionResponse])
async def list_executions(
    project_id: str | None = Query(default=None),
    workflow_id: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    current_user: CurrentUser = Depends(require_permissions("workflow:read")),
    session: AsyncSession = Depends(get_db_session),
) -> list[ExecutionResponse]:
    stmt = select(Execution).where(Execution.tenant_id == current_user.tenant_id)
    if project_id:
        stmt = stmt.where(Execution.project_id == project_id)
    if workflow_id:
        stmt = stmt.where(Execution.workflow_id == workflow_id)
    if status_filter:
        stmt = stmt.where(Execution.status == status_filter)
    rows = (
        await session.execute(stmt.order_by(Execution.created_at.desc()).limit(50))
    ).scalars().all()
    return [await build_execution_response(session, r) for r in rows]


@router.get("/{execution_id}", response_model=ExecutionResponse)
async def get_execution(
    execution_id: str,
    current_user: CurrentUser = Depends(require_permissions("workflow:read")),
    session: AsyncSession = Depends(get_db_session),
) -> ExecutionResponse:
    ex = await _get_exec_or_404(session, current_user.tenant_id, execution_id)
    return await build_execution_response(session, ex)


@router.post("/{execution_id}/cancel", response_model=ExecutionResponse)
async def cancel_execution(
    execution_id: str,
    current_user: CurrentUser = Depends(require_permissions("workflow:execute")),
    session: AsyncSession = Depends(get_db_session),
) -> ExecutionResponse:
    ex = await _get_exec_or_404(session, current_user.tenant_id, execution_id)
    if ex.status in {"completed", "failed", "cancelled"}:
        return await build_execution_response(session, ex)
    ex.status = "cancelled"
    ex.completed_at = datetime.now(timezone.utc)
    session.add(
        ExecutionEvent(
            execution_id=ex.id,
            tenant_id=ex.tenant_id,
            event_type="execution_cancelled",
            message="Execution cancelled by user",
        )
    )
    await session.commit()
    return await build_execution_response(session, ex)


@router.post("/{execution_id}/approve", response_model=ExecutionResponse)
async def approve_execution_gate(
    execution_id: str,
    payload: ExecutionApprovalRequest,
    current_user: CurrentUser = Depends(require_permissions("execution:approve")),
    session: AsyncSession = Depends(get_db_session),
) -> ExecutionResponse:
    ex = await _get_exec_or_404(session, current_user.tenant_id, execution_id)
    if ex.status != "waiting_approval":
        raise AppError(
            "EXECUTION_NOT_WAITING_APPROVAL",
            f"Execution is '{ex.status}', not waiting for approval.",
            400,
        )

    state = dict(ex.state_json or {})
    halted_node = state.get("halted_at_node")
    if not halted_node:
        raise AppError("MISSING_CHECKPOINT_NODE", "No halted approval node found.", 400)

    if not payload.approved:
        ex.status = "cancelled"
        ex.error_message = f"Rejected at '{halted_node}': {payload.comment or 'No reason given'}"
        ex.completed_at = datetime.now(timezone.utc)
        session.add(
            ExecutionEvent(
                execution_id=ex.id,
                tenant_id=ex.tenant_id,
                event_type="approval_rejected",
                node_key=halted_node,
                message=ex.error_message,
            )
        )
        await session.commit()
        return await build_execution_response(session, ex)

    shared = dict(state.get("shared_context", {}))
    shared[f"__approved_{halted_node}"] = True
    shared["approval_comment"] = payload.comment
    state["shared_context"] = shared
    ex.state_json = state
    session.add(
        ExecutionEvent(
            execution_id=ex.id,
            tenant_id=ex.tenant_id,
            event_type="approval_granted",
            node_key=halted_node,
            message=payload.comment or "Human approval granted",
        )
    )
    await session.commit()

    await run_workflow_execution(session, execution_id=ex.id, resume_from_node=halted_node)
    await session.refresh(ex)
    return await build_execution_response(session, ex)


@router.post("/{execution_id}/retry", response_model=ExecutionResponse)
async def retry_execution(
    execution_id: str,
    current_user: CurrentUser = Depends(require_permissions("workflow:execute")),
    session: AsyncSession = Depends(get_db_session),
) -> ExecutionResponse:
    ex = await _get_exec_or_404(session, current_user.tenant_id, execution_id)
    if ex.status not in {"failed", "cancelled"}:
        raise AppError("RETRY_NOT_ALLOWED", "Only failed or cancelled executions can be retried.", 400)

    halted = (ex.state_json or {}).get("halted_at_node")
    ex.error_message = None
    ex.completed_at = None
    await session.commit()
    await run_workflow_execution(session, execution_id=ex.id, resume_from_node=halted)
    await session.refresh(ex)
    return await build_execution_response(session, ex)


@router.post("/{execution_id}/replay", response_model=ExecutionResponse)
async def replay_execution(
    execution_id: str,
    payload: ExecutionReplayRequest,
    current_user: CurrentUser = Depends(require_permissions("workflow:execute")),
    session: AsyncSession = Depends(get_db_session),
) -> ExecutionResponse:
    """Replay an execution using recorded inputs and versioned configuration with side-effect controls."""
    src = await _get_exec_or_404(session, current_user.tenant_id, execution_id)
    replay_exec = Execution(
        tenant_id=src.tenant_id,
        workspace_id=src.workspace_id,
        project_id=src.project_id,
        workflow_id=src.workflow_id,
        workflow_version_id=src.workflow_version_id,
        triggered_by_user_id=current_user.user_id,
        correlation_id=f"replay_{uuid.uuid4().hex[:12]}",
        status="queued",
        input_payload_json=(
            payload.override_inputs if payload.override_inputs is not None else src.input_payload_json
        ),
        state_json={
            "shared_context": {
                "__replay_mode": True,
                "__allow_side_effects": payload.allow_side_effects,
                "__replayed_from_execution_id": src.id,
            }
        },
    )
    session.add(replay_exec)
    await session.commit()
    await session.refresh(replay_exec)

    await run_workflow_execution(session, execution_id=replay_exec.id)
    await session.refresh(replay_exec)
    return await build_execution_response(session, replay_exec)


@router.get("/{execution_id}/report")
async def download_execution_report(
    execution_id: str,
    current_user: CurrentUser = Depends(require_permissions("workflow:read")),
    session: AsyncSession = Depends(get_db_session),
) -> dict:
    ex = await _get_exec_or_404(session, current_user.tenant_id, execution_id)
    dto = await build_execution_response(session, ex)
    lines = [
        f"# Execution Report: {dto.id}",
        f"- **Status**: {dto.status}",
        f"- **Correlation ID**: {dto.correlation_id}",
        f"- **Total Tokens**: {dto.total_tokens}",
        f"- **Estimated Cost (USD)**: ${dto.estimated_cost_usd:.6f}",
        f"- **Duration (ms)**: {dto.duration_ms}",
        "",
        "## Steps",
    ]
    for idx, st in enumerate(dto.steps, start=1):
        lines.append(
            f"{idx}. **{st.node_key}** (`{st.node_type}`) — `{st.status}` ({st.duration_ms}ms, {st.total_tokens} tokens)"
        )
    lines.extend(["", "## Output Payload", "```json", json.dumps(dto.output_payload_json, indent=2), "```"])
    return {"execution": dto.model_dump(mode="json"), "markdown": "\n".join(lines)}


@router.get("/{execution_id}/stream")
async def stream_execution_sse(
    execution_id: str,
    current_user: CurrentUser = Depends(require_permissions("workflow:read")),
    session: AsyncSession = Depends(get_db_session),
) -> StreamingResponse:
    await _get_exec_or_404(session, current_user.tenant_id, execution_id)

    async def event_generator():
        seen_ids: set[str] = set()
        factory = get_session_factory()
        for _ in range(120):
            async with factory() as poll_sess:
                ex = (
                    await poll_sess.execute(
                        select(Execution).where(Execution.id == execution_id)
                    )
                ).scalar_one_or_none()
                if ex is None:
                    break
                events = (
                    await poll_sess.execute(
                        select(ExecutionEvent)
                        .where(ExecutionEvent.execution_id == execution_id)
                        .order_by(ExecutionEvent.created_at.asc())
                    )
                ).scalars().all()
                for ev in events:
                    if ev.id not in seen_ids:
                        seen_ids.add(ev.id)
                        data = json.dumps(
                            {
                                "id": ev.id,
                                "event_type": ev.event_type,
                                "node_key": ev.node_key,
                                "message": ev.message,
                                "payload_json": ev.payload_json,
                            }
                        )
                        yield f"event: {ev.event_type}\ndata: {data}\n\n"
                if ex.status in {"completed", "failed", "cancelled", "waiting_approval"}:
                    yield f"event: status\ndata: {json.dumps({'status': ex.status})}\n\n"
                    break
            await asyncio.sleep(0.5)

    return StreamingResponse(event_generator(), media_type="text/event-stream")


@router.websocket("/{execution_id}/ws")
async def websocket_execution_events(
    websocket: WebSocket,
    execution_id: str,
    token: str = Query(...),
) -> None:
    try:
        payload = decode_token(token, expected_type="access")
        tenant_id = payload.get("tid")
    except Exception:
        await websocket.close(code=1008)
        return

    await websocket.accept()
    seen_ids: set[str] = set()
    factory = get_session_factory()
    try:
        while True:
            async with factory() as poll_sess:
                ex = (
                    await poll_sess.execute(
                        select(Execution).where(
                            Execution.id == execution_id, Execution.tenant_id == tenant_id
                        )
                    )
                ).scalar_one_or_none()
                if ex is None:
                    await websocket.close(code=1008)
                    return
                events = (
                    await poll_sess.execute(
                        select(ExecutionEvent)
                        .where(ExecutionEvent.execution_id == execution_id)
                        .order_by(ExecutionEvent.created_at.asc())
                    )
                ).scalars().all()
                for ev in events:
                    if ev.id not in seen_ids:
                        seen_ids.add(ev.id)
                        await websocket.send_json(
                            {
                                "id": ev.id,
                                "event_type": ev.event_type,
                                "node_key": ev.node_key,
                                "message": ev.message,
                                "payload_json": ev.payload_json,
                            }
                        )
                if ex.status in {"completed", "failed", "cancelled", "waiting_approval"}:
                    await websocket.send_json({"event_type": "terminal_status", "status": ex.status})
                    await websocket.close()
                    return
            await asyncio.sleep(0.5)
    except WebSocketDisconnect:
        return
