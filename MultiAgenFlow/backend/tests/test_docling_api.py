"""Phase K API tests: document details, status, extraction, paginated chunks, reprocess, delete, and RAG."""

from __future__ import annotations

import io
from unittest.mock import AsyncMock, patch

import pytest
from docx import Document as DocxDocument
from httpx import AsyncClient

from app.core.database import get_session_factory
from app.models.agents import LLMProvider, ModelConfiguration
from app.services.llm_gateway import LLMCallResult


@pytest.fixture
def fake_object_store(monkeypatch: pytest.MonkeyPatch):
    store: dict[tuple[str, str], bytes] = {}

    def fake_put(*, bucket: str, object_key: str, data: bytes, content_type: str) -> None:
        store[(bucket, object_key)] = data

    def fake_get(*, bucket: str, object_key: str) -> bytes:
        return store[(bucket, object_key)]

    def fake_delete(*, bucket: str, object_key: str) -> None:
        store.pop((bucket, object_key), None)

    monkeypatch.setattr("app.api.v1.files.put_object_bytes", fake_put)
    monkeypatch.setattr("app.api.v1.files.get_object_bytes", fake_get)
    monkeypatch.setattr("app.api.v1.files.delete_object", fake_delete)
    monkeypatch.setattr("app.files.pipeline.get_object_bytes", fake_get)
    monkeypatch.setattr("app.services.document_processing.extraction_service.put_object_bytes", fake_put)
    return store


def _rich_docx_bytes() -> bytes:
    doc = DocxDocument()
    doc.add_heading("Deployment Architecture", level=1)
    doc.add_paragraph("PostgreSQL pgvector stores 384-d embeddings with HNSW indexing.")
    tbl = doc.add_table(rows=2, cols=3)
    tbl.cell(0, 0).text = "Service"
    tbl.cell(0, 1).text = "Runtime"
    tbl.cell(0, 2).text = "Port"
    tbl.cell(1, 0).text = "Granite Docling Worker"
    tbl.cell(1, 1).text = "Celery"
    tbl.cell(1, 2).text = "N/A"
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


async def _register(client: AsyncClient, slug: str, email: str) -> tuple[str, str]:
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
    return data["tokens"]["access_token"], data["user"]["tenant_id"]


