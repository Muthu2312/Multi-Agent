"""Versioned v1 API router aggregating all platform modules."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.v1.agents import router as agents_router
from app.api.v1.auth import router as auth_router
from app.api.v1.executions import router as executions_router
from app.api.v1.files import router as files_router
from app.api.v1.health import router as health_router
from app.api.v1.knowledge_bases import router as kb_router
from app.api.v1.mcp import router as mcp_router
from app.api.v1.model_providers import router as providers_router
from app.api.v1.rag import router as rag_router
from app.api.v1.workflows import router as workflows_router
from app.api.v1.workspaces import router as workspaces_router

api_v1_router = APIRouter(prefix="/api/v1")
api_v1_router.include_router(health_router)
api_v1_router.include_router(auth_router)
api_v1_router.include_router(workspaces_router)
api_v1_router.include_router(files_router)
api_v1_router.include_router(kb_router)
api_v1_router.include_router(rag_router)
api_v1_router.include_router(providers_router)
api_v1_router.include_router(agents_router)
api_v1_router.include_router(workflows_router)
api_v1_router.include_router(executions_router)
api_v1_router.include_router(mcp_router)
