"""Phase I & J tests: worker idempotency/locks, hybrid RRF retrieval, reranking, grounded RAG."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest
from httpx import AsyncClient

from app.core.database import get_session_factory
from app.models.agents import LLMProvider, ModelConfiguration
from app.models.knowledge import Document, DocumentChunk, EmbeddingRecord, FileProcessingJob, FileRecord
from app.rag.embeddings import get_embedding_provider
from app.rag.rag_service import answer_rag_query
from app.rag.retriever import hybrid_retrieve
from app.schemas.core_platform import RAGQueryRequest
from app.services.llm_gateway import LLMCallResult
from app.workers.tasks.ingestion import _execute_job_async


async def _setup_indexed_doc(test_client: AsyncClient, suffix: str) -> tuple[str, str, str, str]:
    reg = await test_client.post(
        "/api/v1/auth/register",
        json={
            "tenant_name": f"RAG Phase J Org {suffix}",
            "tenant_slug": f"rag-phase-j-{suffix}",
            "email": f"ragj-{suffix}@example.com",
            "password": "StrongPassword!2026",
            "full_name": "RAG Admin",
        },
    )
    assert reg.status_code == 201
    token = reg.json()["tokens"]["access_token"]
    tenant_id = reg.json()["user"]["tenant_id"]
    hdr = {"Authorization": f"Bearer {token}"}

    ws_id = (await test_client.get("/api/v1/workspaces", headers=hdr)).json()[0]["id"]
    proj_id = (
        await test_client.post(
            "/api/v1/projects",
            headers=hdr,
            json={"workspace_id": ws_id, "name": "Granite RAG", "slug": "granite-rag"},
        )
    ).json()["id"]

    factory = get_session_factory()
    emb_provider = get_embedding_provider()
    async with factory() as session:
        f = FileRecord(
            tenant_id=tenant_id,
            workspace_id=ws_id,
            project_id=proj_id,
            filename="quarterly_financials.pdf",
            original_filename="quarterly_financials.pdf",
            mime_type="application/pdf",
            file_extension=".pdf",
            size_bytes=2048,
            checksum_sha256="a" * 64,
            storage_bucket="test-bucket",
            storage_key="tenants/t/files/quarterly_financials.pdf",
            processing_status="ready",
        )
        session.add(f)
        await session.flush()

        doc = Document(
            tenant_id=tenant_id,
            workspace_id=ws_id,
            project_id=proj_id,
            file_id=f.id,
            title="quarterly_financials.pdf",
            doc_type="pdf",
            status="ready",
            extraction_engine="granite_docling_v2",
            model_version="granite_docling_v2_500m",
            total_pages=4,
            table_count=1,
        )
        session.add(doc)
        await session.flush()

        chunks_spec = [
            (0, 1, "Executive Summary", "paragraph", "Total Q4 revenue grew 18% to $42M."),
            (
                1,
                3,
                "Hardware Procurement",
                "table",
                "| Product | Quantity | Price |\n| --- | --- | --- |\n| GPU Server | 4 | 120000 |",
            ),
        ]
        for idx, page_no, section, el_type, content in chunks_spec:
            ch = DocumentChunk(
                tenant_id=tenant_id,
                project_id=proj_id,
                document_id=doc.id,
                chunk_index=idx,
                content=content,
                token_estimate=len(content.split()),
                page_number=page_no,
                section_title=section,
                heading_path_json=["Financial Report", section],
                element_type=el_type,
                metadata_json={"page_number": page_no, "section_title": section},
            )
            session.add(ch)
            await session.flush()
            session.add(
                EmbeddingRecord(
                    tenant_id=tenant_id,
                    project_id=proj_id,
                    chunk_id=ch.id,
                    provider_name=emb_provider.provider_name,
                    model_name=emb_provider.model_name,
                    embedding=emb_provider.embed_text(content),
                )
            )

        prov = LLMProvider(
            tenant_id=tenant_id,
            name="Mock OpenAI",
            provider_type="openai",
            base_url="https://api.openai.com/v1",
            is_enabled=True,
        )
        session.add(prov)
        await session.flush()
        model = ModelConfiguration(
            tenant_id=tenant_id,
            provider_id=prov.id,
            model_name="gpt-4o-mini",
            display_name="GPT-4o Mini",
            model_type="chat",
            is_enabled=True,
        )
        session.add(model)
        await session.commit()
        return tenant_id, proj_id, f.id, doc.id


async def test_hybrid_rrf_filters_and_grounded_rag_citations(test_client: AsyncClient) -> None:
    tenant_id, proj_id, _file_id, doc_id = await _setup_indexed_doc(test_client, "rag")
    factory = get_session_factory()

    async with factory() as session:
        # Filter specifically to table chunks on page 3
        bundle = await hybrid_retrieve(
            session,
            tenant_id=tenant_id,
            project_id=proj_id,
            query="GPU Server price quantity",
            element_types=["table"],
            page_numbers=[3],
            top_k=5,
        )
        assert len(bundle.citations) == 1
        cite = bundle.citations[0]
        assert cite.document_id == doc_id
        assert cite.page_number == 3
        assert cite.element_type == "table"
        assert cite.rrf_score > 0.0

        # Grounded RAG answer generation with mocked LLM gateway
        with patch(
            "app.rag.rag_service.invoke_with_fallback",
            new=AsyncMock(
                return_value=LLMCallResult(
                    content="GPU Servers cost 120000 for quantity 4 [Source 1: quarterly_financials.pdf, Page 3].",
                    prompt_tokens=120,
                    completion_tokens=20,
                    total_tokens=140,
                    estimated_cost_usd=0.0,
                    provider_name="Mock OpenAI",
                    model_name="gpt-4o-mini",
                )
            ),
        ) as mock_llm:
            rag_res = await answer_rag_query(
                session,
                tenant_id=tenant_id,
                payload=RAGQueryRequest(
                    query="How much do GPU Servers cost?",
                    project_id=proj_id,
                    top_k=3,
                ),
            )
            assert rag_res.grounded is True
            assert rag_res.insufficient_evidence is False
            assert "Page 3" in rag_res.answer
            assert len(rag_res.citations) >= 1
            sent_messages = mock_llm.call_args.kwargs["messages"]
            assert "Page 3" in sent_messages[1]["content"]

        # Non-matching filter yields explicit uncertainty and zero fabricated citations
        empty_res = await answer_rag_query(
            session,
            tenant_id=tenant_id,
            payload=RAGQueryRequest(
                query="Unrelated quantum teleportation",
                project_id=proj_id,
                page_numbers=[99],
            ),
        )
        assert empty_res.grounded is False
        assert empty_res.insufficient_evidence is True
        assert empty_res.citations == []


async def test_worker_idempotency_and_lock_skip(test_client: AsyncClient) -> None:
    tenant_id, proj_id, file_id, _doc_id = await _setup_indexed_doc(test_client, "worker")
    factory = get_session_factory()

    async with factory() as session:
        completed_job = FileProcessingJob(
            tenant_id=tenant_id,
            file_id=file_id,
            status="completed",
            current_stage="MARK_AS_READY",
        )
        queued_job = FileProcessingJob(
            tenant_id=tenant_id,
            file_id=file_id,
            status="queued",
            current_stage="UPLOAD",
        )
        session.add_all([completed_job, queued_job])
        await session.commit()
        completed_id = completed_job.id
        queued_id = queued_job.id

    res_done = await _execute_job_async(completed_id)
    assert res_done["status"] == "completed"

    with patch(
        "app.workers.tasks.ingestion._acquire_file_lock",
        new=AsyncMock(return_value=(False, True)),
    ):
        res_locked = await _execute_job_async(queued_id)
        assert res_locked["status"] == "skipped_locked"
