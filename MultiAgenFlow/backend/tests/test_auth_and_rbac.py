"""Tests for authentication, JWT refresh token rotation, reuse detection, API keys, and RBAC."""

from __future__ import annotations

from httpx import AsyncClient


async def test_bootstrap_admin_login_and_me(test_client: AsyncClient) -> None:
    login_resp = await test_client.post(
        "/api/v1/auth/login",
        json={
            "email": "admin@multiagentflow.dev",
            "password": "ChangeMe!12345",
        },
    )
    assert login_resp.status_code == 200
    data = login_resp.json()
    access_token = data["tokens"]["access_token"]
    assert data["user"]["email"] == "admin@multiagentflow.dev"
    assert "super_admin" in data["user"]["roles"]
    assert "admin:manage" in data["user"]["permissions"]

    me_resp = await test_client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {access_token}"},
    )
    assert me_resp.status_code == 200
    assert me_resp.json()["tenant_slug"] == "default-org"


async def test_register_tenant_and_rbac_enforcement(test_client: AsyncClient) -> None:
    reg_resp = await test_client.post(
        "/api/v1/auth/register",
        json={
            "tenant_name": "Acme Robotics",
            "tenant_slug": "acme-robotics",
            "email": "owner@acme.example",
            "password": "StrongPassword!2026",
            "full_name": "Alice Owner",
        },
    )
    assert reg_resp.status_code == 201
    reg_data = reg_resp.json()
    assert reg_data["user"]["tenant_slug"] == "acme-robotics"
    assert "tenant_admin" in reg_data["user"]["roles"]
    assert "admin:manage" not in reg_data["user"]["permissions"]

    access_token = reg_data["tokens"]["access_token"]
    roles_resp = await test_client.get(
        "/api/v1/roles",
        headers={"Authorization": f"Bearer {access_token}"},
    )
    assert roles_resp.status_code == 200
    role_names = {r["name"] for r in roles_resp.json()}
    assert {"super_admin", "tenant_admin", "developer", "viewer"}.issubset(role_names)


async def test_refresh_token_rotation_and_reuse_detection(test_client: AsyncClient) -> None:
    login_resp = await test_client.post(
        "/api/v1/auth/login",
        json={
            "email": "admin@multiagentflow.dev",
            "password": "ChangeMe!12345",
        },
    )
    assert login_resp.status_code == 200
    token1_refresh = login_resp.json()["tokens"]["refresh_token"]

    # First refresh succeeds and rotates token
    refresh_resp = await test_client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": token1_refresh},
    )
    assert refresh_resp.status_code == 200
    token2_refresh = refresh_resp.json()["tokens"]["refresh_token"]
    assert token2_refresh != token1_refresh

    # Reusing already-rotated refresh token triggers family revocation
    reuse_resp = await test_client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": token1_refresh},
    )
    assert reuse_resp.status_code == 401
    assert reuse_resp.json()["error"]["code"] == "REFRESH_REUSE_DETECTED"

    # Subsequent attempt with token2 is also rejected because family was revoked
    after_reuse_resp = await test_client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": token2_refresh},
    )
    assert after_reuse_resp.status_code == 401


async def test_api_key_lifecycle_and_scoped_access(test_client: AsyncClient) -> None:
    reg_resp = await test_client.post(
        "/api/v1/auth/register",
        json={
            "tenant_name": "Beta AI",
            "tenant_slug": "beta-ai",
            "email": "dev@beta.example",
            "password": "StrongPassword!2026",
            "full_name": "Bob Dev",
        },
    )
    access_token = reg_resp.json()["tokens"]["access_token"]

    # Create API key scoped ONLY to agent:read (excludes user:read)
    create_key_resp = await test_client.post(
        "/api/v1/api-keys",
        headers={"Authorization": f"Bearer {access_token}"},
        json={"name": "CI Read Key", "scopes": ["agent:read"]},
    )
    assert create_key_resp.status_code == 201
    raw_key = create_key_resp.json()["raw_key"]
    key_id = create_key_resp.json()["id"]
    assert raw_key.startswith("maf_")

    # /auth/me works with X-API-Key
    me_resp = await test_client.get("/api/v1/auth/me", headers={"X-API-Key": raw_key})
    assert me_resp.status_code == 200
    assert me_resp.json()["permissions"] == ["agent:read"]

    # /roles requires user:read, so scoped API key gets 403
    roles_denied = await test_client.get("/api/v1/roles", headers={"X-API-Key": raw_key})
    assert roles_denied.status_code == 403

    # Revoke API key
    del_resp = await test_client.delete(
        f"/api/v1/api-keys/{key_id}",
        headers={"Authorization": f"Bearer {access_token}"},
    )
    assert del_resp.status_code == 204

    me_revoked = await test_client.get("/api/v1/auth/me", headers={"X-API-Key": raw_key})
    assert me_revoked.status_code == 401
