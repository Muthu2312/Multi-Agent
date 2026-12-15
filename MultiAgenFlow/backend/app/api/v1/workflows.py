"""Workflow CRUD, graph validation, versioning, publishing, rollback, and execution triggers."""

from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timezone

import structlog

from fastapi import APIRouter, Depends, Header, Query, Response, status
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db_session
from app.core.exceptions import AppError, ConflictError, NotFoundError
from app.models.identity import AuditLog, Project
from app.models.workflows import (
    Execution,
    Workflow,
    WorkflowEdge,
    WorkflowNode,
    WorkflowVersion,
)
from app.observability.logging import get_correlation_id
from app.schemas.workflows import (
    ExecuteWorkflowRequest,
    ExecutionResponse,
    WorkflowCreateRequest,
    WorkflowEdgeInput,
    WorkflowEdgeResponse,
    WorkflowGraphPayload,
    WorkflowNodeInput,
    WorkflowNodeResponse,
    WorkflowResponse,
    WorkflowRollbackRequest,
    WorkflowUpdateRequest,
    WorkflowValidationResponse,
    WorkflowVersionResponse,
)
from app.security.dependencies import CurrentUser, require_permissions
from app.workers.tasks.execution import _run_execution_async
from app.workflows.engine import run_workflow_execution
from app.workflows.validator import validate_workflow_graph

router = APIRouter(prefix="/workflows", tags=["Workflows"])
logger = structlog.get_logger(__name__)
_BACKGROUND_EXECUTION_TASKS: set[asyncio.Task[dict[str, str]]] = set()


async def _load_version_details(
    session: AsyncSession, ver: WorkflowVersion
) -> WorkflowVersionResponse:
    nodes = (
        await session.execute(
            select(WorkflowNode).where(WorkflowNode.workflow_version_id == ver.id)
        )
    ).scalars().all()
    edges = (
        await session.execute(
            select(WorkflowEdge).where(WorkflowEdge.workflow_version_id == ver.id)
        )
    ).scalars().all()
    return WorkflowVersionResponse(
        id=ver.id,
        workflow_id=ver.workflow_id,
        version_number=ver.version_number,
        status=ver.status,
        max_iterations=ver.max_iterations,
        timeout_seconds=ver.timeout_seconds,
        cycle_policy=ver.cycle_policy,
        input_schema_json=dict(ver.input_schema_json or {}),
        output_schema_json=dict(ver.output_schema_json or {}),
        graph_metadata_json=dict(ver.graph_metadata_json or {}),
        nodes=[
            WorkflowNodeResponse(
                id=n.id,
                node_key=n.node_key,
                node_type=n.node_type,  # type: ignore[arg-type]
                label=n.label,
                position_x=n.position_x,
                position_y=n.position_y,
                config_json=dict(n.config_json or {}),
                input_mapping_json=dict(n.input_mapping_json or {}),
                output_mapping_json=dict(n.output_mapping_json or {}),
            )
            for n in nodes
        ],
        edges=[
            WorkflowEdgeResponse(
                id=e.id,
                edge_key=e.edge_key,
                source_node_key=e.source_node_key,
                target_node_key=e.target_node_key,
                source_handle=e.source_handle,
                target_handle=e.target_handle,
                condition_expr=e.condition_expr,
                input_mapping_json=dict(e.input_mapping_json or {}),
                label=e.label,
            )
            for e in edges
        ],
        published_at=ver.published_at,
        created_at=ver.created_at,
    )


async def _to_workflow_response(session: AsyncSession, wf: Workflow) -> WorkflowResponse:
    ver = (
        await session.execute(
            select(WorkflowVersion).where(
                WorkflowVersion.workflow_id == wf.id,
                WorkflowVersion.version_number == wf.current_version,
            )
        )
    ).scalar_one_or_none()
    return WorkflowResponse(
        id=wf.id,
        tenant_id=wf.tenant_id,
        workspace_id=wf.workspace_id,
        project_id=wf.project_id,
        name=wf.name,
        slug=wf.slug,
        description=wf.description,
        status=wf.status,
        current_version=wf.current_version,
        published_version=wf.published_version,
        active_version=await _load_version_details(session, ver) if ver else None,
        created_at=wf.created_at,
        updated_at=wf.updated_at,
    )


