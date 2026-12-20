"""Phase M tests: MCP Document Intelligence tools via centralized MCP Gateway."""

from __future__ import annotations

import io
from unittest.mock import AsyncMock, patch

import pytest
from docx import Document as DocxDocument
from httpx import AsyncClient

from app.core.database import get_session_factory
from app.core.exceptions import NotFoundError
from app.mcp.gateway import invoke_tool_through_gateway
from app.models.agents import LLMProvider, ModelConfiguration
from app.services.llm_gateway import LLMCallResult


@pytest.fixture
def fake_store(monkeypatch: pytest.MonkeyPatch):
    store: dict[tuple[str, str], bytes] = {}

    def fake_put(*, bucket: str, object_key: str, data: bytes, content_type: str) -> None:
        store[(bucket, object_key)] = data

    def fake_get(*, bucket: str, object_key: str) -> bytes:
        return store[(bucket, object_key)]

    monkeypatch.setattr("app.api.v1.files.put_object_bytes", fake_put)
    monkeypatch.setattr("app.api.v1.files.get_object_bytes", fake_get)
    monkeypatch.setattr("app.files.pipeline.get_object_bytes", fake_get)
    monkeypatch.setattr("app.services.document_processing.extraction_service.put_object_bytes", fake_put)
    monkeypatch.setattr("app.mcp.doc_tools.get_object_bytes", fake_get)
    return store


async def _register(client: AsyncClient, slug: str, email: str) -> tuple[str, str, str]:
    resp = await client.post(
        "/api/v1/auth/register",
        json={
            "tenant_name": f"Org {slug}",
            "tenant_slug": slug,
            "email": email,
            "password": "StrongPassword!2026",
            "full_name": f"User {slug}",
        },
    )
    assert resp.status_code == 201
    data = resp.json()
    return data["tokens"]["access_token"], data["user"]["tenant_id"], data["user"]["id"]


async def test_mcp_document_intelligence_tools_and_isolation(
    test_client: AsyncClient,
    fake_store: dict[tuple[str, str], bytes],
) -> None:
    token_a, tenant_a, user_a = await _register(test_client, "mcp-doc-a", "mcpa@example.com")
    _token_b, tenant_b, user_b = await _register(test_client, "mcp-doc-b", "mcpb@example.com")
    hdr_a = {"Authorization": f"Bearer {token_a}"}

    ws_id = (await test_client.get("/api/v1/workspaces", headers=hdr_a)).json()[0]["id"]
    proj_id = (
        await test_client.post(
            "/api/v1/projects",
            headers=hdr_a,
            json={"workspace_id": ws_id, "name": "MCP Docs", "slug": "mcp-docs"},
        )
    ).json()["id"]

    doc_buf = io.BytesIO()
    docx = DocxDocument()
    docx.add_heading("Security Controls", level=1)
    docx.add_paragraph("All MCP document tools enforce tenant isolation.")
    tbl = docx.add_table(rows=2, cols=2)
    tbl.cell(0, 0).text = "Control"
    tbl.cell(0, 1).text = "Status"
    tbl.cell(1, 0).text = "RBAC"
    tbl.cell(1, 1).text = "Enforced"
    docx.save(doc_buf)

    up = await test_client.post(
        "/api/v1/documents/upload",
        headers=hdr_a,
        data={"workspace_id": ws_id, "project_id": proj_id, "process_async": "false"},
        files={
            "file": (
                "controls.docx",
                doc_buf.getvalue(),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert up.status_code == 201
    doc_id = (await test_client.get(f"/api/v1/documents?project_id={proj_id}", headers=hdr_a)).json()[0]["id"]

    factory = get_session_factory()
    async with factory() as session:
        prov = LLMProvider(
            tenant_id=tenant_a,
            name="MCP Gemini",
            provider_type="google_gemini",
            base_url="https://generativelanguage.googleapis.com",
            is_enabled=True,
        )
        session.add(prov)
        await session.flush()
        session.add(
            ModelConfiguration(
                tenant_id=tenant_a,
                provider_id=prov.id,
                model_name="gemini-2.5-flash",
                display_name="Gemini 2.5 Flash",
                model_type="chat",
                is_enabled=True,
            )
        )
        await session.commit()

        # 1. get_document_status
        st = await invoke_tool_through_gateway(
            session,
            tenant_id=tenant_a,
            workspace_id=ws_id,
            project_id=proj_id,
            tool_name="get_document_status",
            arguments={"document_id": doc_id},
            user_id=user_a,
        )
        assert st.status == "completed"
        assert st.output_payload_json["processing_status"] == "ready"
        assert "storage_key" not in st.output_payload_json

        # 2. get_extracted_content
        ext = await invoke_tool_through_gateway(
            session,
            tenant_id=tenant_a,
            workspace_id=ws_id,
            project_id=proj_id,
            tool_name="get_extracted_content",
            arguments={"document_id": doc_id, "include_doclang": True},
            user_id=user_a,
        )
        assert "Security Controls" in ext.output_payload_json["markdown"]
        assert "<doclang" in (ext.output_payload_json["doclang_xml"] or "")

        # 3. get_document_chunks
        chunks = await invoke_tool_through_gateway(
            session,
            tenant_id=tenant_a,
            workspace_id=ws_id,
            project_id=proj_id,
            tool_name="get_document_chunks",
            arguments={"document_id": doc_id, "element_type": "table"},
            user_id=user_a,
        )
        assert len(chunks.output_payload_json["chunks"]) == 1

        # 4. search_documents
        search = await invoke_tool_through_gateway(
            session,
            tenant_id=tenant_a,
            workspace_id=ws_id,
            project_id=proj_id,
            tool_name="search_documents",
            arguments={"query": "RBAC Enforced", "top_k": 3},
            user_id=user_a,
        )
        assert len(search.output_payload_json["results"]) >= 1

        # 5. query_documents
        with patch(
            "app.rag.rag_service.invoke_with_fallback",
            new=AsyncMock(
                return_value=LLMCallResult(
                    content="RBAC is Enforced [Source 1: controls.docx, Page N/A].",
                    prompt_tokens=60,
                    completion_tokens=15,
                    total_tokens=75,
                    estimated_cost_usd=0.0,
                    provider_name="MCP Gemini",
                    model_name="gemini-2.5-flash",
                )
            ),
        ):
            qdoc = await invoke_tool_through_gateway(
                session,
                tenant_id=tenant_a,
                workspace_id=ws_id,
                project_id=proj_id,
                tool_name="query_documents",
                arguments={"query": "Is RBAC enforced?"},
                user_id=user_a,
            )
            assert qdoc.output_payload_json["grounded"] is True
            assert "RBAC" in qdoc.output_payload_json["answer"]

        # 6. reprocess_document
        reproc = await invoke_tool_through_gateway(
            session,
            tenant_id=tenant_a,
            workspace_id=ws_id,
            project_id=proj_id,
            tool_name="reprocess_document",
            arguments={"document_id": doc_id, "process_async": False},
            user_id=user_a,
        )
        assert reproc.output_payload_json["status"] == "completed"

        # 7. Cross-tenant isolation blocked
        with pytest.raises(NotFoundError):
            await invoke_tool_through_gateway(
                session,
                tenant_id=tenant_b,
                workspace_id=ws_id,
                project_id=proj_id,
                tool_name="get_document_status",
                arguments={"document_id": doc_id},
                user_id=user_b,
            )
