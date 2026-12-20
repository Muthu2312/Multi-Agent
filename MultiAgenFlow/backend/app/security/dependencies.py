"""FastAPI authentication and RBAC permission dependencies."""

from __future__ import annotations

import time
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from fastapi import Depends, Header, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db_session, set_tenant_rls_context
from app.core.exceptions import AuthenticationError, AuthorizationError
from app.models.identity import APIKey, Permission, Role, RolePermission, Tenant, User, UserRole
from app.observability.logging import set_log_context
from app.security.crypto import decode_token, hash_token

_bearer_scheme = HTTPBearer(auto_error=False)
_AUTH_CACHE_TTL_SECONDS = 30.0
_AUTH_CACHE_MAX_ENTRIES = 2048
_auth_user_cache: dict[tuple[str, str, str], tuple[float, CurrentUser]] = {}


def clear_auth_cache() -> None:
    """Clear the short-TTL JWT authentication cache."""
    _auth_user_cache.clear()


def invalidate_user_auth_cache(user_id: str, tenant_id: str | None = None) -> None:
    """Evict cached auth state for a user (e.g., after role or status updates)."""
    stale_keys = [
        key
        for key in _auth_user_cache
        if key[1] == user_id and (tenant_id is None or key[2] == tenant_id)
    ]
    for key in stale_keys:
        _auth_user_cache.pop(key, None)


@dataclass
class CurrentUser:
    user_id: str
    tenant_id: str
    tenant_name: str
    tenant_slug: str
    email: str
    full_name: str
    is_superuser: bool
    roles: list[str]
    permissions: set[str]


async def resolve_user_roles_and_permissions(
    session: AsyncSession, user: User
) -> tuple[list[str], set[str]]:
    stmt = (
        select(Role.name, Permission.code)
        .select_from(UserRole)
        .join(Role, UserRole.role_id == Role.id)
        .outerjoin(RolePermission, RolePermission.role_id == Role.id)
        .outerjoin(Permission, RolePermission.permission_id == Permission.id)
        .where(UserRole.user_id == user.id)
    )
    rows = (await session.execute(stmt)).all()
    roles: set[str] = set()
    perms: set[str] = set()
    for role_name, perm_code in rows:
        if role_name:
            roles.add(role_name)
        if perm_code:
            perms.add(perm_code)
    return sorted(roles), perms


