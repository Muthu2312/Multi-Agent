"""Phase 4 tests: Workflow validation, LangGraph compilation, HITL approvals, idempotency, and rollback."""

from __future__ import annotations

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


async def test_workflow_validation_cycle_and_ssrf_guards(test_client: AsyncClient) -> None:
    token = await _register_org(test_client, "wf-val-org", "wf@val.example")
    hdr = {"Authorization": f"Bearer {token}"}
    ws_id = (await test_client.get("/api/v1/workspaces", headers=hdr)).json()[0]["id"]
    proj_id = (
        await test_client.post(
            "/api/v1/projects",
            headers=hdr,
            json={"workspace_id": ws_id, "name": "WF Val", "slug": "wf-val"},
        )
    ).json()["id"]

    # Create cyclic graph with cycle_policy="disallow" + SSRF URL in api_request
    wf = await test_client.post(
        "/api/v1/workflows",
        headers=hdr,
        json={
            "workspace_id": ws_id,
            "project_id": proj_id,
            "name": "Cyclic Graph",
            "slug": "cyclic-graph",
            "graph": {
                "cycle_policy": "disallow",
                "nodes": [
                    {"node_key": "start_1", "node_type": "start", "label": "Start"},
                    {"node_key": "a", "node_type": "data_transformation", "label": "Step A"},
                    {
                        "node_key": "b",
                        "node_type": "api_request",
                        "label": "Bad API",
                        "config_json": {"url": "http://169.254.169.254/latest"},
                    },
                    {"node_key": "end_1", "node_type": "end", "label": "End"},
                ],
                "edges": [
                    {"edge_key": "e1", "source_node_key": "start_1", "target_node_key": "a"},
                    {"edge_key": "e2", "source_node_key": "a", "target_node_key": "b"},
                    {"edge_key": "e3", "source_node_key": "b", "target_node_key": "a"},
                    {"edge_key": "e4", "source_node_key": "b", "target_node_key": "end_1"},
                ],
            },
        },
    )
    assert wf.status_code == 201
    wf_id = wf.json()["id"]

    val = await test_client.post(f"/api/v1/workflows/{wf_id}/validate", headers=hdr)
    assert val.status_code == 200
    assert val.json()["valid"] is False
    codes = {i["code"] for i in val.json()["issues"]}
    assert "CYCLE_DISALLOWED" in codes
    assert "INVALID_API_URL" in codes


