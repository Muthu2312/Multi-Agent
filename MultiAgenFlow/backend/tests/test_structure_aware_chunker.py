"""Phase E tests for structure-aware chunking (headings, tables, formulas, code, linkage)."""

from __future__ import annotations

from app.services.document_processing import (
    ChunkingConfig,
    NormalizedDocument,
    NormalizedElement,
    StructureAwareChunker,
    TableStructure,
)


def _make_doc(elements: list[NormalizedElement]) -> NormalizedDocument:
    return NormalizedDocument(
        document_id="doc-chunk-test",
        source_filename="spec.pdf",
        mime_type="application/pdf",
        file_extension=".pdf",
        extraction_engine="granite_docling_v2",
        model_id="ibm-granite/granite-docling-v2-500m",
        model_version="granite_docling_v2_500m",
        total_pages=3,
        total_elements=len(elements),
        table_count=sum(1 for e in elements if e.element_type == "table"),
        formula_count=sum(1 for e in elements if e.element_type == "formula"),
        processing_duration_ms=10,
        doclang_xml="<doclang version='0.11'/>",
        markdown="",
        raw_docling_json={},
        elements=elements,
    )


def test_heading_boundaries_code_formula_and_chunk_linkage() -> None:
    elements = [
        NormalizedElement(
            element_id="e0",
            document_id="doc-chunk-test",
            page_number=1,
            element_type="title",
            content="System Architecture",
            heading_hierarchy=["System Architecture"],
            heading_level=1,
            reading_order=0,
        ),
        NormalizedElement(
            element_id="e1",
            document_id="doc-chunk-test",
            page_number=1,
            element_type="paragraph",
            content="Overview paragraph describing multi-tenant isolation and security.",
            heading_hierarchy=["System Architecture"],
            reading_order=1,
        ),
        NormalizedElement(
            element_id="e2",
            document_id="doc-chunk-test",
            page_number=1,
            element_type="section_header",
            content="Scoring Formula",
            heading_hierarchy=["System Architecture", "Scoring Formula"],
            heading_level=2,
            reading_order=2,
        ),
        NormalizedElement(
            element_id="e3",
            document_id="doc-chunk-test",
            page_number=2,
            element_type="formula",
            content="score = 0.65 * vec + 0.35 * lex",
            heading_hierarchy=["System Architecture", "Scoring Formula"],
            reading_order=3,
        ),
        NormalizedElement(
            element_id="e4",
            document_id="doc-chunk-test",
            page_number=2,
            element_type="code",
            content="def rrf(rank: int) -> float:\n    return 1.0 / (60 + rank)",
            heading_hierarchy=["System Architecture", "Scoring Formula"],
            reading_order=4,
        ),
    ]
    chunker = StructureAwareChunker(ChunkingConfig(max_tokens=200, min_tokens=5, overlap_tokens=10))
    chunks = chunker.chunk_document(_make_doc(elements))

    assert len(chunks) == 3
    assert chunks[0].section_title == "System Architecture"
    assert chunks[0].previous_chunk_id is None
    assert chunks[0].next_chunk_id == chunks[1].chunk_id

    assert chunks[1].element_type == "formula"
    assert chunks[1].page_number == 2
    assert chunks[1].heading_path == ["System Architecture", "Scoring Formula"]
    assert "$$" in chunks[1].content
    assert chunks[1].previous_chunk_id == chunks[0].chunk_id
    assert chunks[1].next_chunk_id == chunks[2].chunk_id

    assert chunks[2].element_type == "code"
    assert "def rrf" in chunks[2].content
    assert chunks[2].next_chunk_id is None


def test_large_table_splits_while_repeating_headers() -> None:
    rows = [[f"Item-{i}", str(i + 1), str((i + 1) * 1500)] for i in range(18)]
    table = TableStructure(
        headers=["Product", "Quantity", "Price"],
        rows=rows,
        num_rows=len(rows),
        num_cols=3,
        markdown="",
        caption="Quarterly Hardware Procurement",
    )
    el = NormalizedElement(
        element_id="tbl-1",
        document_id="doc-chunk-test",
        page_number=3,
        element_type="table",
        content="table",
        heading_hierarchy=["Procurement", "Hardware"],
        reading_order=0,
        table=table,
    )
    chunker = StructureAwareChunker(
        ChunkingConfig(
            max_tokens=90,
            min_tokens=10,
            overlap_tokens=10,
            table_strategy="preserve_split_with_header",
        )
    )
    chunks = chunker.chunk_document(_make_doc([el]))

    assert len(chunks) > 1
    covered_items: list[str] = []
    for idx, ch in enumerate(chunks, start=1):
        assert ch.element_type == "table"
        assert ch.page_number == 3
        assert ch.section_title == "Hardware"
        assert "| Product | Quantity | Price |" in ch.content
        assert ch.metadata["is_split_table"] is True
        assert ch.metadata["table_part"] == idx
        assert ch.metadata["table_total_parts"] == len(chunks)
        assert ch.metadata["table_structure"]["headers"] == ["Product", "Quantity", "Price"]
        for row in ch.metadata["table_structure"]["rows"]:
            covered_items.append(row[0])

    assert covered_items == [f"Item-{i}" for i in range(18)]


def test_oversized_prose_splits_at_sentence_boundaries_with_overlap() -> None:
    long_sentences = " ".join(
        [f"Sentence number {i} validates boundary splitting behavior carefully." for i in range(1, 15)]
    )
    el = NormalizedElement(
        element_id="p-long",
        document_id="doc-chunk-test",
        page_number=1,
        element_type="paragraph",
        content=long_sentences,
        heading_hierarchy=["Long Section"],
        reading_order=0,
    )
    chunker = StructureAwareChunker(
        ChunkingConfig(max_tokens=45, min_tokens=10, overlap_tokens=14)
    )
    chunks = chunker.chunk_document(_make_doc([el]))

    assert len(chunks) >= 3
    for ch in chunks:
        assert ch.heading_path == ["Long Section"]
        assert ch.source_element_ids == ["p-long"]
        assert "[Section: Long Section]" in ch.content
