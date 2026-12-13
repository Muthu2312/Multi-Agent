"""Phase 3 tests: Model Providers, Credential Encryption, Agent Versioning, and Sandbox Execution."""

from __future__ import annotations

import json
import pytest
from httpx import AsyncClient


async def _register_org(client: AsyncClient, slug: str, email: str) -> str:
    resp = await client.post(
        "/api/v1/auth/register",
        json={
            "tenant_name": f"Org {slug}",
            "tenant_slug": slug,
            "email": email,
            "password": "StrongPassword!2026",
            "full_name": f"Admin {slug}",
        },
    )
    assert resp.status_code == 201
    return resp.json()["tokens"]["access_token"]


async def test_provider_encryption_ssrf_and_models(
    test_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    token = await _register_org(test_client, "prov-org", "p@prov.example")
    hdr = {"Authorization": f"Bearer {token}"}

    # SSRF block on cloud metadata IP
    ssrf = await test_client.post(
        "/api/v1/model-providers",
        headers=hdr,
        json={
            "name": "Bad SSRF",
            "provider_type": "openai_compatible",
            "base_url": "http://169.254.169.254/latest",
        },
    )
    assert ssrf.status_code == 400
    assert ssrf.json()["error"]["code"] == "SSRF_BLOCKED"

    # Create provider with secret API key -> response masks secret
    prov = await test_client.post(
        "/api/v1/model-providers",
        headers=hdr,
        json={
            "name": "Primary OpenAI",
            "provider_type": "openai",
            "api_key": "sk-proj-supersecretkey1234",
            "is_default": True,
        },
    )
    assert prov.status_code == 201
    pdata = prov.json()
    assert pdata["has_api_key"] is True
    assert pdata["key_hint"] == "sk-p...1234"
    assert "supersecretkey" not in prov.text

    # Add chat model config
    model_resp = await test_client.post(
        f"/api/v1/model-providers/{pdata['id']}/models",
        headers=hdr,
        json={
            "model_name": "gpt-4.1-mini",
            "display_name": "GPT-4.1 Mini",
            "model_type": "chat",
            "input_cost_per_1k": 0.0004,
            "output_cost_per_1k": 0.0016,
            "is_default": True,
        },
    )
    assert model_resp.status_code == 201

    # Mock httpx transport for provider connection probe
    class FakeResp:
        def raise_for_status(self):
            return None

        def json(self):
            return {"data": [{"id": "gpt-4.1-mini"}, {"id": "gpt-4.1"}]}

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def get(self, *args, **kwargs):
            return FakeResp()

    monkeypatch.setattr("app.services.llm_gateway.httpx.AsyncClient", FakeClient)
    test_conn = await test_client.post(
        f"/api/v1/model-providers/{pdata['id']}/test", headers=hdr
    )
    assert test_conn.status_code == 200
    assert test_conn.json()["healthy"] is True
    assert "gpt-4.1-mini" in test_conn.json()["discovered_models"]


async def test_gemini_interactions_url_normalization_and_parsing(
    test_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    token = await _register_org(test_client, "gemini-org", "g@gemini.example")
    hdr = {"Authorization": f"Bearer {token}"}

    prov = await test_client.post(
        "/api/v1/model-providers",
        headers=hdr,
        json={
            "name": "Gemini Interactions",
            "provider_type": "google_gemini",
            "base_url": "https://generativelanguage.googleapis.com/v1beta/interactions",
            "api_key": "AQ.TestFakeGeminiKey1234",
        },
    )
    assert prov.status_code == 201
    prov_id = prov.json()["id"]

    seen_urls: list[str] = []

    class FakeGeminiClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def get(self, url, **kwargs):
            seen_urls.append(url)

            class Resp:
                def raise_for_status(self):
                    return None

                def json(self):
                    return {"models": [{"name": "models/gemini-3.5-flash-lite"}]}

            return Resp()

    monkeypatch.setattr("app.services.llm_gateway.httpx.AsyncClient", FakeGeminiClient)
    res = await test_client.post(f"/api/v1/model-providers/{prov_id}/test", headers=hdr)
    assert res.status_code == 200
    assert res.json()["healthy"] is True
    assert seen_urls == ["https://generativelanguage.googleapis.com/v1beta/models"]
    assert "gemini-3.5-flash-lite" in res.json()["discovered_models"]


async def test_agent_lifecycle_versioning_and_sandbox_rag_execution(
    test_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Setup fake MinIO for file upload + KB attachment
    store: dict[tuple[str, str], bytes] = {}
    monkeypatch.setattr(
        "app.api.v1.files.put_object_bytes",
        lambda *, bucket, object_key, data, content_type: store.__setitem__((bucket, object_key), data),
    )
    monkeypatch.setattr(
        "app.files.pipeline.get_object_bytes",
        lambda *, bucket, object_key: store[(bucket, object_key)],
    )

    token = await _register_org(test_client, "agent-org", "a@agent.example")
    hdr = {"Authorization": f"Bearer {token}"}

    ws_id = (await test_client.get("/api/v1/workspaces", headers=hdr)).json()[0]["id"]
    proj_id = (
        await test_client.post(
            "/api/v1/projects",
            headers=hdr,
            json={"workspace_id": ws_id, "name": "Agent Ops", "slug": "agent-ops"},
        )
    ).json()["id"]

    # Upload policy doc & attach to KB
    up = await test_client.post(
        "/api/v1/files/upload",
        headers=hdr,
        data={"workspace_id": ws_id, "project_id": proj_id, "process_async": "false"},
        files={"file": ("sla.txt", b"Enterprise SLA guarantees 99.99% uptime and 15m response.", "text/plain")},
    )
    assert up.status_code == 201
    docs = (await test_client.get(f"/api/v1/documents?project_id={proj_id}", headers=hdr)).json()
    kb_id = (
        await test_client.post(
            "/api/v1/knowledge-bases",
            headers=hdr,
            json={
                "workspace_id": ws_id,
                "project_id": proj_id,
                "name": "SLA Docs",
                "description": "",
                "top_k": 3,
                "similarity_threshold": 0.0,
                "rerank_enabled": True,
            },
        )
    ).json()["id"]
    await test_client.post(
        f"/api/v1/knowledge-bases/{kb_id}/documents",
        headers=hdr,
        json={"document_ids": [docs[0]["id"]]},
    )

    # Create primary & fallback providers/models
    prov_id = (
        await test_client.post(
            "/api/v1/model-providers",
            headers=hdr,
            json={"name": "Local Ollama", "provider_type": "ollama", "base_url": "http://localhost:11434"},
        )
    ).json()["id"]
    primary_model_id = (
        await test_client.post(
            f"/api/v1/model-providers/{prov_id}/models",
            headers=hdr,
            json={"model_name": "llama3.2", "display_name": "Llama 3.2"},
        )
    ).json()["id"]
    fallback_model_id = (
        await test_client.post(
            f"/api/v1/model-providers/{prov_id}/models",
            headers=hdr,
            json={"model_name": "qwen2.5", "display_name": "Qwen 2.5"},
        )
    ).json()["id"]

    # Create RAG agent
    agent_resp = await test_client.post(
        "/api/v1/agents",
        headers=hdr,
        json={
            "workspace_id": ws_id,
            "project_id": proj_id,
            "name": "SLA Advisor",
            "slug": "sla-advisor",
            "description": "Answers SLA compliance questions",
            "agent_type": "rag",
            "config": {
                "system_instructions": "Cite SLA thresholds accurately.",
                "role_responsibilities": "Compliance assistant",
                "model_config_id": primary_model_id,
                "fallback_model_config_id": fallback_model_id,
                "knowledge_base_ids_json": [kb_id],
                "tool_permissions_json": ["search_knowledge"],
                "retry_config_json": {"max_retries": 0, "backoff_seconds": 0},
            },
        },
    )
    assert agent_resp.status_code == 201
    agent_id = agent_resp.json()["id"]
    assert agent_resp.json()["current_version"] == 1

    # Mock LLM HTTP calls: primary fails once, fallback succeeds -> verifies fallback & context framing
    seen_payloads: list[dict] = []

    class FakeLLMClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def post(self, url, json=None, **kwargs):
            seen_payloads.append(json)

            class Resp:
                def __init__(self, ok: bool, data: dict):
                    self._ok = ok
                    self._data = data

                def raise_for_status(self):
                    if not self._ok:
                        raise RuntimeError("primary overloaded")

                def json(self):
                    return self._data

            if json and json.get("model") == "llama3.2":
                return Resp(False, {})
            return Resp(
                True,
                {
                    "message": {"content": "Based on sla.txt, uptime SLA is 99.99%."},
                    "prompt_eval_count": 120,
                    "eval_count": 28,
                },
            )

    monkeypatch.setattr("app.services.llm_gateway.httpx.AsyncClient", FakeLLMClient)

    test_run = await test_client.post(
        f"/api/v1/agents/{agent_id}/test",
        headers=hdr,
        json={"input_payload": {"query": "What is the uptime SLA?"}},
    )
    assert test_run.status_code == 200
    run_data = test_run.json()
    assert run_data["status"] == "completed"
    assert "99.99%" in run_data["output_payload_json"]["answer"]
    assert run_data["output_payload_json"]["model"] == "qwen2.5"
    assert run_data["total_tokens"] == 148
    assert run_data["context_summary_json"]["rag_hits"] >= 1
    assert any("<untrusted_context" in json.dumps(p) for p in seen_payloads)

    # Publish v1, then edit -> automatically creates immutable v2 draft
    pub = await test_client.post(f"/api/v1/agents/{agent_id}/publish", headers=hdr)
    assert pub.status_code == 200
    assert pub.json()["status"] == "published"
    assert pub.json()["published_version"] == 1

    upd = await test_client.patch(
        f"/api/v1/agents/{agent_id}",
        headers=hdr,
        json={
            "config": {
                "system_instructions": "Updated v2 instructions.",
                "model_config_id": primary_model_id,
            }
        },
    )
    assert upd.status_code == 200
    assert upd.json()["current_version"] == 2

    versions = (await test_client.get(f"/api/v1/agents/{agent_id}/versions", headers=hdr)).json()
    assert len(versions) == 2

    # Clone agent
    cloned = await test_client.post(
        f"/api/v1/agents/{agent_id}/clone",
        headers=hdr,
        json={"name": "SLA Advisor Copy", "slug": "sla-advisor-copy"},
    )
    assert cloned.status_code == 201
    assert cloned.json()["slug"] == "sla-advisor-copy"

    # Cross-tenant isolation check
    other_token = await _register_org(test_client, "other-agent-org", "o@other.example")
    denied = await test_client.get(
        f"/api/v1/agents/{agent_id}",
        headers={"Authorization": f"Bearer {other_token}"},
    )
    assert denied.status_code == 404
