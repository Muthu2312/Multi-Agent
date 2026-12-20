"""Phase B tests for Granite Docling V2, chunking, and worker configuration."""

from __future__ import annotations

from app.core.config import Settings


def test_docling_default_settings() -> None:
    s = Settings(_env_file=None)
    assert s.docling_enabled is True
    assert s.docling_model_id == "ibm-granite/granite-docling-v2-500m"
    assert s.resolved_docling_preset == "granite_docling_v2_500m"
    assert s.docling_device == "auto"
    assert s.docling_enable_gpu is False
    assert s.docling_batch_size == 4
    assert s.docling_timeout == 300
    assert s.chunk_max_tokens == 512
    assert s.chunk_min_tokens == 64
    assert s.chunk_overlap_tokens == 64
    assert s.chunk_table_strategy == "preserve_split_with_header"
    assert ".pdf" in s.allowed_upload_extensions
    assert s.worker_concurrency == 2


def test_docling_preset_resolution_variants() -> None:
    s_2b = Settings(_env_file=None, docling_model_id="ibm-granite/granite-docling-v2-2b")
    assert s_2b.resolved_docling_preset == "granite_docling_v2_2b"

    s_258m = Settings(_env_file=None, docling_model_id="ibm-granite/granite-docling-258M")
    assert s_258m.resolved_docling_preset == "granite_docling"

    s_override = Settings(
        _env_file=None,
        docling_model_id="ibm-granite/granite-docling-v2-2b",
        docling_preset="custom_preset",
        allowed_upload_extensions=".pdf,.docx,.png",
    )
    assert s_override.resolved_docling_preset == "custom_preset"
    assert s_override.allowed_upload_extensions == [".pdf", ".docx", ".png"]