async def _persist_graph_elements(
    session: AsyncSession,
    *,
    wf_ver: WorkflowVersion,
    graph: WorkflowGraphPayload,
) -> None:
    wf_ver.max_iterations = graph.max_iterations
    wf_ver.timeout_seconds = graph.timeout_seconds
    wf_ver.cycle_policy = graph.cycle_policy
    wf_ver.input_schema_json = graph.input_schema_json
    wf_ver.output_schema_json = graph.output_schema_json
    wf_ver.graph_metadata_json = graph.graph_metadata_json

    await session.execute(
        delete(WorkflowNode).where(WorkflowNode.workflow_version_id == wf_ver.id)
    )
    await session.execute(
        delete(WorkflowEdge).where(WorkflowEdge.workflow_version_id == wf_ver.id)
    )

    for n in graph.nodes:
        session.add(
            WorkflowNode(
                workflow_version_id=wf_ver.id,
                tenant_id=wf_ver.tenant_id,
                node_key=n.node_key,
                node_type=n.node_type,
                label=n.label,
                position_x=n.position_x,
                position_y=n.position_y,
                config_json=n.config_json,
                input_mapping_json=n.input_mapping_json,
                output_mapping_json=n.output_mapping_json,
            )
        )
    for e in graph.edges:
        session.add(
            WorkflowEdge(
                workflow_version_id=wf_ver.id,
                tenant_id=wf_ver.tenant_id,
                edge_key=e.edge_key,
                source_node_key=e.source_node_key,
                target_node_key=e.target_node_key,
                source_handle=e.source_handle,
                target_handle=e.target_handle,
                condition_expr=e.condition_expr,
                input_mapping_json=e.input_mapping_json,
                label=e.label,
            )
        )


async def _get_wf_or_404(session: AsyncSession, tenant_id: str, workflow_id: str) -> Workflow:
    wf = (
        await session.execute(
            select(Workflow).where(Workflow.id == workflow_id, Workflow.tenant_id == tenant_id)
        )
    ).scalar_one_or_none()
    if wf is None:
        raise NotFoundError("Workflow", workflow_id)
    return wf


@router.get("", response_model=list[WorkflowResponse])
async def list_workflows(
    project_id: str | None = Query(default=None),
    current_user: CurrentUser = Depends(require_permissions("workflow:read")),
    session: AsyncSession = Depends(get_db_session),
) -> list[WorkflowResponse]:
    stmt = select(Workflow).where(Workflow.tenant_id == current_user.tenant_id)
    if project_id:
        stmt = stmt.where(Workflow.project_id == project_id)
    wfs = (await session.execute(stmt.order_by(Workflow.updated_at.desc()))).scalars().all()
    return [await _to_workflow_response(session, wf) for wf in wfs]


