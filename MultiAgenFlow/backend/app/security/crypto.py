"""Cryptographic utilities: Argon2id password hashing, JWT issuance, and token hashing."""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

from app.core.config import get_settings
from app.core.exceptions import AuthenticationError

_password_hasher = PasswordHasher(
    time_cost=2,
    memory_cost=65536,
    parallelism=2,
)


def hash_password(plain_password: str) -> str:
    """Hash a plaintext password using Argon2id."""
    return _password_hasher.hash(plain_password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Verify a plaintext password against an Argon2id hash."""
    try:
        return _password_hasher.verify(password_hash, plain_password)
    except VerifyMismatchError:
        return False


def hash_token(raw_token: str) -> str:
    """Compute deterministic SHA-256 hex digest for refresh tokens and API keys."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def generate_api_key() -> tuple[str, str, str]:
    """Generate a prefixed API key returning (raw_key, key_prefix, key_hash)."""
    secret_part = secrets.token_urlsafe(32)
    raw_key = f"maf_{secret_part}"
    prefix = raw_key[:12]
    return raw_key, prefix, hash_token(raw_key)


def create_access_token(
    *,
    user_id: str,
    tenant_id: str,
    email: str,
    roles: list[str],
    permissions: list[str],
) -> tuple[str, int]:
    """Create a short-lived signed JWT access token. Returns (token, expires_in_seconds)."""
    settings = get_settings()
    now = datetime.now(timezone.utc)
    expires_delta = timedelta(minutes=settings.access_token_expire_minutes)
    exp = now + expires_delta

    payload = {
        "sub": user_id,
        "tid": tenant_id,
        "email": email,
        "roles": roles,
        "perms": permissions,
        "type": "access",
        "jti": str(uuid.uuid4()),
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }
    token = jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)
    return token, int(expires_delta.total_seconds())


def create_refresh_token(
    *,
    user_id: str,
    tenant_id: str,
    family_id: str | None = None,
) -> tuple[str, str, str, datetime]:
    """Create a rotating refresh token. Returns (raw_token, jti, family_id, expires_at)."""
    settings = get_settings()
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(days=settings.refresh_token_expire_days)
    jti = str(uuid.uuid4())
    fam = family_id or str(uuid.uuid4())

    payload = {
        "sub": user_id,
        "tid": tenant_id,
        "fam": fam,
        "jti": jti,
        "type": "refresh",
        "iat": int(now.timestamp()),
        "exp": int(expires_at.timestamp()),
    }
    token = jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)
    return token, jti, fam, expires_at


def decode_token(token: str, expected_type: str = "access") -> dict[str, Any]:
    """Decode and validate a JWT token's signature, expiry, and token type."""
    settings = get_settings()
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret_key,
            algorithms=[settings.jwt_algorithm],
        )
    except jwt.ExpiredSignatureError as exc:
        raise AuthenticationError("Token has expired.", code="TOKEN_EXPIRED") from exc
    except jwt.InvalidTokenError as exc:
        raise AuthenticationError("Invalid authentication token.", code="INVALID_TOKEN") from exc

    if payload.get("type") != expected_type:
        raise AuthenticationError("Unexpected token type.", code="INVALID_TOKEN_TYPE")
    return payload
