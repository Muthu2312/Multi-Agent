"""Phase 5 Supervisor-Worker and Parallel Multi-Agent Orchestration helpers."""

from __future__ import annotations

import asyncio
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.executor import execute_agent_version
from app.core.exceptions import AppError
from app.models.agents import Agent, AgentVersion


async def _load_agent_and_version(
    session: AsyncSession, tenant_id: str, agent_id: str
) -> tuple[Agent, AgentVersion]:
    agent = (
        await session.execute(
            select(Agent).where(Agent.id == agent_id, Agent.tenant_id == tenant_id)
        )
    ).scalar_one_or_none()
    if agent is None:
        raise AppError("AGENT_NOT_FOUND", f"Authorized agent '{agent_id}' not found.", 404)
    ver_num = agent.published_version or agent.current_version
    ver = (
        await session.execute(
            select(AgentVersion).where(
                AgentVersion.agent_id == agent.id, AgentVersion.version_number == ver_num
            )
        )
    ).scalar_one()
    return agent, ver


async def run_supervisor_orchestration(
    session: AsyncSession,
    *,
    tenant_id: str,
    workflow_id: str,
    execution_id: str,
    supervisor_agent_id: str,
    worker_agent_ids: list[str],
    node_input: dict[str, Any],
    delegation_mode: str = "sequential",
    max_handoffs: int = 5,
) -> tuple[dict[str, Any], int, float]:
    """Run Supervisor -> Worker(s) -> Supervisor synthesis with isolated execution contexts."""
    sup_agent, sup_ver = await _load_agent_and_version(session, tenant_id, supervisor_agent_id)
    total_tokens = 0
    total_cost = 0.0

    # 1. Supervisor initial planning / task decomposition
    sup_plan_run = await execute_agent_version(
        session,
        agent=sup_agent,
        version=sup_ver,
        input_payload={
            **node_input,
            "orchestration_phase": "plan_and_delegate",
            "available_workers": worker_agent_ids[:max_handoffs],
        },
        workflow_id=workflow_id,
        parent_execution_id=execution_id,
    )
    if sup_plan_run.status == "failed":
        raise AppError(
            "SUPERVISOR_FAILED",
            sup_plan_run.error_message or "Supervisor planning failed.",
            502,
        )
    total_tokens += sup_plan_run.total_tokens
    total_cost += sup_plan_run.estimated_cost_usd

    bounded_workers = worker_agent_ids[:max(0, max_handoffs)]
    worker_results: list[dict[str, Any]] = []

    if bounded_workers:
        if delegation_mode == "parallel":
            # Execute worker agents sequentially over the same AsyncSession or gather independent payloads
            # Note: SQLAlchemy AsyncSession is not concurrency-safe on a single session,
            # so we dispatch sequential DB-backed runs cleanly or isolate per-worker sessions.
            from app.core.database import get_session_factory

            factory = get_session_factory()

            async def _run_worker_isolated(w_id: str) -> dict[str, Any]:
                async with factory() as w_sess:
                    w_ag, w_ver = await _load_agent_and_version(w_sess, tenant_id, w_id)
                    w_run = await execute_agent_version(
                        w_sess,
                        agent=w_ag,
                        version=w_ver,
                        input_payload={
                            "query": node_input.get("query", ""),
                            "supervisor_directive": sup_plan_run.output_payload_json.get("answer", ""),
                        },
                        workflow_id=workflow_id,
                        parent_execution_id=execution_id,
                    )
                    if w_run.status == "failed":
                        raise AppError(
                            "WORKER_AGENT_FAILED",
                            w_run.error_message or f"Worker '{w_ag.name}' failed.",
                            502,
                        )
                    return {
                        "worker_agent_id": w_ag.id,
                        "worker_name": w_ag.name,
                        "output": w_run.output_payload_json,
                        "tokens": w_run.total_tokens,
                        "cost": w_run.estimated_cost_usd,
                    }

            worker_results = list(
                await asyncio.gather(*[_run_worker_isolated(w_id) for w_id in bounded_workers])
            )
            for wr in worker_results:
                total_tokens += int(wr["tokens"])
                total_cost += float(wr["cost"])
        else:
            accumulated_handoff = str(sup_plan_run.output_payload_json.get("answer", ""))
            for w_id in bounded_workers:
                w_ag, w_ver = await _load_agent_and_version(session, tenant_id, w_id)
                w_run = await execute_agent_version(
                    session,
                    agent=w_ag,
                    version=w_ver,
                    input_payload={
                        "query": node_input.get("query", ""),
                        "previous_handoff": accumulated_handoff,
                    },
                    workflow_id=workflow_id,
                    parent_execution_id=execution_id,
                )
                if w_run.status == "failed":
                    raise AppError(
                        "WORKER_AGENT_FAILED",
                        w_run.error_message or f"Worker '{w_ag.name}' failed.",
                        502,
                    )
                total_tokens += w_run.total_tokens
                total_cost += w_run.estimated_cost_usd
                accumulated_handoff = str(w_run.output_payload_json.get("answer", ""))
                worker_results.append(
                    {
                        "worker_agent_id": w_ag.id,
                        "worker_name": w_ag.name,
                        "output": w_run.output_payload_json,
                        "tokens": w_run.total_tokens,
                        "cost": w_run.estimated_cost_usd,
                    }
                )

    return (
        {
            "answer": worker_results[-1]["output"].get("answer")
            if worker_results
            else sup_plan_run.output_payload_json.get("answer", ""),
            "supervisor_plan": sup_plan_run.output_payload_json,
            "worker_results": worker_results,
            "handoff_count": len(worker_results),
            "delegation_mode": delegation_mode,
        },
        total_tokens,
        round(total_cost, 6),
    )
