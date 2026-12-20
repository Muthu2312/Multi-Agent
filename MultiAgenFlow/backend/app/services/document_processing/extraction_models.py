"""Typed normalized document, element, table, and extraction artifact models."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(slots=True)
class BoundingBoxData:
    """Page-level bounding box coordinates normalized from Docling ProvenanceItem."""

    left: float
    top: float
    right: float
    bottom: float
    coord_origin: str = "TOPLEFT"
    page_no: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class TableStructure:
    """Structured table preserving headers, rows, markdown rendering, and caption."""

    headers: list[str] = field(default_factory=list)
    rows: list[list[str]] = field(default_factory=list)
    num_rows: int = 0
    num_cols: int = 0
    markdown: str = ""
    caption: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class NormalizedElement:
    """Single structural document element retaining reading order and provenance."""

    element_id: str
    document_id: str
    page_number: int | None
    element_type: str
    content: str
    heading_hierarchy: list[str] = field(default_factory=list)
    heading_level: int | None = None
    reading_order: int = 0
    bbox: BoundingBoxData | None = None
    table: TableStructure | None = None
    extraction_method: str = "granite_docling_v2"
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        data = {
            "element_id": self.element_id,
            "document_id": self.document_id,
            "page_number": self.page_number,
            "element_type": self.element_type,
            "content": self.content,
            "heading_hierarchy": list(self.heading_hierarchy),
            "heading_level": self.heading_level,
            "reading_order": self.reading_order,
            "bbox": self.bbox.to_dict() if self.bbox else None,
            "table": self.table.to_dict() if self.table else None,
            "extraction_method": self.extraction_method,
            "metadata": dict(self.metadata),
        }
        return data


@dataclass(slots=True)
class NormalizedDocument:
    """Canonical normalized output produced by Granite Docling V2 or structured backends."""

    document_id: str
    source_filename: str
    mime_type: str
    file_extension: str
    extraction_engine: str
    model_id: str
    model_version: str
    total_pages: int
    total_elements: int
    table_count: int
    formula_count: int
    processing_duration_ms: int
    doclang_xml: str
    markdown: str
    raw_docling_json: dict[str, Any]
    elements: list[NormalizedElement] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    artifact_bucket: str | None = None
    artifact_key: str | None = None
    doclang_artifact_key: str | None = None
    markdown_artifact_key: str | None = None

    @property
    def doc_type(self) -> str:
        ext = self.file_extension.lower().lstrip(".")
        mapping = {
            "xlsx": "spreadsheet",
            "xls": "spreadsheet",
            "pptx": "presentation",
            "md": "markdown",
            "txt": "text",
            "png": "image",
            "jpg": "image",
            "jpeg": "image",
            "webp": "image",
            "tiff": "image",
        }
        return mapping.get(ext, ext or "document")

    def to_plain_text(self) -> str:
        """Return markdown or joined element content suitable for downstream text tools."""
        if self.markdown.strip():
            return self.markdown.strip()
        return "\n\n".join(el.content for el in self.elements if el.content.strip()).strip()

    def to_artifact_dict(self) -> dict[str, Any]:
        """Serialize complete normalized document and raw Docling JSON for artifact storage."""
        return {
            "document_id": self.document_id,
            "source_filename": self.source_filename,
            "mime_type": self.mime_type,
            "file_extension": self.file_extension,
            "extraction_engine": self.extraction_engine,
            "model_id": self.model_id,
            "model_version": self.model_version,
            "total_pages": self.total_pages,
            "total_elements": self.total_elements,
            "table_count": self.table_count,
            "formula_count": self.formula_count,
            "processing_duration_ms": self.processing_duration_ms,
            "warnings": list(self.warnings),
            "metadata": dict(self.metadata),
            "markdown": self.markdown,
            "doclang_xml": self.doclang_xml,
            "elements": [el.to_dict() for el in self.elements],
            "raw_docling_document": self.raw_docling_json,
        }


@dataclass(slots=True)
class ExtractionOutputBundle:
    """Result returned by ExtractionService containing normalized doc + stored artifact pointers."""

    normalized: NormalizedDocument
    artifact_bucket: str | None = None
    artifact_key: str | None = None
    doclang_artifact_key: str | None = None
    markdown_artifact_key: str | None = None
