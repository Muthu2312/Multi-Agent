"""Phases C & D unit tests for Granite Docling V2 extraction & DocLang normalization."""

from __future__ import annotations

import io
import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from docling_core.types.doc import (
    BoundingBox,
    DocItemLabel,
    DoclingDocument,
    ProvenanceItem,
    TableCell,
    TableData,
)
from openpyxl import Workbook

from app.core.config import Settings
from app.services.document_processing import (
    DoclingModelUnavailableError,
    DoclingService,
    DoclingTimeoutError,
    ExtractionService,
    UnsupportedDocumentFormatError,
    normalize_docling_document,
)


def _sample_rich_docling_document() -> DoclingDocument:
    doc = DoclingDocument(name="quarterly_report.pdf")
    p1 = ProvenanceItem(page_no=1, bbox=BoundingBox(l=10, t=20, r=500, b=60), charspan=(0, 20))
    p2 = ProvenanceItem(page_no=2, bbox=BoundingBox(l=15, t=40, r=520, b=240), charspan=(0, 40))

    doc.add_title("Enterprise Risk Report", prov=p1)
    doc.add_heading("Financial Limits", level=2, prov=p1)
    doc.add_text(
        DocItemLabel.PARAGRAPH,
        "Annual revenue reached $12.5M with strict capital reserves.",
        prov=p1,
    )
    doc.add_text(DocItemLabel.FORMULA, "R = E - L", prov=p2)

    cells = [
        TableCell(text="Product", start_row_offset_idx=0, end_row_offset_idx=1, start_col_offset_idx=0, end_col_offset_idx=1, column_header=True),
        TableCell(text="Quantity", start_row_offset_idx=0, end_row_offset_idx=1, start_col_offset_idx=1, end_col_offset_idx=2, column_header=True),
        TableCell(text="Price", start_row_offset_idx=0, end_row_offset_idx=1, start_col_offset_idx=2, end_col_offset_idx=3, column_header=True),
        TableCell(text="Laptop", start_row_offset_idx=1, end_row_offset_idx=2, start_col_offset_idx=0, end_col_offset_idx=1),
        TableCell(text="2", start_row_offset_idx=1, end_row_offset_idx=2, start_col_offset_idx=1, end_col_offset_idx=2),
        TableCell(text="60000", start_row_offset_idx=1, end_row_offset_idx=2, start_col_offset_idx=2, end_col_offset_idx=3),
    ]
    doc.add_table(data=TableData(table_cells=cells, num_rows=2, num_cols=3), prov=p2)
    return doc


def test_normalize_docling_document_preserves_structure_and_doclang() -> None:
    doc = _sample_rich_docling_document()
    norm = normalize_docling_document(
        doc,
        document_id="doc-123",
        source_filename="quarterly_report.pdf",
        mime_type="application/pdf",
        file_extension=".pdf",
        extraction_engine="granite_docling_v2",
        model_id="ibm-granite/granite-docling-v2-500m",
        model_version="granite_docling_v2_500m",
        processing_duration_ms=42,
    )

    assert norm.total_pages == 2
    assert norm.table_count == 1
    assert norm.formula_count == 1
    assert norm.total_elements == 5
    assert "<doclang" in norm.doclang_xml
    assert "Enterprise Risk Report" in norm.markdown
    assert norm.raw_docling_json.get("name") == "quarterly_report.pdf"

    table_el = [e for e in norm.elements if e.element_type == "table"][0]
    assert table_el.page_number == 2
    assert table_el.heading_hierarchy == ["Enterprise Risk Report", "Financial Limits"]
    assert table_el.bbox is not None and table_el.bbox.left == 15.0
    assert table_el.table is not None
    assert table_el.table.headers == ["Product", "Quantity", "Price"]
    assert table_el.table.rows == [["Laptop", "2", "60000"]]
    assert "Laptop" in table_el.table.markdown


