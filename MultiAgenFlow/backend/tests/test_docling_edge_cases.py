"""Phase O edge-case tests: empty/corrupted/scanned/multi-page PDFs, failures, and optional smoke test."""

from __future__ import annotations

import io
from unittest.mock import patch

import pytest
from httpx import AsyncClient
from pypdf import PdfWriter

from app.core.config import Settings
from app.core.database import get_session_factory
from app.files.pipeline import run_processing_job
from app.models.knowledge import FileProcessingJob, FileRecord
from app.rag.embeddings import EmbeddingError
from app.services.document_processing import (
    DoclingConversionError,
    DoclingService,
    is_docling_runtime_available,
)


async def _register_and_project(client: AsyncClient, slug: str, email: str) -> tuple[str, str, str, str]:
    reg = await client.post(
        "/api/v1/auth/register",
        json={
            "tenant_name": f"Edge {slug}",
            "tenant_slug": slug,
            "email": email,
            "password": "StrongPassword!2026",
            "full_name": f"Edge {slug}",
        },
    )
    assert reg.status_code == 201
    data = reg.json()
    token = data["tokens"]["access_token"]
    tenant_id = data["user"]["tenant_id"]
    hdr = {"Authorization": f"Bearer {token}"}
    ws_id = (await client.get("/api/v1/workspaces", headers=hdr)).json()[0]["id"]
    proj_id = (
        await client.post(
            "/api/v1/projects",
            headers=hdr,
            json={"workspace_id": ws_id, "name": "Edge Proj", "slug": f"edge-{slug}"},
        )
    ).json()["id"]
    return token, tenant_id, ws_id, proj_id


async def test_edge_cases_empty_corrupted_unsupported_and_scanned_pdf(
    test_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store: dict[tuple[str, str], bytes] = {}
    monkeypatch.setattr("app.api.v1.files.put_object_bytes", lambda *, bucket, object_key, data, content_type: store.__setitem__((bucket, object_key), data))
    monkeypatch.setattr("app.api.v1.files.get_object_bytes", lambda *, bucket, object_key: store[(bucket, object_key)])
    monkeypatch.setattr("app.files.pipeline.get_object_bytes", lambda *, bucket, object_key: store[(bucket, object_key)])
    monkeypatch.setattr("app.services.document_processing.extraction_service.put_object_bytes", lambda *, bucket, object_key, data, content_type: store.__setitem__((bucket, object_key), data))

    token, tenant_id, ws_id, proj_id = await _register_and_project(test_client, "pdf-edges", "edges@example.com")
    hdr = {"Authorization": f"Bearer {token}"}

    # 1. Empty PDF rejected cleanly
    empty_resp = await test_client.post(
        "/api/v1/files/upload",
        headers=hdr,
        data={"workspace_id": ws_id, "project_id": proj_id, "process_async": "false"},
        files={"file": ("empty.pdf", b"", "application/pdf")},
    )
    assert empty_resp.status_code == 400
    assert empty_resp.json()["error"]["code"] == "EMPTY_FILE"

    # 2. Unsupported file format rejected cleanly
    bad_ext = await test_client.post(
        "/api/v1/files/upload",
        headers=hdr,
        data={"workspace_id": ws_id, "project_id": proj_id, "process_async": "false"},
        files={"file": ("malware.exe", b"MZ\x90\x00", "application/octet-stream")},
    )
    assert bad_ext.status_code == 400
    assert bad_ext.json()["error"]["code"] == "UNSUPPORTED_FILE_TYPE"

    # 3. Corrupted PDF bytes fail safely inside extraction & mark job failed
    svc = DoclingService(Settings(_env_file=None, docling_enabled=False))
    with pytest.raises(DoclingConversionError):
        svc.extract_bytes(
            document_id="corrupt-1",
            filename="corrupt.pdf",
            extension=".pdf",
            mime_type="application/pdf",
            data=b"%PDF-1.4\nnot_a_valid_pdf_trailer",
        )

    # 4. Scanned blank PDF records ocr_recommended warning cleanly
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.add_blank_page(width=200, height=200)
    pdf_buf = io.BytesIO()
    writer.write(pdf_buf)

    scanned_resp = await test_client.post(
        "/api/v1/files/upload",
        headers=hdr,
        data={"workspace_id": ws_id, "project_id": proj_id, "process_async": "false"},
        files={"file": ("scanned_2p.pdf", pdf_buf.getvalue(), "application/pdf")},
    )
    assert scanned_resp.status_code == 201
    assert scanned_resp.json()["processing_status"] == "ready"
    assert scanned_resp.json()["metadata_json"].get("ocr_recommended") is True

    # 5. Embedding failure sets job & file status cleanly to failed without partial DB leaks
    factory = get_session_factory()
    async with factory() as session:
        f = FileRecord(
            tenant_id=tenant_id,
            workspace_id=ws_id,
            project_id=proj_id,
            filename="embed_fail.txt",
            original_filename="embed_fail.txt",
            mime_type="text/plain",
            file_extension=".txt",
            size_bytes=20,
            checksum_sha256="b" * 64,
            storage_bucket="maf",
            storage_key="tenants/t/embed_fail.txt",
            processing_status="queued",
        )
        session.add(f)
        await session.flush()
        store[("maf", f.storage_key)] = b"Hello failure path"
        job = FileProcessingJob(tenant_id=tenant_id, file_id=f.id, status="queued", current_stage="UPLOAD")
        session.add(job)
        await session.commit()

        with patch(
            "app.files.pipeline.EmbeddingService.embed_texts",
            side_effect=EmbeddingError("EMBEDDING_RETRIES_EXHAUSTED", "Simulated embedding API outage", 503),
        ):
            failed_job = await run_processing_job(session, job_id=job.id)
            assert failed_job.status == "failed"
            assert "Simulated embedding API outage" in (failed_job.error_message or "")


@pytest.mark.skipif(
    not is_docling_runtime_available(),
    reason="Full docling[vlm] runtime not installed in local lightweight virtualenv",
)
def test_optional_real_granite_docling_smoke() -> None:
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    buf = io.BytesIO()
    writer.write(buf)
    svc = DoclingService(Settings(_env_file=None, docling_enabled=True))
    norm = svc.extract_bytes(
        document_id="smoke-1",
        filename="smoke.pdf",
        extension=".pdf",
        mime_type="application/pdf",
        data=buf.getvalue(),
    )
    assert norm.total_pages >= 1
    assert "<doclang" in norm.doclang_xml