@router.post("", response_model=WorkflowResponse, status_code=status.HTTP_201_CREATED)
async def create_workflow(
    payload: WorkflowCreateRequest,
    current_user: CurrentUser = Depends(require_permissions("workflow:write")),
    session: AsyncSession = Depends(get_db_session),
) -> WorkflowResponse:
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
            select(Workflow).where(
                Workflow.project_id == proj.id, Workflow.slug == payload.slug
            )
        )
    ).scalar_one_or_none()
    if dup is not None:
        raise ConflictError(f"Workflow slug '{payload.slug}' already exists in this project.")

    graph = payload.graph
    if not graph.nodes:
        graph = WorkflowGraphPayload(
            nodes=[
                WorkflowNodeInput(
                    node_key="start_1",
                    node_type="start",
                    label="Start",
                    position_x=80,
                    position_y=160,
                ),
                WorkflowNodeInput(
                    node_key="end_1",
                    node_type="end",
                    label="End",
                    position_x=520,
                    position_y=160,
                ),
            ],
            edges=[
                WorkflowEdgeInput(
                    edge_key="e_start_end",
                    source_node_key="start_1",
                    target_node_key="end_1",
                    label="flow",
                )
            ],
        )

    wf = Workflow(
        tenant_id=current_user.tenant_id,
        workspace_id=payload.workspace_id,
        project_id=payload.project_id,
        created_by_user_id=current_user.user_id,
        name=payload.name,
        slug=payload.slug,
        description=payload.description,
        status="draft",
        current_version=1,
    )
    session.add(wf)
    await session.flush()

    wf_ver = WorkflowVersion(
        workflow_id=wf.id,
        tenant_id=wf.tenant_id,
        version_number=1,
        status="draft",
        created_by_user_id=current_user.user_id,
    )
    session.add(wf_ver)
    await session.flush()
    await _persist_graph_elements(session, wf_ver=wf_ver, graph=graph)

    session.add(
        AuditLog(
            tenant_id=current_user.tenant_id,
            actor_user_id=current_user.user_id,
            action="workflow.create",
            resource_type="workflow",
            resource_id=wf.id,
            details_json={"slug": wf.slug},
        )
    )
    await session.commit()
    await session.refresh(wf)
    return await _to_workflow_response(session, wf)


@router.get("/{workflow_id}", response_model=WorkflowResponse)
async def get_workflow(
    workflow_id: str,
    current_user: CurrentUser = Depends(require_permissions("workflow:read")),
    session: AsyncSession = Depends(get_db_session),
) -> WorkflowResponse:
    wf = await _get_wf_or_404(session, current_user.tenant_id, workflow_id)
    return await _to_workflow_response(session, wf)


@router.patch("/{workflow_id}", response_model=WorkflowResponse)
async def update_workflow(
    workflow_id: str,
    payload: WorkflowUpdateRequest,
    current_user: CurrentUser = Depends(require_permissions("workflow:write")),
    session: AsyncSession = Depends(get_db_session),
) -> WorkflowResponse:
    wf = await _get_wf_or_404(session, current_user.tenant_id, workflow_id)
    current_ver = (
        await session.execute(
            select(WorkflowVersion).where(
                WorkflowVersion.workflow_id == wf.id,
                WorkflowVersion.version_number == wf.current_version,
            )
        )
    ).scalar_one()

    if payload.name is not None:
        wf.name = payload.name
    if payload.description is not None:
        wf.description = payload.description

    if payload.graph is not None:
        if payload.create_new_version or current_ver.status == "published":
            next_ver_num = wf.current_version + 1
            new_ver = WorkflowVersion(
                workflow_id=wf.id,
                tenant_id=wf.tenant_id,
                version_number=next_ver_num,
                status="draft",
                created_by_user_id=current_user.user_id,
            )
            session.add(new_ver)
            await session.flush()
            await _persist_graph_elements(session, wf_ver=new_ver, graph=payload.graph)
            wf.current_version = next_ver_num
        else:
            await _persist_graph_elements(session, wf_ver=current_ver, graph=payload.graph)

    await session.commit()
    await session.refresh(wf)
    return await _to_workflow_response(session, wf)


@router.post("/{workflow_id}/validate", response_model=WorkflowValidationResponse)
async def validate_workflow(
    workflow_id: str,
    current_user: CurrentUser = Depends(require_permissions("workflow:read")),
    session: AsyncSession = Depends(get_db_session),
) -> WorkflowValidationResponse:
    wf = await _get_wf_or_404(session, current_user.tenant_id, workflow_id)
    ver = (
        await session.execute(
            select(WorkflowVersion).where(
                WorkflowVersion.workflow_id == wf.id,
                WorkflowVersion.version_number == wf.current_version,
            )
        )
    ).scalar_one()
    ver_dto = await _load_version_details(session, ver)
    return validate_workflow_graph(
        nodes=[WorkflowNodeInput(**n.model_dump(exclude={"id"})) for n in ver_dto.nodes],
        edges=[WorkflowEdgeInput(**e.model_dump(exclude={"id"})) for e in ver_dto.edges],
        cycle_policy=ver.cycle_policy,
        max_iterations=ver.max_iterations,
    )


