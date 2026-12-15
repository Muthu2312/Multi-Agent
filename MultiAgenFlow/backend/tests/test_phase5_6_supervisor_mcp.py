"""Phase 5 & 6 tests: Supervisor-Worker orchestration, safe Replay, and Centralized MCP Gateway."""

from __future__ import annotations

import sys
from pathlib import Path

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


async def test_mcp_gateway_security_builtin_and_real_stdio_discovery(
    test_client: AsyncClient,
    tmp_path: Path,
) -> None:
    token = await _register_org(test_client, "mcp-org", "mcp@org.example")
    hdr = {"Authorization": f"Bearer {token}"}
    ws_id = (await test_client.get("/api/v1/workspaces", headers=hdr)).json()[0]["id"]
    proj_id = (
        await test_client.post(
            "/api/v1/projects",
            headers=hdr,
            json={"workspace_id": ws_id, "name": "MCP Hub", "slug": "mcp-hub"},
        )
    ).json()["id"]

    # SSRF URL block
    bad_http = await test_client.post(
        "/api/v1/mcp-servers",
        headers=hdr,
        json={
            "workspace_id": ws_id,
            "project_id": proj_id,
            "name": "Bad SSRF MCP",
            "slug": "bad-ssrf",
            "transport": "streamable_http",
            "server_url": "http://169.254.169.254/mcp",
        },
    )
    assert bad_http.status_code == 400
    assert bad_http.json()["error"]["code"] == "SSRF_BLOCKED"

    # Disallowed stdio executable block
    bad_stdio = await test_client.post(
        "/api/v1/mcp-servers",
        headers=hdr,
        json={
            "workspace_id": ws_id,
            "project_id": proj_id,
            "name": "Bad Shell MCP",
            "slug": "bad-shell",
            "transport": "stdio",
            "stdio_command": "bash",
            "stdio_args_json": ["-c", "echo pwned"],
        },
    )
    assert bad_stdio.status_code == 400
    assert bad_stdio.json()["error"]["code"] == "STDIO_COMMAND_BLOCKED"

    # Built-in tools work through Gateway and write audit records
    calc_resp = await test_client.post(
        f"/api/v1/tools/builtin/calculate/test?workspace_id={ws_id}&project_id={proj_id}",
        headers=hdr,
        json={"arguments": {"expression": "12750 * 1.08"}},
    )
    assert calc_resp.status_code == 200
    assert calc_resp.json()["output_payload_json"]["result"] == pytest.approx(13770.0)

    # Write a real minimal MCP FastMCP stdio server script and connect over official MCP SDK
    mcp_script = tmp_path / "echo_mcp.py"
    mcp_script.write_text(
        "from mcp.server.fastmcp import FastMCP\n"
        "mcp = FastMCP('TestEchoServer')\n"
        "@mcp.tool()\n"
        "def multiply_numbers(a: int, b: int) -> int:\n"
        "    return a * b\n"
        "if __name__ == '__main__':\n"
        "    mcp.run(transport='stdio')\n",
        encoding="utf-8",
    )

    srv_resp = await test_client.post(
        "/api/v1/mcp-servers",
        headers=hdr,
        json={
            "workspace_id": ws_id,
            "project_id": proj_id,
            "name": "Local Echo MCP",
            "slug": "local-echo-mcp",
            "transport": "stdio",
            "stdio_command": sys.executable,
            "stdio_args_json": [str(mcp_script)],
            "auth_type": "bearer",
            "credentials_secret": "mcp_secret_token_9999",
            "requires_approval": True,
        },
    )
    assert srv_resp.status_code == 201
    srv_data = srv_resp.json()
    assert srv_data["has_credentials"] is True
    assert srv_data["credential_hint"] == "mcp_...9999"
    assert "mcp_secret_token_9999" not in srv_resp.text
    srv_id = srv_data["id"]

    # Discover tools from live MCP stdio server
    disc = await test_client.post(f"/api/v1/mcp-servers/{srv_id}/discover", headers=hdr)
    assert disc.status_code == 200
    assert disc.json()["healthy"] is True
    assert disc.json()["discovered_tools_count"] == 1

    tools = (await test_client.get(f"/api/v1/mcp-tools?server_id={srv_id}", headers=hdr)).json()
    assert len(tools) == 1
    tool_id = tools[0]["id"]
    assert tools[0]["name"] == "multiply_numbers"

    # Approval gate blocks unapproved execution
    denied = await test_client.post(
        f"/api/v1/mcp-tools/{tool_id}/test",
        headers=hdr,
        json={"arguments": {"a": 6, "b": 7}, "approval_granted": False},
    )
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "TOOL_APPROVAL_REQUIRED"

    # Approved invocation succeeds over real MCP stdio transport
    ok_call = await test_client.post(
        f"/api/v1/mcp-tools/{tool_id}/test",
        headers=hdr,
        json={"arguments": {"a": 6, "b": 7}, "approval_granted": True},
    )
    assert ok_call.status_code == 200
    assert ok_call.json()["status"] == "completed"
    assert ok_call.json()["output_payload_json"]["content"][0]["text"] == "42"

    # Tool execution audit log recorded calculate + pending_approval + completed
    history = (
        await test_client.get(f"/api/v1/tool-executions?project_id={proj_id}", headers=hdr)
    ).json()
    assert len(history) == 3

    # Cross-tenant isolation check
    other_token = await _register_org(test_client, "intruder-mcp", "x@mcp.example")
    assert (
        await test_client.post(
            f"/api/v1/mcp-servers/{srv_id}/discover",
            headers={"Authorization": f"Bearer {other_token}"},
        )
    ).status_code == 404


