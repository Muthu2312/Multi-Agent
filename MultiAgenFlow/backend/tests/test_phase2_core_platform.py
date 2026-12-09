"""Phase 2 integration tests: Workspaces, Projects, Users, Files, Document Pipeline, and Hybrid RAG."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest
from docx import Document as DocxDocument
from httpx import AsyncClient
from openpyxl import Workbook
from pypdf import PdfWriter


@pytest.fixture
def in_memory_minio(monkeypatch: pytest.MonkeyPatch):
    """Fake S3 object store for isolated unit tests without live MinIO daemon."""
    store: dict[tuple[str, str], bytes] = {}

    def fake_put(*, bucket: str, object_key: str, data: bytes, content_type: str) -> None:
        store[(bucket, object_key)] = data

    def fake_get(*, bucket: str, object_key: str) -> bytes:
        return store[(bucket, object_key)]

    def fake_delete(*, bucket: str, object_key: str) -> None:
        store.pop((bucket, object_key), None)

    def fake_presign_put(*, bucket: str, object_key: str, expires_seconds: int = 900) -> str:
        return f"http://minio.test/{bucket}/{object_key}?put=1"

    def fake_presign_get(*, bucket: str, object_key: str, expires_seconds: int = 900) -> str:
        return f"http://minio.test/{bucket}/{object_key}?get=1"

    monkeypatch.setattr("app.api.v1.files.put_object_bytes", fake_put)
    monkeypatch.setattr("app.api.v1.files.get_object_bytes", fake_get)
    monkeypatch.setattr("app.api.v1.files.delete_object", fake_delete)
    monkeypatch.setattr("app.api.v1.files.presign_put_url", fake_presign_put)
    monkeypatch.setattr("app.api.v1.files.presign_get_url", fake_presign_get)
    monkeypatch.setattr("app.files.pipeline.get_object_bytes", fake_get)
    return store


async def _register_org(client: AsyncClient, slug: str, email: str) -> tuple[str, dict]:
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
    data = resp.json()
    return data["tokens"]["access_token"], data["user"]


def _make_sample_docx() -> bytes:
    doc = DocxDocument()
    doc.add_paragraph("Enterprise Compliance Policy: All vendor invoices above $10,000 require CFO sign-off.")
    tbl = doc.add_table(rows=2, cols=2)
    tbl.cell(0, 0).text = "Vendor"
    tbl.cell(0, 1).text = "Limit"
    tbl.cell(1, 0).text = "CloudOCR Inc"
    tbl.cell(1, 1).text = "$13,770.00"
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _make_sample_xlsx() -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Budgets"
    ws.append(["Department", "Quarter", "CapUSD"])
    ws.append(["Platform AI", "Q4", 250000])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _make_sample_pdf() -> bytes:
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


async def test_workspaces_projects_users_and_tenant_isolation(
    test_client: AsyncClient,
) -> None:
    token_a, _ = await _register_org(test_client, "tenant-alpha", "a@alpha.example")
    token_b, _ = await _register_org(test_client, "tenant-beta", "b@beta.example")
    hdr_a = {"Authorization": f"Bearer {token_a}"}
    hdr_b = {"Authorization": f"Bearer {token_b}"}

    # Tenant A creates workspace and project
    ws_resp = await test_client.post(
        "/api/v1/workspaces",
        headers=hdr_a,
        json={"name": "AI Engineering", "slug": "ai-eng", "description": "Core R&D"},
    )
    assert ws_resp.status_code == 201
    ws_id = ws_resp.json()["id"]

    proj_resp = await test_client.post(
        "/api/v1/projects",
        headers=hdr_a,
        json={"workspace_id": ws_id, "name": "Invoice RAG", "slug": "invoice-rag"},
    )
    assert proj_resp.status_code == 201
    proj_id = proj_resp.json()["id"]

    # Tenant B cannot list or create projects in Tenant A's workspace
    b_ws_list = await test_client.get("/api/v1/workspaces", headers=hdr_b)
    assert b_ws_list.status_code == 200
    assert all(w["id"] != ws_id for w in b_ws_list.json())

    b_proj_fail = await test_client.post(
        "/api/v1/projects",
        headers=hdr_b,
        json={"workspace_id": ws_id, "name": "Hijack", "slug": "hijack"},
    )
    assert b_proj_fail.status_code == 404

    # Tenant A invites a developer user and assigns operator role
    user_resp = await test_client.post(
        "/api/v1/users",
        headers=hdr_a,
        json={
            "email": "dev1@alpha.example",
            "full_name": "Dev One",
            "password": "StrongPassword!2026",
            "role_name": "developer",
        },
    )
    assert user_resp.status_code == 201
    dev_id = user_resp.json()["id"]
    assert user_resp.json()["roles"] == ["developer"]

    role_resp = await test_client.post(
        f"/api/v1/users/{dev_id}/roles",
        headers=hdr_a,
        json={"role_name": "operator"},
    )
    assert role_resp.status_code == 200
    assert set(role_resp.json()["roles"]) == {"developer", "operator"}

    metrics_resp = await test_client.get("/api/v1/metrics/dashboard", headers=hdr_a)
    assert metrics_resp.status_code == 200
    assert metrics_resp.json()["projects_count"] >= 1
    assert metrics_resp.json()["users_count"] == 2


async def test_multiformat_file_pipeline_versioning_and_rag_query(
    test_client: AsyncClient,
    in_memory_minio: dict[tuple[str, str], bytes],
) -> None:
    token, _ = await _register_org(test_client, "rag-org", "rag@org.example")
    headers = {"Authorization": f"Bearer {token}"}

    ws_id = (await test_client.get("/api/v1/workspaces", headers=headers)).json()[0]["id"]
    proj_id = (
        await test_client.post(
            "/api/v1/projects",
            headers=headers,
            json={"workspace_id": ws_id, "name": "Knowledge Ops", "slug": "knowledge-ops"},
        )
    ).json()["id"]

    # Security scan blocks executable disguised as .txt
    bad_upload = await test_client.post(
        "/api/v1/files/upload",
        headers=headers,
        data={"workspace_id": ws_id, "project_id": proj_id, "process_async": "false"},
        files={"file": ("payload.txt", b"MZ\x90\x00fake_exe", "text/plain")},
    )
    assert bad_upload.status_code == 400
    assert bad_upload.json()["error"]["code"] == "SECURITY_SCAN_FAILED"

    # Upload TXT, JSON, CSV, DOCX, XLSX, PDF
    uploads = [
        ("policy.txt", b"CloudOCR invoices totaling $13,770.00 require VP Finance approval.", "text/plain"),
        ("vendor.json", json.dumps({"vendor": "CloudOCR", "tier": "enterprise", "sla": "99.95%"}).encode(), "application/json"),
        ("rates.csv", b"service,rate\nocr,0.02\nembedding,0.001\n", "text/csv"),
        ("compliance.docx", _make_sample_docx(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
        ("budget.xlsx", _make_sample_xlsx(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
        ("blank.pdf", _make_sample_pdf(), "application/pdf"),
    ]

    uploaded_files = []
    for fname, content, mime in uploads:
        up = await test_client.post(
            "/api/v1/files/upload",
            headers=headers,
            data={
                "workspace_id": ws_id,
                "project_id": proj_id,
                "folder_path": "/finance",
                "tags_json": '["phase2","finance"]',
                "process_async": "false",
            },
            files={"file": (fname, content, mime)},
        )
        assert up.status_code == 201, up.text
        f_data = up.json()
        assert f_data["processing_status"] == "ready"
        assert f_data["current_version"] == 1
        uploaded_files.append(f_data)

    # Re-upload same filename creates version 2
    reupload = await test_client.post(
        "/api/v1/files/upload",
        headers=headers,
        data={"workspace_id": ws_id, "project_id": proj_id, "process_async": "false"},
        files={"file": ("policy.txt", b"Updated policy: CloudOCR invoices above $10,000 require CFO approval.", "text/plain")},
    )
    assert reupload.status_code == 201
    assert reupload.json()["current_version"] == 2
    policy_file_id = reupload.json()["id"]

    versions = (
        await test_client.get(f"/api/v1/files/{policy_file_id}/versions", headers=headers)
    ).json()
    assert len(versions) == 2

    jobs = (
        await test_client.get(f"/api/v1/files/{policy_file_id}/jobs", headers=headers)
    ).json()
    assert jobs[0]["status"] == "completed"
    assert jobs[0]["current_stage"] == "MARK_AS_READY"
    assert len(jobs[0]["stage_history_json"]) >= 10

    # Download file bytes from MinIO store
    dl = await test_client.get(f"/api/v1/files/{policy_file_id}/download", headers=headers)
    assert dl.status_code == 200
    assert b"CFO approval" in dl.content

    # Create Knowledge Base and attach processed documents
    docs = (await test_client.get(f"/api/v1/documents?project_id={proj_id}", headers=headers)).json()
    assert len(docs) == 6
    doc_ids = [d["id"] for d in docs]

    kb_resp = await test_client.post(
        "/api/v1/knowledge-bases",
        headers=headers,
        json={
            "workspace_id": ws_id,
            "project_id": proj_id,
            "name": "Finance Policy KB",
            "top_k": 3,
            "similarity_threshold": 0.0,
            "rerank_enabled": True,
        },
    )
    assert kb_resp.status_code == 201
    kb_id = kb_resp.json()["id"]

    attach_resp = await test_client.post(
        f"/api/v1/knowledge-bases/{kb_id}/documents",
        headers=headers,
        json={"document_ids": doc_ids},
    )
    assert attach_resp.status_code == 200
    assert attach_resp.json()["document_count"] == 6

    # Query KB with hybrid retrieval and inspect citations
    query_resp = await test_client.post(
        f"/api/v1/knowledge-bases/{kb_id}/query",
        headers=headers,
        json={"query": "CFO approval CloudOCR $13,770", "top_k": 3},
    )
    assert query_resp.status_code == 200
    results = query_resp.json()["results"]
    assert len(results) >= 1
    assert any("CloudOCR" in r["content"] for r in results)
    assert results[0]["document_title"] in {"compliance.docx", "policy.txt"}
    assert results[0]["combined_score"] > 0

    # Cross-tenant isolation check on KB query
    token_other, _ = await _register_org(test_client, "intruder-org", "x@intruder.example")
    intruder_resp = await test_client.post(
        f"/api/v1/knowledge-bases/{kb_id}/query",
        headers={"Authorization": f"Bearer {token_other}"},
        json={"query": "CFO approval"},
    )
    assert intruder_resp.status_code == 404


def test_pgvector_cosine_operator_compiles_without_cast() -> None:
    from pgvector.sqlalchemy import Vector
    from sqlalchemy import Float, bindparam, select
    from sqlalchemy.dialects import postgresql
    from app.models.knowledge import EMBEDDING_DIMENSIONS, EmbeddingRecord

    expr = EmbeddingRecord.embedding.op("<=>", return_type=Float)(
        bindparam("qvec", [0.0] * EMBEDDING_DIMENSIONS, type_=Vector(EMBEDDING_DIMENSIONS))
    )
    sql = str(select(expr).compile(dialect=postgresql.dialect()))
    assert "embeddings.embedding <=>" in sql
    assert "CAST(" not in sql