@router.post("/{workflow_id}/publish", response_model=WorkflowResponse)
async def publish_workflow(
    workflow_id: str,
    current_user: CurrentUser = Depends(require_permissions("workflow:write")),
    session: AsyncSession = Depends(get_db_session),
) -> WorkflowResponse:
    wf = await _get_wf_or_404(session, current_user.tenant_id, workflow_id)
    ver = (
        await session.execute(
            select(WorkflowVersion).where(
                WorkflowVersion.workflow_id == wf.id,
                WorkflowVersion.version_number == wf.current_version,
            )
        )
    ).scalar_one()
    ver_dto = await _load_version_details(session, ver)
    validation = validate_workflow_graph(
        nodes=[WorkflowNodeInput(**n.model_dump(exclude={"id"})) for n in ver_dto.nodes],
        edges=[WorkflowEdgeInput(**e.model_dump(exclude={"id"})) for e in ver_dto.edges],
        cycle_policy=ver.cycle_policy,
        max_iterations=ver.max_iterations,
    )
    if not validation.valid:
        raise AppError(
            code="WORKFLOW_VALIDATION_FAILED",
            message="Workflow failed validation before publishing.",
            status_code=422,
            details=[i.model_dump() for i in validation.issues],
        )

    ver.status = "published"
    ver.published_at = datetime.now(timezone.utc)
    wf.status = "published"
    wf.published_version = ver.version_number
    session.add(
        AuditLog(
            tenant_id=current_user.tenant_id,
            actor_user_id=current_user.user_id,
            action="workflow.publish",
            resource_type="workflow",
            resource_id=wf.id,
            details_json={"version": ver.version_number},
        )
    )
    await session.commit()
    await session.refresh(wf)
    return await _to_workflow_response(session, wf)


@router.get("/{workflow_id}/versions", response_model=list[WorkflowVersionResponse])
async def list_workflow_versions(
    workflow_id: str,
    current_user: CurrentUser = Depends(require_permissions("workflow:read")),
    session: AsyncSession = Depends(get_db_session),
) -> list[WorkflowVersionResponse]:
    wf = await _get_wf_or_404(session, current_user.tenant_id, workflow_id)
    vers = (
        await session.execute(
            select(WorkflowVersion)
            .where(WorkflowVersion.workflow_id == wf.id)
            .order_by(WorkflowVersion.version_number.desc())
        )
    ).scalars().all()
    return [await _load_version_details(session, v) for v in vers]


@router.post("/{workflow_id}/rollback", response_model=WorkflowResponse)
async def rollback_workflow(
    workflow_id: str,
    payload: WorkflowRollbackRequest,
    current_user: CurrentUser = Depends(require_permissions("workflow:write")),
    session: AsyncSession = Depends(get_db_session),
) -> WorkflowResponse:
    wf = await _get_wf_or_404(session, current_user.tenant_id, workflow_id)
    target = (
        await session.execute(
            select(WorkflowVersion).where(
                WorkflowVersion.workflow_id == wf.id,
                WorkflowVersion.version_number == payload.version_number,
            )
        )
    ).scalar_one_or_none()
    if target is None:
        raise NotFoundError("WorkflowVersion", str(payload.version_number))

    target_dto = await _load_version_details(session, target)
    next_ver_num = wf.current_version + 1
    new_ver = WorkflowVersion(
        workflow_id=wf.id,
        tenant_id=wf.tenant_id,
        version_number=next_ver_num,
        status="draft",
        created_by_user_id=current_user.user_id,
    )
    session.add(new_ver)
    await session.flush()
    await _persist_graph_elements(
        session,
        wf_ver=new_ver,
        graph=WorkflowGraphPayload(
            max_iterations=target_dto.max_iterations,
            timeout_seconds=target_dto.timeout_seconds,
            cycle_policy=target_dto.cycle_policy,  # type: ignore[arg-type]
            input_schema_json=target_dto.input_schema_json,
            output_schema_json=target_dto.output_schema_json,
            graph_metadata_json=target_dto.graph_metadata_json,
            nodes=[WorkflowNodeInput(**n.model_dump(exclude={"id"})) for n in target_dto.nodes],
            edges=[WorkflowEdgeInput(**e.model_dump(exclude={"id"})) for e in target_dto.edges],
        ),
    )
    wf.current_version = next_ver_num
    await session.commit()
    await session.refresh(wf)
    return await _to_workflow_response(session, wf)