async def test_supervisor_worker_orchestration_and_safe_replay(
    test_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    token = await _register_org(test_client, "sup-org", "sup@org.example")
    hdr = {"Authorization": f"Bearer {token}"}
    ws_id = (await test_client.get("/api/v1/workspaces", headers=hdr)).json()[0]["id"]
    proj_id = (
        await test_client.post(
            "/api/v1/projects",
            headers=hdr,
            json={"workspace_id": ws_id, "name": "Supervisor Ops", "slug": "sup-ops"},
        )
    ).json()["id"]

    prov_id = (
        await test_client.post(
            "/api/v1/model-providers",
            headers=hdr,
            json={"name": "Local Ollama", "provider_type": "ollama", "base_url": "http://localhost:11434"},
        )
    ).json()["id"]
    model_id = (
        await test_client.post(
            "/api/v1/model-providers/{}/models".format(prov_id),
            headers=hdr,
            json={"model_name": "llama3.2", "display_name": "Llama 3.2"},
        )
    ).json()["id"]

    async def _create_agent(name: str, slug: str, atype: str) -> str:
        r = await test_client.post(
            "/api/v1/agents",
            headers=hdr,
            json={
                "workspace_id": ws_id,
                "project_id": proj_id,
                "name": name,
                "slug": slug,
                "description": "",
                "agent_type": atype,
                "config": {"model_config_id": model_id, "system_instructions": f"Act as {name}"},
            },
        )
        assert r.status_code == 201
        return r.json()["id"]

    sup_id = await _create_agent("Supervisor Lead", "sup-lead", "supervisor")
    w1_id = await _create_agent("Research Worker", "res-worker", "research")
    w2_id = await _create_agent("Validation Worker", "val-worker", "validation")

    class FakeLLM:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def post(self, url, json=None, **kwargs):
            class Resp:
                def raise_for_status(self):
                    return None

                def json(self):
                    return {
                        "message": {"content": "Delegated synthesis complete."},
                        "prompt_eval_count": 30,
                        "eval_count": 10,
                    }

            return Resp()

    monkeypatch.setattr("app.services.llm_gateway.httpx.AsyncClient", FakeLLM)

    wf = await test_client.post(
        "/api/v1/workflows",
        headers=hdr,
        json={
            "workspace_id": ws_id,
            "project_id": proj_id,
            "name": "Supervisor Flow",
            "slug": "supervisor-flow",
            "graph": {
                "nodes": [
                    {"node_key": "start_1", "node_type": "start", "label": "Start"},
                    {
                        "node_key": "sup_1",
                        "node_type": "supervisor",
                        "label": "Supervisor",
                        "config_json": {
                            "agent_id": sup_id,
                            "worker_agent_ids": [w1_id, w2_id],
                            "delegation_mode": "sequential",
                            "max_handoffs": 2,
                        },
                    },
                    {
                        "node_key": "tool_1",
                        "node_type": "mcp_tool",
                        "label": "Calculate Tax",
                        "config_json": {
                            "tool_name": "calculate",
                            "arguments": {"expression": "100 * 1.08"},
                        },
                    },
                    {"node_key": "end_1", "node_type": "end", "label": "End"},
                ],
                "edges": [
                    {"edge_key": "e1", "source_node_key": "start_1", "target_node_key": "sup_1"},
                    {"edge_key": "e2", "source_node_key": "sup_1", "target_node_key": "tool_1"},
                    {"edge_key": "e3", "source_node_key": "tool_1", "target_node_key": "end_1"},
                ],
            },
        },
    )
    wf_id = wf.json()["id"]

    ex = await test_client.post(
        f"/api/v1/workflows/{wf_id}/execute",
        headers=hdr,
        json={"input_payload": {"query": "Audit invoice"}},
    )
    assert ex.status_code == 202
    ex_data = ex.json()
    assert ex_data["status"] == "completed"
    # 1 supervisor + 2 workers * 40 tokens = 120 tokens
    assert ex_data["total_tokens"] == 120
    sup_step = next(s for s in ex_data["steps"] if s["node_key"] == "sup_1")
    assert sup_step["output_payload_json"]["handoff_count"] == 2

    # Replay with allow_side_effects=False skips external mcp_tool execution safely
    replay = await test_client.post(
        f"/api/v1/executions/{ex_data['id']}/replay",
        headers=hdr,
        json={"allow_side_effects": False},
    )
    assert replay.status_code == 200
    r_data = replay.json()
    assert r_data["status"] == "completed"
    tool_step = next(s for s in r_data["steps"] if s["node_key"] == "tool_1")
    assert tool_step["output_payload_json"]["skipped_replay_side_effect"] is True

    # Download execution report
    rep = await test_client.get(f"/api/v1/executions/{ex_data['id']}/report", headers=hdr)
    assert rep.status_code == 200
    assert "# Execution Report:" in rep.json()["markdown"]


async def test_streamable_http_uses_timedelta_timeout(monkeypatch) -> None:
    from contextlib import asynccontextmanager
    from datetime import timedelta
    from types import SimpleNamespace
    from app.mcp import gateway

    captured: dict = {}

    @asynccontextmanager
    async def fake_streamable(url: str, headers=None, timeout=None):
        captured["url"] = url
        captured["timeout"] = timeout
        yield ("r", "w", None)

    class FakeSession:
        def __init__(self, r, w):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def initialize(self):
            return None

    monkeypatch.setattr(gateway, "streamablehttp_client", fake_streamable)
    monkeypatch.setattr(gateway, "ClientSession", FakeSession)
    srv = SimpleNamespace(
        transport="streamable_http",
        server_url="https://mcp.deepwiki.com/mcp",
        timeout_seconds=15,
        auth_type="none",
        encrypted_credentials="",
    )
    res = await gateway._with_mcp_session(srv, lambda _sess: gateway.asyncio.sleep(0, result="ok"))
    assert res == "ok"
    assert isinstance(captured["timeout"], timedelta)
    assert captured["timeout"] == timedelta(seconds=15)
