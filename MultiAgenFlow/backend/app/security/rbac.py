"""RBAC permission definitions, role-permission mappings, and bootstrap seeding."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.identity import Permission, Role, RolePermission, Tenant, User, UserRole, Workspace
from app.security.crypto import hash_password

PERMISSIONS_CATALOG: list[tuple[str, str, str, str]] = [
    ("tenant:read", "tenant", "read", "Read tenant configuration"),
    ("tenant:write", "tenant", "write", "Manage tenant settings and quotas"),
    ("workspace:read", "workspace", "read", "View workspaces"),
    ("workspace:write", "workspace", "write", "Create and manage workspaces"),
    ("project:read", "project", "read", "View projects"),
    ("project:write", "project", "write", "Create and manage projects"),
    ("user:read", "user", "read", "View users and roles"),
    ("user:write", "user", "write", "Invite, update, and assign user roles"),
    ("agent:read", "agent", "read", "View agents and versions"),
    ("agent:write", "agent", "write", "Create, edit, publish, and delete agents"),
    ("agent:execute", "agent", "execute", "Run and test agents"),
    ("workflow:read", "workflow", "read", "View workflows"),
    ("workflow:write", "workflow", "write", "Create, edit, publish, and rollback workflows"),
    ("workflow:execute", "workflow", "execute", "Execute, cancel, and retry workflows"),
    ("execution:approve", "execution", "approve", "Approve or reject HITL execution gates"),
    ("file:read", "file", "read", "View and download files"),
    ("file:write", "file", "write", "Upload and delete files"),
    ("kb:read", "kb", "read", "Search and read knowledge bases"),
    ("kb:write", "kb", "write", "Create and manage knowledge bases"),
    ("mcp:read", "mcp", "read", "Inspect MCP servers and tools"),
    ("mcp:write", "mcp", "write", "Register and configure MCP servers and tools"),
    ("provider:read", "provider", "read", "View LLM providers"),
    ("provider:write", "provider", "write", "Manage LLM provider credentials and models"),
    ("guardrail:read", "guardrail", "read", "View guardrail policies and violations"),
    ("guardrail:write", "guardrail", "write", "Create and modify guardrail policies"),
    ("evaluation:read", "evaluation", "read", "View evaluations"),
    ("evaluation:write", "evaluation", "write", "Run and manage evaluations"),
    ("audit:read", "audit", "read", "View audit logs and observability traces"),
    ("admin:manage", "admin", "manage", "System administration and platform settings"),
]

ROLE_PERMISSIONS_MAP: dict[str, list[str]] = {
    "super_admin": [code for code, _, _, _ in PERMISSIONS_CATALOG],
    "tenant_admin": [
        code for code, _, _, _ in PERMISSIONS_CATALOG if code != "admin:manage"
    ],
    "workspace_admin": [
        "tenant:read",
        "workspace:read",
        "workspace:write",
        "project:read",
        "project:write",
        "user:read",
        "user:write",
        "agent:read",
        "agent:write",
        "agent:execute",
        "workflow:read",
        "workflow:write",
        "workflow:execute",
        "execution:approve",
        "file:read",
        "file:write",
        "kb:read",
        "kb:write",
        "mcp:read",
        "mcp:write",
        "provider:read",
        "guardrail:read",
        "evaluation:read",
        "evaluation:write",
        "audit:read",
    ],
    "developer": [
        "workspace:read",
        "project:read",
        "agent:read",
        "agent:write",
        "agent:execute",
        "workflow:read",
        "workflow:write",
        "workflow:execute",
        "file:read",
        "file:write",
        "kb:read",
        "kb:write",
        "mcp:read",
        "provider:read",
        "evaluation:read",
        "evaluation:write",
    ],
    "agent_designer": [
        "workspace:read",
        "project:read",
        "agent:read",
        "agent:write",
        "agent:execute",
        "workflow:read",
        "workflow:write",
        "file:read",
        "kb:read",
        "mcp:read",
        "provider:read",
        "evaluation:read",
    ],
    "operator": [
        "workspace:read",
        "project:read",
        "agent:read",
        "agent:execute",
        "workflow:read",
        "workflow:execute",
        "execution:approve",
        "file:read",
        "kb:read",
        "mcp:read",
        "guardrail:read",
        "audit:read",
    ],
    "viewer": [
        "workspace:read",
        "project:read",
        "agent:read",
        "workflow:read",
        "file:read",
        "kb:read",
        "evaluation:read",
    ],
}


async def ensure_rbac_seeded(session: AsyncSession) -> dict[str, Role]:
    """Ensure system permissions and system roles exist idempotently."""
    existing_perms_res = await session.execute(select(Permission))
    perm_by_code = {p.code: p for p in existing_perms_res.scalars().all()}

    for code, resource, action, description in PERMISSIONS_CATALOG:
        if code not in perm_by_code:
            perm = Permission(
                code=code,
                resource=resource,
                action=action,
                description=description,
            )
            session.add(perm)
            perm_by_code[code] = perm
    await session.flush()

    existing_roles_res = await session.execute(select(Role).where(Role.tenant_id.is_(None)))
    role_by_name = {r.name: r for r in existing_roles_res.scalars().all()}

    for role_name, perm_codes in ROLE_PERMISSIONS_MAP.items():
        role = role_by_name.get(role_name)
        if role is None:
            role = Role(
                tenant_id=None,
                name=role_name,
                description=f"System role: {role_name.replace('_', ' ').title()}",
                is_system=True,
            )
            session.add(role)
            await session.flush()
            role_by_name[role_name] = role

        existing_rp_res = await session.execute(
            select(RolePermission.permission_id).where(RolePermission.role_id == role.id)
        )
        existing_perm_ids = set(existing_rp_res.scalars().all())
        for code in perm_codes:
            perm = perm_by_code[code]
            if perm.id not in existing_perm_ids:
                session.add(RolePermission(role_id=role.id, permission_id=perm.id))

    await session.flush()
    return role_by_name


async def seed_bootstrap_data(session: AsyncSession) -> None:
    """Seed RBAC catalog, default tenant, default workspace, and bootstrap super_admin user."""
    settings = get_settings()
    role_by_name = await ensure_rbac_seeded(session)

    tenant_res = await session.execute(
        select(Tenant).where(Tenant.slug == settings.bootstrap_tenant_slug)
    )
    tenant = tenant_res.scalar_one_or_none()
    if tenant is None:
        tenant = Tenant(
            name=settings.bootstrap_tenant_name,
            slug=settings.bootstrap_tenant_slug,
            status="active",
            plan_tier="enterprise",
            quotas_json={
                "max_agents": 100,
                "max_workflows": 100,
                "max_storage_mb": 10240,
                "max_monthly_tokens": 10000000,
            },
        )
        session.add(tenant)
        await session.flush()

        workspace = Workspace(
            tenant_id=tenant.id,
            name="Default Workspace",
            slug="default",
            description="Initial enterprise workspace",
            status="active",
        )
        session.add(workspace)

    user_res = await session.execute(
        select(User).where(
            User.tenant_id == tenant.id,
            User.email == settings.bootstrap_admin_email.lower(),
        )
    )
    admin_user = user_res.scalar_one_or_none()
    if admin_user is None:
        admin_user = User(
            tenant_id=tenant.id,
            email=settings.bootstrap_admin_email.lower(),
            password_hash=hash_password(settings.bootstrap_admin_password),
            full_name="Platform Super Admin",
            is_active=True,
            is_superuser=True,
        )
        session.add(admin_user)
        await session.flush()

        session.add(
            UserRole(
                user_id=admin_user.id,
                role_id=role_by_name["super_admin"].id,
                scope_type="tenant",
                scope_id=tenant.id,
            )
        )

    await session.commit()
