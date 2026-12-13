"""Endpoints for Tenants, Workspaces, Projects, User/RBAC management, and Dashboard Metrics."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db_session
from app.core.exceptions import ConflictError, NotFoundError
from app.models.agents import Agent, AgentTestRun
from app.models.identity import AuditLog, Project, Role, Tenant, User, UserRole, Workspace
from app.models.knowledge import Document, FileRecord, KnowledgeBase
from app.models.workflows import Execution, Workflow
from app.schemas.core_platform import (
    AssignRoleRequest,
    DashboardMetricsResponse,
    ProjectCreateRequest,
    ProjectResponse,
    ProjectUpdateRequest,
    TenantSummaryResponse,
    TenantUserCreateRequest,
    TenantUserResponse,
    WorkspaceCreateRequest,
    WorkspaceResponse,
    WorkspaceUpdateRequest,
)
from app.security.crypto import hash_password
from app.security.dependencies import (
    CurrentUser,
    get_current_user,
    require_permissions,
    resolve_user_roles_and_permissions,
)
from app.security.rbac import ensure_rbac_seeded

router = APIRouter(tags=["Core Platform"])


@router.get("/tenants/current", response_model=TenantSummaryResponse)
async def get_current_tenant(
    current_user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> TenantSummaryResponse:
    tenant = (
        await session.execute(select(Tenant).where(Tenant.id == current_user.tenant_id))
    ).scalar_one()
    return TenantSummaryResponse(
        id=tenant.id,
        name=tenant.name,
        slug=tenant.slug,
        status=tenant.status,
        plan_tier=tenant.plan_tier,
        quotas_json=tenant.quotas_json,
        created_at=tenant.created_at,
    )


@router.get("/workspaces", response_model=list[WorkspaceResponse])
async def list_workspaces(
    current_user: CurrentUser = Depends(require_permissions("workspace:read")),
    session: AsyncSession = Depends(get_db_session),
) -> list[WorkspaceResponse]:
    rows = (
        await session.execute(
            select(Workspace)
            .where(Workspace.tenant_id == current_user.tenant_id)
            .order_by(Workspace.created_at.desc())
        )
    ).scalars().all()

    counts_rows = (
        await session.execute(
            select(Project.workspace_id, func.count(Project.id))
            .where(Project.tenant_id == current_user.tenant_id)
            .group_by(Project.workspace_id)
        )
    ).all()
    counts = {wid: cnt for wid, cnt in counts_rows}

    return [
        WorkspaceResponse(
            id=w.id,
            tenant_id=w.tenant_id,
            name=w.name,
            slug=w.slug,
            description=w.description,
            status=w.status,
            project_count=counts.get(w.id, 0),
            created_at=w.created_at,
            updated_at=w.updated_at,
        )
        for w in rows
    ]


@router.post("/workspaces", response_model=WorkspaceResponse, status_code=status.HTTP_201_CREATED)
async def create_workspace(
    payload: WorkspaceCreateRequest,
    current_user: CurrentUser = Depends(require_permissions("workspace:write")),
    session: AsyncSession = Depends(get_db_session),
) -> WorkspaceResponse:
    existing = (
        await session.execute(
            select(Workspace).where(
                Workspace.tenant_id == current_user.tenant_id,
                Workspace.slug == payload.slug,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise ConflictError(f"Workspace slug '{payload.slug}' already exists in this tenant.")

    ws = Workspace(
        tenant_id=current_user.tenant_id,
        name=payload.name,
        slug=payload.slug,
        description=payload.description,
        status="active",
    )
    session.add(ws)
    await session.flush()

    session.add(
        AuditLog(
            tenant_id=current_user.tenant_id,
            actor_user_id=current_user.user_id,
            action="workspace.create",
            resource_type="workspace",
            resource_id=ws.id,
            details_json={"slug": ws.slug},
        )
    )
    await session.commit()
    await session.refresh(ws)

    return WorkspaceResponse(
        id=ws.id,
        tenant_id=ws.tenant_id,
        name=ws.name,
        slug=ws.slug,
        description=ws.description,
        status=ws.status,
        project_count=0,
        created_at=ws.created_at,
        updated_at=ws.updated_at,
    )


@router.patch("/workspaces/{workspace_id}", response_model=WorkspaceResponse)
async def update_workspace(
    workspace_id: str,
    payload: WorkspaceUpdateRequest,
    current_user: CurrentUser = Depends(require_permissions("workspace:write")),
    session: AsyncSession = Depends(get_db_session),
) -> WorkspaceResponse:
    ws = (
        await session.execute(
            select(Workspace).where(
                Workspace.id == workspace_id,
                Workspace.tenant_id == current_user.tenant_id,
            )
        )
    ).scalar_one_or_none()
    if ws is None:
        raise NotFoundError("Workspace", workspace_id)

    if payload.name is not None:
        ws.name = payload.name
    if payload.description is not None:
        ws.description = payload.description
    if payload.status is not None:
        ws.status = payload.status
    await session.commit()
    await session.refresh(ws)

    proj_count = (
        await session.execute(
            select(func.count(Project.id)).where(Project.workspace_id == ws.id)
        )
    ).scalar_one()

    return WorkspaceResponse(
        id=ws.id,
        tenant_id=ws.tenant_id,
        name=ws.name,
        slug=ws.slug,
        description=ws.description,
        status=ws.status,
        project_count=int(proj_count),
        created_at=ws.created_at,
        updated_at=ws.updated_at,
    )


@router.get("/projects", response_model=list[ProjectResponse])
async def list_projects(
    workspace_id: str | None = Query(default=None),
    current_user: CurrentUser = Depends(require_permissions("project:read")),
    session: AsyncSession = Depends(get_db_session),
) -> list[ProjectResponse]:
    stmt = select(Project).where(Project.tenant_id == current_user.tenant_id)
    if workspace_id:
        stmt = stmt.where(Project.workspace_id == workspace_id)
    rows = (await session.execute(stmt.order_by(Project.created_at.desc()))).scalars().all()
    return [
        ProjectResponse(
            id=p.id,
            tenant_id=p.tenant_id,
            workspace_id=p.workspace_id,
            name=p.name,
            slug=p.slug,
            description=p.description,
            settings_json=p.settings_json,
            status=p.status,
            created_at=p.created_at,
            updated_at=p.updated_at,
        )
        for p in rows
    ]


@router.post("/projects", response_model=ProjectResponse, status_code=status.HTTP_201_CREATED)
async def create_project(
    payload: ProjectCreateRequest,
    current_user: CurrentUser = Depends(require_permissions("project:write")),
    session: AsyncSession = Depends(get_db_session),
) -> ProjectResponse:
    ws = (
        await session.execute(
            select(Workspace).where(
                Workspace.id == payload.workspace_id,
                Workspace.tenant_id == current_user.tenant_id,
            )
        )
    ).scalar_one_or_none()
    if ws is None:
        raise NotFoundError("Workspace", payload.workspace_id)

    existing = (
        await session.execute(
            select(Project).where(
                Project.workspace_id == ws.id,
                Project.slug == payload.slug,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise ConflictError(f"Project slug '{payload.slug}' already exists in this workspace.")

    proj = Project(
        tenant_id=current_user.tenant_id,
        workspace_id=ws.id,
        name=payload.name,
        slug=payload.slug,
        description=payload.description,
        settings_json=payload.settings_json,
        status="active",
    )
    session.add(proj)
    await session.flush()
    session.add(
        AuditLog(
            tenant_id=current_user.tenant_id,
            actor_user_id=current_user.user_id,
            action="project.create",
            resource_type="project",
            resource_id=proj.id,
            details_json={"workspace_id": ws.id, "slug": proj.slug},
        )
    )
    await session.commit()
    await session.refresh(proj)

    return ProjectResponse(
        id=proj.id,
        tenant_id=proj.tenant_id,
        workspace_id=proj.workspace_id,
        name=proj.name,
        slug=proj.slug,
        description=proj.description,
        settings_json=proj.settings_json,
        status=proj.status,
        created_at=proj.created_at,
        updated_at=proj.updated_at,
    )


@router.patch("/projects/{project_id}", response_model=ProjectResponse)
async def update_project(
    project_id: str,
    payload: ProjectUpdateRequest,
    current_user: CurrentUser = Depends(require_permissions("project:write")),
    session: AsyncSession = Depends(get_db_session),
) -> ProjectResponse:
    proj = (
        await session.execute(
            select(Project).where(
                Project.id == project_id,
                Project.tenant_id == current_user.tenant_id,
            )
        )
    ).scalar_one_or_none()
    if proj is None:
        raise NotFoundError("Project", project_id)

    if payload.name is not None:
        proj.name = payload.name
    if payload.description is not None:
        proj.description = payload.description
    if payload.settings_json is not None:
        proj.settings_json = payload.settings_json
    if payload.status is not None:
        proj.status = payload.status
    await session.commit()
    await session.refresh(proj)

    return ProjectResponse(
        id=proj.id,
        tenant_id=proj.tenant_id,
        workspace_id=proj.workspace_id,
        name=proj.name,
        slug=proj.slug,
        description=proj.description,
        settings_json=proj.settings_json,
        status=proj.status,
        created_at=proj.created_at,
        updated_at=proj.updated_at,
    )


@router.get("/users", response_model=list[TenantUserResponse])
async def list_tenant_users(
    current_user: CurrentUser = Depends(require_permissions("user:read")),
    session: AsyncSession = Depends(get_db_session),
) -> list[TenantUserResponse]:
    users = (
        await session.execute(
            select(User)
            .where(User.tenant_id == current_user.tenant_id)
            .order_by(User.created_at.desc())
        )
    ).scalars().all()

    results: list[TenantUserResponse] = []
    for u in users:
        roles, _ = await resolve_user_roles_and_permissions(session, u)
        results.append(
            TenantUserResponse(
                id=u.id,
                tenant_id=u.tenant_id,
                email=u.email,
                full_name=u.full_name,
                is_active=u.is_active,
                is_superuser=u.is_superuser,
                roles=roles,
                last_login_at=u.last_login_at,
                created_at=u.created_at,
            )
        )
    return results


@router.post("/users", response_model=TenantUserResponse, status_code=status.HTTP_201_CREATED)
async def create_tenant_user(
    payload: TenantUserCreateRequest,
    current_user: CurrentUser = Depends(require_permissions("user:write")),
    session: AsyncSession = Depends(get_db_session),
) -> TenantUserResponse:
    email_norm = payload.email.lower()
    existing = (
        await session.execute(
            select(User).where(User.tenant_id == current_user.tenant_id, User.email == email_norm)
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise ConflictError(f"User '{email_norm}' already exists in this tenant.")

    roles_map = await ensure_rbac_seeded(session)
    if payload.role_name not in roles_map or payload.role_name == "super_admin":
        raise NotFoundError("Role", payload.role_name)

    user = User(
        tenant_id=current_user.tenant_id,
        email=email_norm,
        password_hash=hash_password(payload.password),
        full_name=payload.full_name,
        is_active=True,
        is_superuser=False,
    )
    session.add(user)
    await session.flush()

    session.add(
        UserRole(
            user_id=user.id,
            role_id=roles_map[payload.role_name].id,
            scope_type=payload.scope_type,
            scope_id=payload.scope_id or current_user.tenant_id,
        )
    )
    session.add(
        AuditLog(
            tenant_id=current_user.tenant_id,
            actor_user_id=current_user.user_id,
            action="user.create",
            resource_type="user",
            resource_id=user.id,
            details_json={"email": user.email, "role": payload.role_name},
        )
    )
    await session.commit()
    await session.refresh(user)

    return TenantUserResponse(
        id=user.id,
        tenant_id=user.tenant_id,
        email=user.email,
        full_name=user.full_name,
        is_active=user.is_active,
        is_superuser=user.is_superuser,
        roles=[payload.role_name],
        last_login_at=user.last_login_at,
        created_at=user.created_at,
    )


@router.post("/users/{user_id}/roles", response_model=TenantUserResponse)
async def assign_user_role(
    user_id: str,
    payload: AssignRoleRequest,
    current_user: CurrentUser = Depends(require_permissions("user:write")),
    session: AsyncSession = Depends(get_db_session),
) -> TenantUserResponse:
    user = (
        await session.execute(
            select(User).where(User.id == user_id, User.tenant_id == current_user.tenant_id)
        )
    ).scalar_one_or_none()
    if user is None:
        raise NotFoundError("User", user_id)

    role = (
        await session.execute(
            select(Role).where(
                Role.name == payload.role_name,
                (Role.tenant_id.is_(None)) | (Role.tenant_id == current_user.tenant_id),
            )
        )
    ).scalar_one_or_none()
    if role is None or (role.name == "super_admin" and not current_user.is_superuser):
        raise NotFoundError("Role", payload.role_name)

    existing_grant = (
        await session.execute(
            select(UserRole).where(
                UserRole.user_id == user.id,
                UserRole.role_id == role.id,
                UserRole.scope_type == payload.scope_type,
            )
        )
    ).scalar_one_or_none()
    if existing_grant is None:
        session.add(
            UserRole(
                user_id=user.id,
                role_id=role.id,
                scope_type=payload.scope_type,
                scope_id=payload.scope_id or current_user.tenant_id,
            )
        )
        await session.commit()

    roles, _ = await resolve_user_roles_and_permissions(session, user)
    return TenantUserResponse(
        id=user.id,
        tenant_id=user.tenant_id,
        email=user.email,
        full_name=user.full_name,
        is_active=user.is_active,
        is_superuser=user.is_superuser,
        roles=roles,
        last_login_at=user.last_login_at,
        created_at=user.created_at,
    )


@router.get("/metrics/dashboard", response_model=DashboardMetricsResponse)
async def get_dashboard_metrics(
    current_user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> DashboardMetricsResponse:
    tid = current_user.tenant_id
    ws_cnt = (
        await session.execute(select(func.count(Workspace.id)).where(Workspace.tenant_id == tid))
    ).scalar_one()
    proj_cnt = (
        await session.execute(select(func.count(Project.id)).where(Project.tenant_id == tid))
    ).scalar_one()
    file_cnt = (
        await session.execute(select(func.count(FileRecord.id)).where(FileRecord.tenant_id == tid))
    ).scalar_one()
    storage_bytes = (
        await session.execute(
            select(func.coalesce(func.sum(FileRecord.size_bytes), 0)).where(
                FileRecord.tenant_id == tid
            )
        )
    ).scalar_one()
    doc_cnt = (
        await session.execute(select(func.count(Document.id)).where(Document.tenant_id == tid))
    ).scalar_one()
    ready_doc_cnt = (
        await session.execute(
            select(func.count(Document.id)).where(
                Document.tenant_id == tid, Document.status == "ready"
            )
        )
    ).scalar_one()
    kb_cnt = (
        await session.execute(
            select(func.count(KnowledgeBase.id)).where(KnowledgeBase.tenant_id == tid)
        )
    ).scalar_one()
    user_cnt = (
        await session.execute(select(func.count(User.id)).where(User.tenant_id == tid))
    ).scalar_one()
    agent_cnt = (
        await session.execute(select(func.count(Agent.id)).where(Agent.tenant_id == tid))
    ).scalar_one()
    run_cnt = (
        await session.execute(select(func.count(AgentTestRun.id)).where(AgentTestRun.tenant_id == tid))
    ).scalar_one()
    run_ok_cnt = (
        await session.execute(
            select(func.count(AgentTestRun.id)).where(
                AgentTestRun.tenant_id == tid, AgentTestRun.status == "completed"
            )
        )
    ).scalar_one()
    run_fail_cnt = (
        await session.execute(
            select(func.count(AgentTestRun.id)).where(
                AgentTestRun.tenant_id == tid, AgentTestRun.status == "failed"
            )
        )
    ).scalar_one()
    wf_cnt = (
        await session.execute(
            select(func.count(Workflow.id)).where(
                Workflow.tenant_id == tid, Workflow.status != "disabled"
            )
        )
    ).scalar_one()
    exec_cnt = (
        await session.execute(select(func.count(Execution.id)).where(Execution.tenant_id == tid))
    ).scalar_one()
    exec_ok_cnt = (
        await session.execute(
            select(func.count(Execution.id)).where(
                Execution.tenant_id == tid, Execution.status == "completed"
            )
        )
    ).scalar_one()
    exec_fail_cnt = (
        await session.execute(
            select(func.count(Execution.id)).where(
                Execution.tenant_id == tid, Execution.status == "failed"
            )
        )
    ).scalar_one()

    return DashboardMetricsResponse(
        workspaces_count=int(ws_cnt),
        projects_count=int(proj_cnt),
        files_count=int(file_cnt),
        file_storage_bytes=int(storage_bytes),
        documents_count=int(doc_cnt),
        ready_documents_count=int(ready_doc_cnt),
        knowledge_bases_count=int(kb_cnt),
        users_count=int(user_cnt),
        agents_count=int(agent_cnt),
        active_workflows_count=int(wf_cnt),
        total_executions_count=int(run_cnt) + int(exec_cnt),
        successful_executions_count=int(run_ok_cnt) + int(exec_ok_cnt),
        failed_executions_count=int(run_fail_cnt) + int(exec_fail_cnt),
    )
