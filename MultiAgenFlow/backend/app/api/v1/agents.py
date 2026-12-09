"""Agent Registry, Versioning, Lifecycle, and Sandbox Testing endpoints."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.executor import execute_agent_version
from app.core.database import get_db_session
from app.core.exceptions import AppError, ConflictError, NotFoundError
from app.models.agents import Agent, AgentTestRun, AgentVersion
from app.models.identity import AuditLog, Project
from app.schemas.agents import (
    AgentCloneRequest,
    AgentCreateRequest,
    AgentResponse,
    AgentTestRequest,
    AgentTestRunResponse,
    AgentUpdateRequest,
    AgentVersionPayload,
    AgentVersionResponse,
)
from app.security.dependencies import CurrentUser, require_permissions

router = APIRouter(prefix="/agents", tags=["Agents & Registry"])


def _to_version_resp(v: AgentVersion) -> AgentVersionResponse:
    return AgentVersionResponse(
        id=v.id,
        agent_id=v.agent_id,
        version_number=v.version_number,
        status=v.status,
        system_instructions=v.system_instructions,
        role_responsibilities=v.role_responsibilities,
        model_config_id=v.model_config_id,
        fallback_model_config_id=v.fallback_model_config_id,
        temperature=v.temperature,
        max_tokens=v.max_tokens,
        context_window=v.context_window,
        memory_config_json=dict(v.memory_config_json or {}),
        tool_permissions_json=list(v.tool_permissions_json or []),
        mcp_server_permissions_json=list(v.mcp_server_permissions_json or []),
        knowledge_base_ids_json=list(v.knowledge_base_ids_json or []),
        file_access_json=dict(v.file_access_json or {}),
        input_schema_json=dict(v.input_schema_json or {}),
        output_schema_json=dict(v.output_schema_json or {}),
        retry_config_json=dict(v.retry_config_json or {}),
        timeout_seconds=v.timeout_seconds,
        execution_limits_json=dict(v.execution_limits_json or {}),
        guardrails_config_json=dict(v.guardrails_config_json or {}),
        human_approval_required=v.human_approval_required,
        ui_graph_json=dict(v.ui_graph_json or {}),
        published_at=v.published_at,
        created_at=v.created_at,
    )


def _to_agent_resp(agent: Agent, version: AgentVersion | None) -> AgentResponse:
    return AgentResponse(
        id=agent.id,
        tenant_id=agent.tenant_id,
        workspace_id=agent.workspace_id,
        project_id=agent.project_id,
        name=agent.name,
        slug=agent.slug,
        description=agent.description,
        agent_type=agent.agent_type,
        status=agent.status,
        current_version=agent.current_version,
        published_version=agent.published_version,
        active_config=_to_version_resp(version) if version else None,
        created_at=agent.created_at,
        updated_at=agent.updated_at,
    )


def _apply_version_payload(v: AgentVersion, cfg: AgentVersionPayload) -> None:
    v.system_instructions = cfg.system_instructions
    v.role_responsibilities = cfg.role_responsibilities
    v.model_config_id = cfg.model_config_id
    v.fallback_model_config_id = cfg.fallback_model_config_id
    v.temperature = cfg.temperature
    v.max_tokens = cfg.max_tokens
    v.context_window = cfg.context_window
    v.memory_config_json = cfg.memory_config_json
    v.tool_permissions_json = cfg.tool_permissions_json
    v.mcp_server_permissions_json = cfg.mcp_server_permissions_json
    v.knowledge_base_ids_json = cfg.knowledge_base_ids_json
    v.file_access_json = cfg.file_access_json
    v.input_schema_json = cfg.input_schema_json
    v.output_schema_json = cfg.output_schema_json
    v.retry_config_json = cfg.retry_config_json
    v.timeout_seconds = cfg.timeout_seconds
    v.execution_limits_json = cfg.execution_limits_json
    v.guardrails_config_json = cfg.guardrails_config_json
    v.human_approval_required = cfg.human_approval_required
    v.ui_graph_json = cfg.ui_graph_json


async def _get_agent_or_404(session: AsyncSession, tenant_id: str, agent_id: str) -> Agent:
    agent = (
        await session.execute(
            select(Agent).where(Agent.id == agent_id, Agent.tenant_id == tenant_id)
        )
    ).scalar_one_or_none()
    if agent is None:
        raise NotFoundError("Agent", agent_id)
    return agent


async def _get_version_row(
    session: AsyncSession, agent: Agent, version_number: int | None = None
) -> AgentVersion:
    ver_num = version_number or agent.current_version
    ver = (
        await session.execute(
            select(AgentVersion).where(
                AgentVersion.agent_id == agent.id, AgentVersion.version_number == ver_num
            )
        )
    ).scalar_one_or_none()
    if ver is None:
        raise NotFoundError("AgentVersion", str(ver_num))
    return ver


@router.get("", response_model=list[AgentResponse])
async def list_agents(
    project_id: str | None = Query(default=None),
    agent_type: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    current_user: CurrentUser = Depends(require_permissions("agent:read")),
    session: AsyncSession = Depends(get_db_session),
) -> list[AgentResponse]:
    stmt = select(Agent).where(Agent.tenant_id == current_user.tenant_id)
    if project_id:
        stmt = stmt.where(Agent.project_id == project_id)
    if agent_type:
        stmt = stmt.where(Agent.agent_type == agent_type)
    if status_filter:
        stmt = stmt.where(Agent.status == status_filter)
    agents = (await session.execute(stmt.order_by(Agent.updated_at.desc()))).scalars().all()

    results: list[AgentResponse] = []
    for ag in agents:
        ver = (
            await session.execute(
                select(AgentVersion).where(
                    AgentVersion.agent_id == ag.id,
                    AgentVersion.version_number == ag.current_version,
                )
            )
        ).scalar_one_or_none()
        results.append(_to_agent_resp(ag, ver))
    return results


@router.post("", response_model=AgentResponse, status_code=status.HTTP_201_CREATED)
async def create_agent(
    payload: AgentCreateRequest,
    current_user: CurrentUser = Depends(require_permissions("agent:write")),
    session: AsyncSession = Depends(get_db_session),
) -> AgentResponse:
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

    existing = (
        await session.execute(
            select(Agent).where(Agent.project_id == proj.id, Agent.slug == payload.slug)
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise ConflictError(f"Agent slug '{payload.slug}' already exists in this project.")

    agent = Agent(
        tenant_id=current_user.tenant_id,
        workspace_id=payload.workspace_id,
        project_id=payload.project_id,
        created_by_user_id=current_user.user_id,
        name=payload.name,
        slug=payload.slug,
        description=payload.description,
        agent_type=payload.agent_type,
        status="draft",
        current_version=1,
    )
    session.add(agent)
    await session.flush()

    ver = AgentVersion(
        agent_id=agent.id,
        tenant_id=agent.tenant_id,
        version_number=1,
        status="draft",
        created_by_user_id=current_user.user_id,
    )
    _apply_version_payload(ver, payload.config)
    session.add(ver)
    session.add(
        AuditLog(
            tenant_id=current_user.tenant_id,
            actor_user_id=current_user.user_id,
            action="agent.create",
            resource_type="agent",
            resource_id=agent.id,
            details_json={"slug": agent.slug, "agent_type": agent.agent_type},
        )
    )
    await session.commit()
    await session.refresh(agent)
    await session.refresh(ver)
    return _to_agent_resp(agent, ver)


@router.get("/{agent_id}", response_model=AgentResponse)
async def get_agent(
    agent_id: str,
    current_user: CurrentUser = Depends(require_permissions("agent:read")),
    session: AsyncSession = Depends(get_db_session),
) -> AgentResponse:
    agent = await _get_agent_or_404(session, current_user.tenant_id, agent_id)
    ver = await _get_version_row(session, agent)
    return _to_agent_resp(agent, ver)


@router.patch("/{agent_id}", response_model=AgentResponse)
async def update_agent(
    agent_id: str,
    payload: AgentUpdateRequest,
    current_user: CurrentUser = Depends(require_permissions("agent:write")),
    session: AsyncSession = Depends(get_db_session),
) -> AgentResponse:
    agent = await _get_agent_or_404(session, current_user.tenant_id, agent_id)
    current_ver = await _get_version_row(session, agent)

    if payload.name is not None:
        agent.name = payload.name
    if payload.description is not None:
        agent.description = payload.description
    if payload.agent_type is not None:
        agent.agent_type = payload.agent_type

    target_ver = current_ver
    if payload.config is not None:
        # Published versions are immutable; auto-create a new draft version if requested or current is published
        if payload.create_new_version or current_ver.status == "published":
            next_num = agent.current_version + 1
            target_ver = AgentVersion(
                agent_id=agent.id,
                tenant_id=agent.tenant_id,
                version_number=next_num,
                status="draft",
                created_by_user_id=current_user.user_id,
            )
            _apply_version_payload(target_ver, payload.config)
            session.add(target_ver)
            agent.current_version = next_num
        else:
            _apply_version_payload(current_ver, payload.config)

    await session.commit()
    await session.refresh(agent)
    await session.refresh(target_ver)
    return _to_agent_resp(agent, target_ver)


@router.get("/{agent_id}/versions", response_model=list[AgentVersionResponse])
async def list_agent_versions(
    agent_id: str,
    current_user: CurrentUser = Depends(require_permissions("agent:read")),
    session: AsyncSession = Depends(get_db_session),
) -> list[AgentVersionResponse]:
    await _get_agent_or_404(session, current_user.tenant_id, agent_id)
    rows = (
        await session.execute(
            select(AgentVersion)
            .where(AgentVersion.agent_id == agent_id)
            .order_by(AgentVersion.version_number.desc())
        )
    ).scalars().all()
    return [_to_version_resp(v) for v in rows]


@router.post("/{agent_id}/publish", response_model=AgentResponse)
async def publish_agent(
    agent_id: str,
    current_user: CurrentUser = Depends(require_permissions("agent:write")),
    session: AsyncSession = Depends(get_db_session),
) -> AgentResponse:
    agent = await _get_agent_or_404(session, current_user.tenant_id, agent_id)
    ver = await _get_version_row(session, agent)
    ver.status = "published"
    ver.published_at = datetime.now(timezone.utc)
    agent.status = "published"
    agent.published_version = ver.version_number
    session.add(
        AuditLog(
            tenant_id=current_user.tenant_id,
            actor_user_id=current_user.user_id,
            action="agent.publish",
            resource_type="agent",
            resource_id=agent.id,
            details_json={"version": ver.version_number},
        )
    )
    await session.commit()
    await session.refresh(agent)
    await session.refresh(ver)
    return _to_agent_resp(agent, ver)


@router.post("/{agent_id}/disable", response_model=AgentResponse)
async def disable_agent(
    agent_id: str,
    current_user: CurrentUser = Depends(require_permissions("agent:write")),
    session: AsyncSession = Depends(get_db_session),
) -> AgentResponse:
    agent = await _get_agent_or_404(session, current_user.tenant_id, agent_id)
    agent.status = "disabled"
    await session.commit()
    await session.refresh(agent)
    ver = await _get_version_row(session, agent)
    return _to_agent_resp(agent, ver)


@router.post("/{agent_id}/clone", response_model=AgentResponse, status_code=status.HTTP_201_CREATED)
async def clone_agent(
    agent_id: str,
    payload: AgentCloneRequest,
    current_user: CurrentUser = Depends(require_permissions("agent:write")),
    session: AsyncSession = Depends(get_db_session),
) -> AgentResponse:
    src_agent = await _get_agent_or_404(session, current_user.tenant_id, agent_id)
    src_ver = await _get_version_row(session, src_agent)

    dup = (
        await session.execute(
            select(Agent).where(Agent.project_id == src_agent.project_id, Agent.slug == payload.slug)
        )
    ).scalar_one_or_none()
    if dup is not None:
        raise ConflictError(f"Agent slug '{payload.slug}' already exists in this project.")

    clone = Agent(
        tenant_id=src_agent.tenant_id,
        workspace_id=src_agent.workspace_id,
        project_id=src_agent.project_id,
        created_by_user_id=current_user.user_id,
        name=payload.name,
        slug=payload.slug,
        description=src_agent.description,
        agent_type=src_agent.agent_type,
        status="draft",
        current_version=1,
    )
    session.add(clone)
    await session.flush()

    clone_ver = AgentVersion(
        agent_id=clone.id,
        tenant_id=clone.tenant_id,
        version_number=1,
        status="draft",
        system_instructions=src_ver.system_instructions,
        role_responsibilities=src_ver.role_responsibilities,
        model_config_id=src_ver.model_config_id,
        fallback_model_config_id=src_ver.fallback_model_config_id,
        temperature=src_ver.temperature,
        max_tokens=src_ver.max_tokens,
        context_window=src_ver.context_window,
        memory_config_json=src_ver.memory_config_json,
        tool_permissions_json=src_ver.tool_permissions_json,
        mcp_server_permissions_json=src_ver.mcp_server_permissions_json,
        knowledge_base_ids_json=src_ver.knowledge_base_ids_json,
        file_access_json=src_ver.file_access_json,
        input_schema_json=src_ver.input_schema_json,
        output_schema_json=src_ver.output_schema_json,
        retry_config_json=src_ver.retry_config_json,
        timeout_seconds=src_ver.timeout_seconds,
        execution_limits_json=src_ver.execution_limits_json,
        guardrails_config_json=src_ver.guardrails_config_json,
        human_approval_required=src_ver.human_approval_required,
        ui_graph_json=src_ver.ui_graph_json,
        created_by_user_id=current_user.user_id,
    )
    session.add(clone_ver)
    await session.commit()
    await session.refresh(clone)
    await session.refresh(clone_ver)
    return _to_agent_resp(clone, clone_ver)


@router.post("/{agent_id}/test", response_model=AgentTestRunResponse)
async def test_agent_sandbox(
    agent_id: str,
    payload: AgentTestRequest,
    current_user: CurrentUser = Depends(require_permissions("agent:execute")),
    session: AsyncSession = Depends(get_db_session),
) -> AgentTestRunResponse:
    agent = await _get_agent_or_404(session, current_user.tenant_id, agent_id)
    if agent.status == "disabled":
        raise AppError("AGENT_DISABLED", "Cannot test a disabled agent.", status_code=400)
    ver = await _get_version_row(session, agent, payload.version_number)
    run = await execute_agent_version(
        session,
        agent=agent,
        version=ver,
        input_payload=payload.input_payload,
    )
    return AgentTestRunResponse(
        id=run.id,
        agent_id=run.agent_id,
        agent_version_id=run.agent_version_id,
        correlation_id=run.correlation_id,
        status=run.status,
        input_payload_json=dict(run.input_payload_json or {}),
        output_payload_json=dict(run.output_payload_json or {}),
        context_summary_json=dict(run.context_summary_json or {}),
        prompt_tokens=run.prompt_tokens,
        completion_tokens=run.completion_tokens,
        total_tokens=run.total_tokens,
        estimated_cost_usd=run.estimated_cost_usd,
        latency_ms=run.latency_ms,
        error_message=run.error_message,
        logs_json=list(run.logs_json or []),
        started_at=run.started_at,
        completed_at=run.completed_at,
    )


@router.get("/{agent_id}/runs", response_model=list[AgentTestRunResponse])
async def list_agent_runs(
    agent_id: str,
    current_user: CurrentUser = Depends(require_permissions("agent:read")),
    session: AsyncSession = Depends(get_db_session),
) -> list[AgentTestRunResponse]:
    await _get_agent_or_404(session, current_user.tenant_id, agent_id)
    rows = (
        await session.execute(
            select(AgentTestRun)
            .where(AgentTestRun.agent_id == agent_id)
            .order_by(AgentTestRun.created_at.desc())
            .limit(30)
        )
    ).scalars().all()
    return [
        AgentTestRunResponse(
            id=r.id,
            agent_id=r.agent_id,
            agent_version_id=r.agent_version_id,
            correlation_id=r.correlation_id,
            status=r.status,
            input_payload_json=dict(r.input_payload_json or {}),
            output_payload_json=dict(r.output_payload_json or {}),
            context_summary_json=dict(r.context_summary_json or {}),
            prompt_tokens=r.prompt_tokens,
            completion_tokens=r.completion_tokens,
            total_tokens=r.total_tokens,
            estimated_cost_usd=r.estimated_cost_usd,
            latency_ms=r.latency_ms,
            error_message=r.error_message,
            logs_json=list(r.logs_json or []),
            started_at=r.started_at,
            completed_at=r.completed_at,
        )
        for r in rows
    ]


@router.delete("/{agent_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_agent(
    agent_id: str,
    current_user: CurrentUser = Depends(require_permissions("agent:write")),
    session: AsyncSession = Depends(get_db_session),
) -> Response:
    agent = await _get_agent_or_404(session, current_user.tenant_id, agent_id)
    await session.delete(agent)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