async def test_langgraph_multi_agent_rag_branching_hitl_and_rollback(
    test_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Fake MinIO
    store: dict[tuple[str, str], bytes] = {}
    monkeypatch.setattr(
        "app.api.v1.files.put_object_bytes",
        lambda *, bucket, object_key, data, content_type: store.__setitem__((bucket, object_key), data),
    )
    monkeypatch.setattr(
        "app.files.pipeline.get_object_bytes",
        lambda *, bucket, object_key: store[(bucket, object_key)],
    )

    token = await _register_org(test_client, "wf-exec-org", "exec@wf.example")
    hdr = {"Authorization": f"Bearer {token}"}
    ws_id = (await test_client.get("/api/v1/workspaces", headers=hdr)).json()[0]["id"]
    proj_id = (
        await test_client.post(
            "/api/v1/projects",
            headers=hdr,
            json={"workspace_id": ws_id, "name": "Orchestration", "slug": "orchestration"},
        )
    ).json()["id"]

    # Upload document & create KB
    await test_client.post(
        "/api/v1/files/upload",
        headers=hdr,
        data={"workspace_id": ws_id, "project_id": proj_id, "process_async": "false"},
        files={"file": ("contract.txt", b"Vendor SLA: Maximum liability is $50,000.", "text/plain")},
    )
    docs = (await test_client.get(f"/api/v1/documents?project_id={proj_id}", headers=hdr)).json()
    kb_id = (
        await test_client.post(
            "/api/v1/knowledge-bases",
            headers=hdr,
            json={
                "workspace_id": ws_id,
                "project_id": proj_id,
                "name": "Contracts KB",
                "description": "",
                "top_k": 2,
                "similarity_threshold": 0.0,
            },
        )
    ).json()["id"]
    await test_client.post(
        f"/api/v1/knowledge-bases/{kb_id}/documents",
        headers=hdr,
        json={"document_ids": [docs[0]["id"]]},
    )

    # Provider + Model + Agent
    prov_id = (
        await test_client.post(
            "/api/v1/model-providers",
            headers=hdr,
            json={"name": "Local Ollama", "provider_type": "ollama", "base_url": "http://localhost:11434"},
        )
    ).json()["id"]
    model_id = (
        await test_client.post(
            f"/api/v1/model-providers/{prov_id}/models",
            headers=hdr,
            json={"model_name": "llama3.2", "display_name": "Llama 3.2"},
        )
    ).json()["id"]

    agent_id = (
        await test_client.post(
            "/api/v1/agents",
            headers=hdr,
            json={
                "workspace_id": ws_id,
                "project_id": proj_id,
                "name": "Contract Reviewer",
                "slug": "contract-reviewer",
                "description": "",
                "agent_type": "document_analysis",
                "config": {
                    "model_config_id": model_id,
                    "knowledge_base_ids_json": [kb_id],
                    "system_instructions": "Summarize liability clauses.",
                },
            },
        )
    ).json()["id"]

    class FakeLLMClient:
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
                        "message": {"content": "Liability cap verified at $50,000."},
                        "prompt_eval_count": 80,
                        "eval_count": 20,
                    }

            return Resp()

    monkeypatch.setattr("app.services.llm_gateway.httpx.AsyncClient", FakeLLMClient)

    # Create LangGraph workflow:
    # start -> kb_retrieve -> reviewer_agent -> branch (risk == high -> hitl_gate -> transform -> end)
    wf_resp = await test_client.post(
        "/api/v1/workflows",
        headers=hdr,
        json={
            "workspace_id": ws_id,
            "project_id": proj_id,
            "name": "Contract Compliance Flow",
            "slug": "contract-compliance-flow",
            "graph": {
                "max_iterations": 15,
                "cycle_policy": "disallow",
                "nodes": [
                    {"node_key": "start_1", "node_type": "start", "label": "Start"},
                    {
                        "node_key": "rag_1",
                        "node_type": "knowledge_retrieval",
                        "label": "Fetch Contract",
                        "config_json": {"knowledge_base_id": kb_id, "query_template": "{{inputs.query}}"},
                    },
                    {
                        "node_key": "agent_1",
                        "node_type": "agent",
                        "label": "Contract Reviewer",
                        "config_json": {"agent_id": agent_id},
                    },
                    {
                        "node_key": "branch_1",
                        "node_type": "conditional_branch",
                        "label": "Risk Gate",
                    },
                    {
                        "node_key": "hitl_1",
                        "node_type": "human_approval",
                        "label": "Legal Sign-Off",
                        "config_json": {"prompt": "Approve high-risk contract report?"},
                    },
                    {
                        "node_key": "code_1",
                        "node_type": "code_execution",
                        "label": "Low Risk Calc",
                        "config_json": {"expression": "{'risk_score': 10}"},
                    },
                    {
                        "node_key": "transform_1",
                        "node_type": "data_transformation",
                        "label": "Format Output",
                        "config_json": {
                            "mapping": {
                                "summary": "{{nodes.agent_1.answer}}",
                                "approved_note": "{{context.approval_comment}}",
                            }
                        },
                    },
                    {"node_key": "end_1", "node_type": "end", "label": "End"},
                ],
                "edges": [
                    {"edge_key": "e1", "source_node_key": "start_1", "target_node_key": "rag_1"},
                    {
                        "edge_key": "e2",
                        "source_node_key": "rag_1",
                        "target_node_key": "agent_1",
                        "input_mapping_json": {"query": "{{inputs.query}}"},
                    },
                    {"edge_key": "e3", "source_node_key": "agent_1", "target_node_key": "branch_1"},
                    {
                        "edge_key": "e4",
                        "source_node_key": "branch_1",
                        "target_node_key": "hitl_1",
                        "condition_expr": "risk == high",
                    },
                    {
                        "edge_key": "e5",
                        "source_node_key": "branch_1",
                        "target_node_key": "code_1",
                        "condition_expr": "default",
                    },
                    {"edge_key": "e6", "source_node_key": "hitl_1", "target_node_key": "transform_1"},
                    {"edge_key": "e7", "source_node_key": "code_1", "target_node_key": "transform_1"},
                    {"edge_key": "e8", "source_node_key": "transform_1", "target_node_key": "end_1"},
                ],
            },
        },
    )
    assert wf_resp.status_code == 201
    wf_id = wf_resp.json()["id"]

    pub = await test_client.post(f"/api/v1/workflows/{wf_id}/publish", headers=hdr)
    assert pub.status_code == 200
    assert pub.json()["status"] == "published"

    # Execute with Idempotency-Key and risk=high -> pauses at hitl_1
    exec_resp = await test_client.post(
        f"/api/v1/workflows/{wf_id}/execute",
        headers={**hdr, "Idempotency-Key": "idem-run-001"},
        json={"input_payload": {"query": "What is the liability cap?", "risk": "high"}},
    )
    assert exec_resp.status_code == 202
    ex_data = exec_resp.json()
    assert ex_data["status"] == "waiting_approval"
    assert len(ex_data["checkpoints"]) >= 3
    ex_id = ex_data["id"]

    # Idempotency check: same key returns same execution without creating duplicate
    dup_resp = await test_client.post(
        f"/api/v1/workflows/{wf_id}/execute",
        headers={**hdr, "Idempotency-Key": "idem-run-001"},
        json={"input_payload": {"query": "What is the liability cap?", "risk": "high"}},
    )
    assert dup_resp.json()["id"] == ex_id

    # Approve HITL gate -> resumes LangGraph from checkpoint to completion
    app_resp = await test_client.post(
        f"/api/v1/executions/{ex_id}/approve",
        headers=hdr,
        json={"approved": True, "comment": "Signed off by Legal"},
    )
    assert app_resp.status_code == 200
    done = app_resp.json()
    assert done["status"] == "completed"
    assert done["total_tokens"] == 100
    assert done["output_payload_json"]["summary"] == "Liability cap verified at $50,000."
    assert done["output_payload_json"]["approved_note"] == "Signed off by Legal"

    # Edit published workflow -> auto-bumps to v2, then rollback to v1 -> creates v3
    upd = await test_client.patch(
        f"/api/v1/workflows/{wf_id}",
        headers=hdr,
        json={
            "graph": {
                "nodes": [
                    {"node_key": "start_1", "node_type": "start", "label": "Start"},
                    {"node_key": "end_1", "node_type": "end", "label": "End"},
                ],
                "edges": [
                    {"edge_key": "e1", "source_node_key": "start_1", "target_node_key": "end_1"}
                ],
            }
        },
    )
    assert upd.json()["current_version"] == 2

    rb = await test_client.post(
        f"/api/v1/workflows/{wf_id}/rollback",
        headers=hdr,
        json={"version_number": 1},
    )
    assert rb.status_code == 200
    assert rb.json()["current_version"] == 3
    assert len(rb.json()["active_version"]["nodes"]) == 8

    # Cross-tenant isolation check
    other_token = await _register_org(test_client, "intruder-wf", "i@wf.example")
    assert (
        await test_client.get(
            f"/api/v1/executions/{ex_id}",
            headers={"Authorization": f"Bearer {other_token}"},
        )
    ).status_code == 404
