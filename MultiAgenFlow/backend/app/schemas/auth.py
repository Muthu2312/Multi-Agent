"""Pydantic schemas for authentication, users, roles, tenants, and health endpoints."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, EmailStr, Field


class RegisterRequest(BaseModel):
    tenant_name: str = Field(min_length=2, max_length=200)
    tenant_slug: str = Field(min_length=2, max_length=120, pattern=r"^[a-z0-9-]+$")
    email: EmailStr
    password: str = Field(min_length=10, max_length=128)
    full_name: str = Field(min_length=2, max_length=200)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)
    tenant_slug: str | None = Field(default=None, max_length=120)


class RefreshRequest(BaseModel):
    refresh_token: str = Field(min_length=10)


class LogoutRequest(BaseModel):
    refresh_token: str | None = None
    revoke_all: bool = False


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int


class UserProfileResponse(BaseModel):
    id: str
    tenant_id: str
    tenant_name: str
    tenant_slug: str
    email: str
    full_name: str
    is_active: bool
    is_superuser: bool
    roles: list[str]
    permissions: list[str]
    last_login_at: datetime | None = None
    created_at: datetime


class AuthResponse(BaseModel):
    tokens: TokenResponse
    user: UserProfileResponse


class SessionInfoResponse(BaseModel):
    id: str
    token_family_id: str
    ip_address: str | None
    user_agent: str | None
    expires_at: datetime
    revoked_at: datetime | None
    created_at: datetime


class APIKeyCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    scopes: list[str] = Field(default_factory=lambda: ["agent:read", "workflow:read"])
    expires_in_days: int | None = Field(default=90, ge=1, le=365)


class APIKeyResponse(BaseModel):
    id: str
    name: str
    key_prefix: str
    scopes: list[str]
    expires_at: datetime | None
    revoked_at: datetime | None
    last_used_at: datetime | None
    created_at: datetime


class APIKeyCreateResponse(APIKeyResponse):
    raw_key: str


class RoleSummaryResponse(BaseModel):
    id: str
    name: str
    description: str
    is_system: bool
    permissions: list[str]


class ServiceProbeStatus(BaseModel):
    name: str
    healthy: bool
    detail: str


class HealthResponse(BaseModel):
    status: str
    app_name: str
    environment: str
    version: str
    services: list[ServiceProbeStatus]
    metadata: dict[str, Any] = Field(default_factory=dict)