async def test_phase_k_document_intelligence_and_rag_endpoints(
    test_client: AsyncClient,
    fake_object_store: dict[tuple[str, str], bytes],
) -> None:
    token_a, tenant_a = await _register(test_client, "api-k-alpha", "ak@example.com")
    token_b, _ = await _register(test_client, "api-k-beta", "bk@example.com")
    hdr_a = {"Authorization": f"Bearer {token_a}"}
    hdr_b = {"Authorization": f"Bearer {token_b}"}

    ws_id = (await test_client.get("/api/v1/workspaces", headers=hdr_a)).json()[0]["id"]
    proj_id = (
        await test_client.post(
            "/api/v1/projects",
            headers=hdr_a,
            json={"workspace_id": ws_id, "name": "DocInt", "slug": "docint"},
        )
    ).json()["id"]

    # 1. Upload via /api/v1/documents/upload
    up = await test_client.post(
        "/api/v1/documents/upload",
        headers=hdr_a,
        data={"workspace_id": ws_id, "project_id": proj_id, "process_async": "false"},
        files={
            "file": (
                "architecture.docx",
                _rich_docx_bytes(),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert up.status_code == 201, up.text
    assert up.json()["processing_status"] == "ready"

    docs = (await test_client.get(f"/api/v1/documents?project_id={proj_id}", headers=hdr_a)).json()
    assert len(docs) == 1
    doc_id = docs[0]["id"]

    # 2. Detail + Status endpoints
    detail = await test_client.get(f"/api/v1/documents/{doc_id}", headers=hdr_a)
    assert detail.status_code == 200
    assert detail.json()["table_count"] == 1
    assert detail.json()["artifact_key"]

    status_resp = await test_client.get(f"/api/v1/documents/{doc_id}/status", headers=hdr_a)
    assert status_resp.status_code == 200
    assert status_resp.json()["processing_status"] == "ready"
    assert status_resp.json()["current_stage"] == "MARK_AS_READY"
    assert status_resp.json()["metrics_json"]["tables"] == 1

    # 3. Extraction payload (Markdown, DocLang, Elements, Tables)
    ext_resp = await test_client.get(
        f"/api/v1/documents/{doc_id}/extraction?include_doclang=true", headers=hdr_a
    )
    assert ext_resp.status_code == 200
    ext_body = ext_resp.json()
    assert "Granite Docling Worker" in ext_body["markdown"]
    assert "<doclang" in (ext_body["doclang_xml"] or "")
    assert len(ext_body["tables"]) == 1
    assert ext_body["tables"][0]["table"]["headers"] == ["Service", "Runtime", "Port"]

    # 4. Paginated & filtered chunks
    tbl_chunks = await test_client.get(
        f"/api/v1/documents/{doc_id}/chunks?element_type=table&limit=5&offset=0", headers=hdr_a
    )
    assert tbl_chunks.status_code == 200
    assert tbl_chunks.headers.get("X-Total-Count") == "1"
    assert len(tbl_chunks.json()) == 1
    assert tbl_chunks.json()[0]["element_type"] == "table"

    # 5. Tenant isolation check (Tenant B gets 404 on every endpoint)
    for path in (
        f"/api/v1/documents/{doc_id}",
        f"/api/v1/documents/{doc_id}/status",
        f"/api/v1/documents/{doc_id}/extraction",
        f"/api/v1/documents/{doc_id}/chunks",
    ):
        assert (await test_client.get(path, headers=hdr_b)).status_code == 404
    assert (await test_client.delete(f"/api/v1/documents/{doc_id}", headers=hdr_b)).status_code == 404

    # 6. /api/v1/rag/retrieve and /api/v1/rag/query
    retrieve_resp = await test_client.post(
        "/api/v1/rag/retrieve",
        headers=hdr_a,
        json={"query": "Granite Docling Worker Celery", "project_id": proj_id, "top_k": 3},
    )
    assert retrieve_resp.status_code == 200
    assert len(retrieve_resp.json()["citations"]) >= 1

    # Seed chat model for Tenant A and test /api/v1/rag/query
    factory = get_session_factory()
    async with factory() as session:
        prov = LLMProvider(
            tenant_id=tenant_a,
            name="Test Gemini",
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

    with patch(
        "app.rag.rag_service.invoke_with_fallback",
        new=AsyncMock(
            return_value=LLMCallResult(
                content="Granite Docling Worker runs on Celery [Source 1: architecture.docx, Page N/A].",
                prompt_tokens=90,
                completion_tokens=18,
                total_tokens=108,
                estimated_cost_usd=0.0,
                provider_name="Test Gemini",
                model_name="gemini-2.5-flash",
            )
        ),
    ):
        rag_resp = await test_client.post(
            "/api/v1/rag/query",
            headers=hdr_a,
            json={"query": "Which runtime powers Granite Docling Worker?", "project_id": proj_id},
        )
        assert rag_resp.status_code == 200, rag_resp.text
        assert rag_resp.json()["grounded"] is True
        assert "Celery" in rag_resp.json()["answer"]
        assert len(rag_resp.json()["citations"]) >= 1

    # 7. Reprocess document & Delete document
    reproc = await test_client.post(
        f"/api/v1/documents/{doc_id}/reprocess?process_async=false", headers=hdr_a
    )
    assert reproc.status_code == 200
    assert reproc.json()["status"] == "completed"

    deleted = await test_client.delete(f"/api/v1/documents/{doc_id}", headers=hdr_a)
    assert deleted.status_code == 204
    assert (await test_client.get(f"/api/v1/documents/{doc_id}", headers=hdr_a)).status_code == 404
