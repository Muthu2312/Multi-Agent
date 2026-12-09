"""Authentication, session management, and RBAC profile endpoints."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db_session
from app.core.exceptions import NotFoundError
from app.models.identity import APIKey, Permission, RefreshSession, Role, RolePermission
from app.schemas.auth import (
    APIKeyCreateRequest,
    APIKeyCreateResponse,
    APIKeyResponse,
    AuthResponse,
    LoginRequest,
    LogoutRequest,
    RefreshRequest,
    RegisterRequest,
    RoleSummaryResponse,
    SessionInfoResponse,
    UserProfileResponse,
)
from app.security.crypto import generate_api_key
from app.security.dependencies import CurrentUser, get_current_user, require_permissions
from app.services.auth_service import AuthService

router = APIRouter(tags=["Authentication & Access"])
_auth_service = AuthService()


@router.post("/auth/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
async def register(
    payload: RegisterRequest,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
) -> AuthResponse:
    return await _auth_service.register_tenant_and_admin(
        session,
        payload,
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("User-Agent"),
    )


@router.post("/auth/login", response_model=AuthResponse)
async def login(
    payload: LoginRequest,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
) -> AuthResponse:
    return await _auth_service.login(
        session,
        payload,
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("User-Agent"),
    )


@router.post("/auth/refresh", response_model=AuthResponse)
async def refresh_tokens(
    payload: RefreshRequest,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
) -> AuthResponse:
    return await _auth_service.rotate_refresh_token(
        session,
        payload.refresh_token,
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("User-Agent"),
    )


@router.post("/auth/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    payload: LogoutRequest,
    current_user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> Response:
    await _auth_service.logout(
        session,
        user_id=current_user.user_id,
        tenant_id=current_user.tenant_id,
        raw_refresh_token=payload.refresh_token,
        revoke_all=payload.revoke_all,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/auth/me", response_model=UserProfileResponse)
async def get_me(
    current_user: CurrentUser = Depends(get_current_user),
) -> UserProfileResponse:
    return UserProfileResponse(
        id=current_user.user_id,
        tenant_id=current_user.tenant_id,
        tenant_name=current_user.tenant_name,
        tenant_slug=current_user.tenant_slug,
        email=current_user.email,
        full_name=current_user.full_name,
        is_active=True,
        is_superuser=current_user.is_superuser,
        roles=current_user.roles,
        permissions=sorted(current_user.permissions),
        created_at=datetime.now(timezone.utc),
    )


@router.get("/auth/sessions", response_model=list[SessionInfoResponse])
async def list_my_sessions(
    current_user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> list[SessionInfoResponse]:
    rows = (
        await session.execute(
            select(RefreshSession)
            .where(RefreshSession.user_id == current_user.user_id)
            .order_by(RefreshSession.created_at.desc())
            .limit(50)
        )
    ).scalars().all()
    return [
        SessionInfoResponse(
            id=row.id,
            token_family_id=row.token_family_id,
            ip_address=row.ip_address,
            user_agent=row.user_agent,
            expires_at=row.expires_at,
            revoked_at=row.revoked_at,
            created_at=row.created_at,
        )
        for row in rows
    ]


@router.delete("/auth/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_session(
    session_id: str,
    current_user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> Response:
    res = await session.execute(
        update(RefreshSession)
        .where(
            RefreshSession.id == session_id,
            RefreshSession.user_id == current_user.user_id,
            RefreshSession.revoked_at.is_(None),
        )
        .values(revoked_at=datetime.now(timezone.utc))
    )
    if res.rowcount == 0:
        raise NotFoundError("Session", session_id)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/roles", response_model=list[RoleSummaryResponse])
async def list_roles(
    current_user: CurrentUser = Depends(require_permissions("user:read")),
    session: AsyncSession = Depends(get_db_session),
) -> list[RoleSummaryResponse]:
    roles = (
        await session.execute(
            select(Role).where(
                (Role.tenant_id.is_(None)) | (Role.tenant_id == current_user.tenant_id)
            )
        )
    ).scalars().all()

    result: list[RoleSummaryResponse] = []
    for role in roles:
        perm_codes = (
            await session.execute(
                select(Permission.code)
                .join(RolePermission, RolePermission.permission_id == Permission.id)
                .where(RolePermission.role_id == role.id)
            )
        ).scalars().all()
        result.append(
            RoleSummaryResponse(
                id=role.id,
                name=role.name,
                description=role.description,
                is_system=role.is_system,
                permissions=sorted(perm_codes),
            )
        )
    return result


@router.get("/api-keys", response_model=list[APIKeyResponse])
async def list_api_keys(
    current_user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> list[APIKeyResponse]:
    rows = (
        await session.execute(
            select(APIKey)
            .where(
                APIKey.tenant_id == current_user.tenant_id,
                APIKey.user_id == current_user.user_id,
            )
            .order_by(APIKey.created_at.desc())
        )
    ).scalars().all()
    return [
        APIKeyResponse(
            id=row.id,
            name=row.name,
            key_prefix=row.key_prefix,
            scopes=list(row.scopes or []),
            expires_at=row.expires_at,
            revoked_at=row.revoked_at,
            last_used_at=row.last_used_at,
            created_at=row.created_at,
        )
        for row in rows
    ]


@router.post("/api-keys", response_model=APIKeyCreateResponse, status_code=status.HTTP_201_CREATED)
async def create_api_key(
    payload: APIKeyCreateRequest,
    current_user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> APIKeyCreateResponse:
    raw_key, prefix, key_hash = generate_api_key()
    expires_at = (
        datetime.now(timezone.utc) + timedelta(days=payload.expires_in_days)
        if payload.expires_in_days
        else None
    )
    # Scope API key to permissions the user actually possesses
    allowed_scopes = (
        payload.scopes
        if current_user.is_superuser
        else [s for s in payload.scopes if s in current_user.permissions]
    )

    record = APIKey(
        tenant_id=current_user.tenant_id,
        user_id=current_user.user_id,
        name=payload.name,
        key_prefix=prefix,
        key_hash=key_hash,
        scopes=allowed_scopes,
        expires_at=expires_at,
    )
    session.add(record)
    await session.commit()
    await session.refresh(record)

    return APIKeyCreateResponse(
        id=record.id,
        name=record.name,
        key_prefix=record.key_prefix,
        scopes=list(record.scopes or []),
        expires_at=record.expires_at,
        revoked_at=record.revoked_at,
        last_used_at=record.last_used_at,
        created_at=record.created_at,
        raw_key=raw_key,
    )


@router.delete("/api-keys/{key_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_api_key(
    key_id: str,
    current_user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> Response:
    res = await session.execute(
        update(APIKey)
        .where(
            APIKey.id == key_id,
            APIKey.tenant_id == current_user.tenant_id,
            APIKey.user_id == current_user.user_id,
            APIKey.revoked_at.is_(None),
        )
        .values(revoked_at=datetime.now(timezone.utc))
    )
    if res.rowcount == 0:
        raise NotFoundError("APIKey", key_id)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