def test_docling_service_uses_vlm_converter_when_available() -> None:
    settings = Settings(_env_file=None, docling_model_id="ibm-granite/granite-docling-v2-2b")
    service = DoclingService(settings=settings)
    rich_doc = _sample_rich_docling_document()

    class FakeConverter:
        def convert(self, _path: str):
            return SimpleNamespace(document=rich_doc)

    with (
        patch(
            "app.services.document_processing.docling_service.is_docling_runtime_available",
            return_value=True,
        ),
        patch(
            "app.services.document_processing.docling_service.get_or_create_document_converter",
            return_value=FakeConverter(),
        ),
    ):
        norm = service.extract_bytes(
            document_id="doc-vlm-1",
            filename="board.pdf",
            extension=".pdf",
            mime_type="application/pdf",
            data=b"%PDF-1.4 mock bytes",
        )

    assert norm.extraction_engine == "granite_docling_v2"
    assert norm.model_id == "ibm-granite/granite-docling-v2-2b"
    assert norm.model_version == "granite_docling_v2_2b"
    assert norm.table_count == 1


def test_docling_service_strict_mode_and_error_cases() -> None:
    strict_settings = Settings(_env_file=None, docling_allow_fallback=False)
    service = DoclingService(settings=strict_settings)

    with pytest.raises(UnsupportedDocumentFormatError):
        service.extract_bytes(
            document_id="d1",
            filename="bad.exe",
            extension=".exe",
            mime_type="application/octet-stream",
            data=b"abc",
        )

    with (
        patch(
            "app.services.document_processing.docling_service.is_docling_runtime_available",
            return_value=False,
        ),
        pytest.raises(DoclingModelUnavailableError),
    ):
        service.extract_bytes(
            document_id="d2",
            filename="scan.pdf",
            extension=".pdf",
            mime_type="application/pdf",
            data=b"%PDF-1.4",
        )


def test_docling_service_timeout_raises() -> None:
    settings = Settings(_env_file=None, docling_timeout=5)
    service = DoclingService(settings=settings)

    with (
        patch(
            "app.services.document_processing.docling_service.is_docling_runtime_available",
            return_value=True,
        ),
        patch(
            "app.services.document_processing.docling_service.get_or_create_document_converter",
            return_value=SimpleNamespace(),
        ),
        patch.object(
            service,
            "_run_converter_with_timeout",
            side_effect=DoclingTimeoutError(5, filename="slow.pdf"),
        ),
        pytest.raises(DoclingTimeoutError),
    ):
        # Even when allow_fallback=True, timeout is re-raised immediately
        service.extract_bytes(
            document_id="d3",
            filename="slow.pdf",
            extension=".pdf",
            mime_type="application/pdf",
            data=b"%PDF-1.4",
        )


def test_extraction_service_stores_raw_doclang_and_json_artifacts() -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "Budget"
    ws.append(["Department", "Allocation"])
    ws.append(["AI Platform", "250000"])
    buf = io.BytesIO()
    wb.save(buf)

    stored: dict[str, bytes] = {}

    def fake_put(*, bucket: str, object_key: str, data: bytes, content_type: str) -> None:
        stored[object_key] = data

    settings = Settings(_env_file=None, docling_enabled=False)
    ext_service = ExtractionService(settings=settings)

    with patch("app.services.document_processing.extraction_service.put_object_bytes", side_effect=fake_put):
        bundle = ext_service.extract_and_store(
            tenant_id="t1",
            project_id="p1",
            document_id="doc-xlsx-1",
            version=1,
            filename="budget.xlsx",
            extension=".xlsx",
            mime_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            data=buf.getvalue(),
        )

    assert bundle.artifact_key is not None and bundle.artifact_key in stored
    assert bundle.doclang_artifact_key is not None and bundle.doclang_artifact_key in stored
    assert bundle.markdown_artifact_key is not None and bundle.markdown_artifact_key in stored
    artifact_json = json.loads(stored[bundle.artifact_key].decode("utf-8"))
    assert artifact_json["table_count"] == 1
    assert "AI Platform" in stored[bundle.markdown_artifact_key].decode("utf-8")
    assert "<doclang" in stored[bundle.doclang_artifact_key].decode("utf-8")
