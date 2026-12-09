"""Authentication service handling registration, login, refresh token rotation, and audit logs."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AuthenticationError, ConflictError
from app.models.identity import AuditLog, RefreshSession, Tenant, User, UserRole, Workspace
from app.observability.metrics import AUTH_EVENTS_TOTAL
from app.schemas.auth import AuthResponse, LoginRequest, RegisterRequest, TokenResponse, UserProfileResponse
from app.security.crypto import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    hash_token,
    verify_password,
)
from app.security.dependencies import resolve_user_roles_and_permissions
from app.security.rbac import ensure_rbac_seeded


class AuthService:
    """Service orchestrating authentication, session families, and audit trail recording."""

    async def _record_audit(
        self,
        session: AsyncSession,
        *,
        tenant_id: str,
        actor_user_id: str | None,
        action: str,
        resource_type: str,
        resource_id: str | None = None,
        ip_address: str | None = None,
        details: dict | None = None,
    ) -> None:
        session.add(
            AuditLog(
                tenant_id=tenant_id,
                actor_user_id=actor_user_id,
                action=action,
                resource_type=resource_type,
                resource_id=resource_id,
                ip_address=ip_address,
                details_json=details or {},
            )
        )

    async def _issue_session_tokens(
        self,
        session: AsyncSession,
        *,
        user: User,
        tenant: Tenant,
        ip_address: str | None,
        user_agent: str | None,
        family_id: str | None = None,
    ) -> AuthResponse:
        roles, perms = await resolve_user_roles_and_permissions(session, user)
        sorted_perms = sorted(perms)

        access_token, expires_in = create_access_token(
            user_id=user.id,
            tenant_id=tenant.id,
            email=user.email,
            roles=roles,
            permissions=sorted_perms,
        )
        raw_refresh, _jti, fam_id, refresh_expires = create_refresh_token(
            user_id=user.id,
            tenant_id=tenant.id,
            family_id=family_id,
        )

        session.add(
            RefreshSession(
                user_id=user.id,
                token_family_id=fam_id,
                token_hash=hash_token(raw_refresh),
                expires_at=refresh_expires,
                ip_address=ip_address,
                user_agent=user_agent[:512] if user_agent else None,
            )
        )

        return AuthResponse(
            tokens=TokenResponse(
                access_token=access_token,
                refresh_token=raw_refresh,
                expires_in=expires_in,
            ),
            user=UserProfileResponse(
                id=user.id,
                tenant_id=tenant.id,
                tenant_name=tenant.name,
                tenant_slug=tenant.slug,
                email=user.email,
                full_name=user.full_name,
                is_active=user.is_active,
                is_superuser=user.is_superuser,
                roles=roles,
                permissions=sorted_perms,
                last_login_at=user.last_login_at,
                created_at=user.created_at,
            ),
        )

    async def register_tenant_and_admin(
        self,
        session: AsyncSession,
        payload: RegisterRequest,
        *,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> AuthResponse:
        existing_tenant = (
            await session.execute(select(Tenant).where(Tenant.slug == payload.tenant_slug))
        ).scalar_one_or_none()
        if existing_tenant is not None:
            raise ConflictError(f"Tenant slug '{payload.tenant_slug}' is already registered.")

        role_by_name = await ensure_rbac_seeded(session)

        tenant = Tenant(
            name=payload.tenant_name,
            slug=payload.tenant_slug,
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
            description="Initial workspace",
            status="active",
        )
        session.add(workspace)

        user = User(
            tenant_id=tenant.id,
            email=payload.email.lower(),
            password_hash=hash_password(payload.password),
            full_name=payload.full_name,
            is_active=True,
            is_superuser=False,
            last_login_at=datetime.now(timezone.utc),
        )
        session.add(user)
        await session.flush()

        session.add(
            UserRole(
                user_id=user.id,
                role_id=role_by_name["tenant_admin"].id,
                scope_type="tenant",
                scope_id=tenant.id,
            )
        )
        await session.flush()

        await self._record_audit(
            session,
            tenant_id=tenant.id,
            actor_user_id=user.id,
            action="auth.register",
            resource_type="tenant",
            resource_id=tenant.id,
            ip_address=ip_address,
            details={"email": user.email, "tenant_slug": tenant.slug},
        )

        auth_resp = await self._issue_session_tokens(
            session,
            user=user,
            tenant=tenant,
            ip_address=ip_address,
            user_agent=user_agent,
        )
        await session.commit()
        AUTH_EVENTS_TOTAL.labels(event_type="register", outcome="success").inc()
        return auth_resp

    async def login(
        self,
        session: AsyncSession,
        payload: LoginRequest,
        *,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> AuthResponse:
        email_norm = payload.email.lower()
        stmt = select(User, Tenant).join(Tenant, User.tenant_id == Tenant.id).where(
            User.email == email_norm
        )
        if payload.tenant_slug:
            stmt = stmt.where(Tenant.slug == payload.tenant_slug)

        rows = (await session.execute(stmt)).all()
        if not rows:
            AUTH_EVENTS_TOTAL.labels(event_type="login", outcome="failure").inc()
            raise AuthenticationError("Invalid email or password.", code="INVALID_CREDENTIALS")
        if len(rows) > 1 and not payload.tenant_slug:
            raise AuthenticationError(
                "Multiple organizations match this email; please specify tenant_slug.",
                code="TENANT_REQUIRED",
            )

        user, tenant = rows[0]
        if not verify_password(payload.password, user.password_hash):
            AUTH_EVENTS_TOTAL.labels(event_type="login", outcome="failure").inc()
            raise AuthenticationError("Invalid email or password.", code="INVALID_CREDENTIALS")

        if not user.is_active or tenant.status != "active":
            AUTH_EVENTS_TOTAL.labels(event_type="login", outcome="denied").inc()
            raise AuthenticationError("Account or tenant is disabled.", code="ACCOUNT_DISABLED")

        user.last_login_at = datetime.now(timezone.utc)
        await self._record_audit(
            session,
            tenant_id=tenant.id,
            actor_user_id=user.id,
            action="auth.login",
            resource_type="session",
            ip_address=ip_address,
            details={"email": user.email},
        )

        auth_resp = await self._issue_session_tokens(
            session,
            user=user,
            tenant=tenant,
            ip_address=ip_address,
            user_agent=user_agent,
        )
        await session.commit()
        AUTH_EVENTS_TOTAL.labels(event_type="login", outcome="success").inc()
        return auth_resp

    async def rotate_refresh_token(
        self,
        session: AsyncSession,
        raw_refresh_token: str,
        *,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> AuthResponse:
        payload = decode_token(raw_refresh_token, expected_type="refresh")
        token_digest = hash_token(raw_refresh_token)
        stored = (
            await session.execute(
                select(RefreshSession).where(RefreshSession.token_hash == token_digest)
            )
        ).scalar_one_or_none()

        if stored is None:
            AUTH_EVENTS_TOTAL.labels(event_type="refresh", outcome="unknown").inc()
            raise AuthenticationError("Refresh session not found.", code="INVALID_REFRESH")

        now = datetime.now(timezone.utc)
        if stored.revoked_at is not None:
            # Refresh token reuse detected -> revoke entire token family
            await session.execute(
                update(RefreshSession)
                .where(RefreshSession.token_family_id == stored.token_family_id)
                .values(revoked_at=now)
            )
            await session.commit()
            AUTH_EVENTS_TOTAL.labels(event_type="refresh", outcome="reuse_detected").inc()
            raise AuthenticationError(
                "Refresh token reuse detected; session family revoked.",
                code="REFRESH_REUSE_DETECTED",
            )

        expires_at = stored.expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        if expires_at < now:
            raise AuthenticationError("Refresh token has expired.", code="REFRESH_EXPIRED")

        stored.revoked_at = now

        user = (await session.execute(select(User).where(User.id == stored.user_id))).scalar_one()
        tenant = (
            await session.execute(select(Tenant).where(Tenant.id == payload["tid"]))
        ).scalar_one()

        if not user.is_active or tenant.status != "active":
            await session.commit()
            raise AuthenticationError("Account or tenant is disabled.", code="ACCOUNT_DISABLED")

        auth_resp = await self._issue_session_tokens(
            session,
            user=user,
            tenant=tenant,
            ip_address=ip_address,
            user_agent=user_agent,
            family_id=stored.token_family_id,
        )
        await session.commit()
        AUTH_EVENTS_TOTAL.labels(event_type="refresh", outcome="success").inc()
        return auth_resp

    async def logout(
        self,
        session: AsyncSession,
        *,
        user_id: str,
        tenant_id: str,
        raw_refresh_token: str | None = None,
        revoke_all: bool = False,
    ) -> None:
        now = datetime.now(timezone.utc)
        if revoke_all:
            await session.execute(
                update(RefreshSession)
                .where(RefreshSession.user_id == user_id, RefreshSession.revoked_at.is_(None))
                .values(revoked_at=now)
            )
        elif raw_refresh_token:
            digest = hash_token(raw_refresh_token)
            await session.execute(
                update(RefreshSession)
                .where(RefreshSession.user_id == user_id, RefreshSession.token_hash == digest)
                .values(revoked_at=now)
            )
        await self._record_audit(
            session,
            tenant_id=tenant_id,
            actor_user_id=user_id,
            action="auth.logout",
            resource_type="session",
            details={"revoke_all": revoke_all},
        )
        await session.commit()
        AUTH_EVENTS_TOTAL.labels(event_type="logout", outcome="success").inc()