async def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    session: AsyncSession = Depends(get_db_session),
) -> CurrentUser:
    """Authenticate request via Bearer JWT or X-API-Key and enforce active tenant/user state."""
    user: User | None = None
    scoped_perms: set[str] | None = None

    if credentials and credentials.credentials:
        payload = decode_token(credentials.credentials, expected_type="access")
        user_id = payload.get("sub")
        tenant_id = payload.get("tid")
        if not user_id or not tenant_id:
            raise AuthenticationError("Invalid token claims.")

        db_key = get_settings().database_url
        cache_key = (db_key, str(user_id), str(tenant_id))
        now = time.monotonic()
        cached_entry = _auth_user_cache.get(cache_key)
        if cached_entry is not None and cached_entry[0] > now:
            cached_user = cached_entry[1]
            await set_tenant_rls_context(session, cached_user.tenant_id)
            set_log_context(
                correlation_id=request.headers.get("X-Correlation-ID", ""),
                tenant_id=cached_user.tenant_id,
                user_id=cached_user.user_id,
            )
            return CurrentUser(
                user_id=cached_user.user_id,
                tenant_id=cached_user.tenant_id,
                tenant_name=cached_user.tenant_name,
                tenant_slug=cached_user.tenant_slug,
                email=cached_user.email,
                full_name=cached_user.full_name,
                is_superuser=cached_user.is_superuser,
                roles=list(cached_user.roles),
                permissions=set(cached_user.permissions),
            )

        stmt = (
            select(User, Tenant, Role.name, Permission.code)
            .join(Tenant, Tenant.id == User.tenant_id)
            .outerjoin(UserRole, UserRole.user_id == User.id)
            .outerjoin(Role, UserRole.role_id == Role.id)
            .outerjoin(RolePermission, RolePermission.role_id == Role.id)
            .outerjoin(Permission, RolePermission.permission_id == Permission.id)
            .where(User.id == user_id, User.tenant_id == tenant_id)
        )
        rows = (await session.execute(stmt)).all()
        if not rows:
            raise AuthenticationError("User account is inactive or not found.", code="INACTIVE_USER")

        user_row, tenant_row = rows[0][0], rows[0][1]
        if not user_row.is_active:
            raise AuthenticationError("User account is inactive or not found.", code="INACTIVE_USER")
        if tenant_row.status != "active":
            raise AuthenticationError("Tenant is inactive or unavailable.", code="INACTIVE_TENANT")

        roles_set: set[str] = set()
        perms_set: set[str] = set()
        for _, _, role_name, perm_code in rows:
            if role_name:
                roles_set.add(role_name)
            if perm_code:
                perms_set.add(perm_code)

        current_user = CurrentUser(
            user_id=user_row.id,
            tenant_id=tenant_row.id,
            tenant_name=tenant_row.name,
            tenant_slug=tenant_row.slug,
            email=user_row.email,
            full_name=user_row.full_name,
            is_superuser=user_row.is_superuser,
            roles=sorted(roles_set),
            permissions=perms_set,
        )
        if len(_auth_user_cache) >= _AUTH_CACHE_MAX_ENTRIES:
            _auth_user_cache.clear()
        _auth_user_cache[cache_key] = (now + _AUTH_CACHE_TTL_SECONDS, current_user)

        await set_tenant_rls_context(session, tenant_row.id)
        set_log_context(
            correlation_id=request.headers.get("X-Correlation-ID", ""),
            tenant_id=tenant_row.id,
            user_id=user_row.id,
        )
        return CurrentUser(
            user_id=current_user.user_id,
            tenant_id=current_user.tenant_id,
            tenant_name=current_user.tenant_name,
            tenant_slug=current_user.tenant_slug,
            email=current_user.email,
            full_name=current_user.full_name,
            is_superuser=current_user.is_superuser,
            roles=list(current_user.roles),
            permissions=set(current_user.permissions),
        )
    elif x_api_key:
        key_hash = hash_token(x_api_key)
        key_res = await session.execute(
            select(APIKey).where(APIKey.key_hash == key_hash, APIKey.revoked_at.is_(None))
        )
        api_key = key_res.scalar_one_or_none()
        if api_key is None:
            raise AuthenticationError("Invalid API key.", code="INVALID_API_KEY")
        if api_key.expires_at:
            expires_at = (
                api_key.expires_at.replace(tzinfo=timezone.utc)
                if api_key.expires_at.tzinfo is None
                else api_key.expires_at
            )
            if expires_at < datetime.now(timezone.utc):
                raise AuthenticationError("API key has expired.", code="API_KEY_EXPIRED")
        api_key.last_used_at = datetime.now(timezone.utc)
        await session.commit()

        user_res = await session.execute(
            select(User).where(User.id == api_key.user_id, User.tenant_id == api_key.tenant_id)
        )
        user = user_res.scalar_one_or_none()
        scoped_perms = set(api_key.scopes or [])
    else:
        raise AuthenticationError("Authentication credentials were not provided.", code="MISSING_AUTH")

    if user is None or not user.is_active:
        raise AuthenticationError("User account is inactive or not found.", code="INACTIVE_USER")

    tenant_res = await session.execute(select(Tenant).where(Tenant.id == user.tenant_id))
    tenant = tenant_res.scalar_one_or_none()
    if tenant is None or tenant.status != "active":
        raise AuthenticationError("Tenant is inactive or unavailable.", code="INACTIVE_TENANT")

    roles, perms = await resolve_user_roles_and_permissions(session, user)
    effective_perms = perms if scoped_perms is None else (perms & scoped_perms)

    await set_tenant_rls_context(session, tenant.id)
    set_log_context(
        correlation_id=request.headers.get("X-Correlation-ID", ""),
        tenant_id=tenant.id,
        user_id=user.id,
    )

    return CurrentUser(
        user_id=user.id,
        tenant_id=tenant.id,
        tenant_name=tenant.name,
        tenant_slug=tenant.slug,
        email=user.email,
        full_name=user.full_name,
        is_superuser=user.is_superuser,
        roles=roles,
        permissions=effective_perms,
    )


def require_permissions(
    *required: str,
) -> Callable[[CurrentUser], Coroutine[Any, Any, CurrentUser]]:
    """Dependency factory enforcing that the authenticated user holds all required permissions."""

    async def _checker(current_user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        if current_user.is_superuser:
            return current_user
        missing = [perm for perm in required if perm not in current_user.permissions]
        if missing:
            raise AuthorizationError(
                f"Missing required permission(s): {', '.join(missing)}"
            )
        return current_user

    return _checker