@router.post(
    "/{workflow_id}/execute",
    response_model=ExecutionResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def execute_workflow(
    workflow_id: str,
    payload: ExecuteWorkflowRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    current_user: CurrentUser = Depends(require_permissions("workflow:execute")),
    session: AsyncSession = Depends(get_db_session),
) -> ExecutionResponse:
    wf = await _get_wf_or_404(session, current_user.tenant_id, workflow_id)

    if idempotency_key:
        existing_exec = (
            await session.execute(
                select(Execution).where(
                    Execution.tenant_id == current_user.tenant_id,
                    Execution.workflow_id == wf.id,
                    Execution.idempotency_key == idempotency_key,
                )
            )
        ).scalar_one_or_none()
        if existing_exec is not None:
            from app.api.v1.executions import build_execution_response

            return await build_execution_response(session, existing_exec)

    ver_num = payload.version_number or wf.published_version or wf.current_version
    ver = (
        await session.execute(
            select(WorkflowVersion).where(
                WorkflowVersion.workflow_id == wf.id,
                WorkflowVersion.version_number == ver_num,
            )
        )
    ).scalar_one_or_none()
    if ver is None:
        raise NotFoundError("WorkflowVersion", str(ver_num))

    ver_dto = await _load_version_details(session, ver)
    validation = validate_workflow_graph(
        nodes=[WorkflowNodeInput(**n.model_dump(exclude={"id"})) for n in ver_dto.nodes],
        edges=[WorkflowEdgeInput(**e.model_dump(exclude={"id"})) for e in ver_dto.edges],
        cycle_policy=ver.cycle_policy,
        max_iterations=ver.max_iterations,
    )
    if not validation.valid:
        raise AppError(
            code="WORKFLOW_VALIDATION_FAILED",
            message="Workflow failed validation before execution.",
            status_code=422,
            details=[i.model_dump() for i in validation.issues],
        )

    ex = Execution(
        tenant_id=wf.tenant_id,
        workspace_id=wf.workspace_id,
        project_id=wf.project_id,
        workflow_id=wf.id,
        workflow_version_id=ver.id,
        triggered_by_user_id=current_user.user_id,
        correlation_id=get_correlation_id() or f"exec_{uuid.uuid4().hex[:12]}",
        idempotency_key=idempotency_key,
        status="queued",
        input_payload_json=payload.input_payload,
    )
    session.add(ex)
    await session.commit()
    await session.refresh(ex)

    if payload.execute_async:
        task = asyncio.create_task(_run_execution_async(ex.id))
        _BACKGROUND_EXECUTION_TASKS.add(task)

        def _on_done(done_task: asyncio.Task[dict[str, str]]) -> None:
            _BACKGROUND_EXECUTION_TASKS.discard(done_task)
            exc = done_task.exception()
            if exc is not None:
                logger.error("background_workflow_execution_failed", execution_id=ex.id, error=str(exc))

        task.add_done_callback(_on_done)
    else:
        await run_workflow_execution(session, execution_id=ex.id)

    from app.api.v1.executions import build_execution_response

    await session.refresh(ex)
    return await build_execution_response(session, ex)


@router.delete("/{workflow_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_workflow(
    workflow_id: str,
    current_user: CurrentUser = Depends(require_permissions("workflow:write")),
    session: AsyncSession = Depends(get_db_session),
) -> Response:
    wf = await _get_wf_or_404(session, current_user.tenant_id, workflow_id)
    await session.delete(wf)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
