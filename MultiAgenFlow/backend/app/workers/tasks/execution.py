"""Celery background tasks for executing LangGraph workflows."""

from __future__ import annotations

import asyncio

from app.core.database import get_session_factory
from app.workers.celery_app import celery_app
from app.workflows.engine import run_workflow_execution


async def _run_execution_async(execution_id: str, resume_from_node: str | None = None) -> dict[str, str]:
    factory = get_session_factory()
    async with factory() as session:
        ex = await run_workflow_execution(
            session, execution_id=execution_id, resume_from_node=resume_from_node
        )
        return {"execution_id": ex.id, "status": ex.status}


@celery_app.task(
    name="app.workers.tasks.execution.execute_workflow_task",
    bind=True,
    max_retries=1,
)
def execute_workflow_task(
    self, execution_id: str, resume_from_node: str | None = None
) -> dict[str, str]:
    """Run a compiled LangGraph workflow execution inside a Celery worker."""
    return asyncio.run(_run_execution_async(execution_id, resume_from_node=resume_from_node))
