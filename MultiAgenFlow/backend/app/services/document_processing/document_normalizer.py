"""Normalize DoclingDocument / DocLang outputs and structured fallbacks into NormalizedDocument."""

from __future__ import annotations

import csv
import io
import json
import re
import xml.etree.ElementTree as ET
from typing import Any

from bs4 import BeautifulSoup
from docling_core.types.doc.labels import CodeLanguageLabel
from docling_core.types.doc import (
    DocItemLabel,
    DoclingDocument,
    ProvenanceItem,
    SectionHeaderItem,
    Size,
    TableCell,
    TableData,
    TableItem,
)
from docling_core.types.doc.labels import CodeLanguageLabel
from docling_core.types.doc import (
    BoundingBox as DoclingBoundingBox,
)
from docx import Document as DocxDocument
from openpyxl import load_workbook
from PIL import Image
from pptx import Presentation
from pypdf import PdfReader
import pytesseract

from app.services.document_processing.exceptions import DocLangNormalizationError
from app.services.document_processing.extraction_models import (
    BoundingBoxData,
    NormalizedDocument,
    NormalizedElement,
    TableStructure,
)

HEADING_LINE_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
PAGE_MARKER_RE = re.compile(r"^\[Page\s+(\d+)\]\s*$")


def _extract_table_structure(table_item: TableItem, doc: DoclingDocument) -> TableStructure:
    """Convert a Docling TableItem into TableStructure preserving headers and row cells."""
    markdown = ""
    try:
        markdown = table_item.export_to_markdown(doc=doc).strip()
    except Exception:
        markdown = ""

    data = getattr(table_item, "data", None)
    num_rows = int(getattr(data, "num_rows", 0) or 0)
    num_cols = int(getattr(data, "num_cols", 0) or 0)
    cells = list(getattr(data, "table_cells", []) or [])

    if num_rows > 0 and num_cols > 0 and cells:
        grid: list[list[str]] = [["" for _ in range(num_cols)] for _ in range(num_rows)]
        header_row_indices: set[int] = set()
        for cell in cells:
            r0 = int(getattr(cell, "start_row_offset_idx", 0) or 0)
            c0 = int(getattr(cell, "start_col_offset_idx", 0) or 0)
            txt = str(getattr(cell, "text", "") or "").strip()
            if 0 <= r0 < num_rows and 0 <= c0 < num_cols:
                grid[r0][c0] = txt
            if getattr(cell, "column_header", False):
                header_row_indices.add(r0)

        header_idx = min(header_row_indices) if header_row_indices else 0
        headers = grid[header_idx] if grid else []
        rows = [row for r_idx, row in enumerate(grid) if r_idx != header_idx]
        if not markdown:
            markdown = _render_markdown_table(headers, rows)
        return TableStructure(
            headers=headers,
            rows=rows,
            num_rows=len(rows),
            num_cols=num_cols,
            markdown=markdown,
            caption=getattr(table_item, "caption_text", lambda _d: None)(doc)
            if hasattr(table_item, "caption_text")
            else None,
        )

    # Fallback: parse markdown table lines if grid cells are absent
    headers, rows = _parse_markdown_table(markdown)
    return TableStructure(
        headers=headers,
        rows=rows,
        num_rows=len(rows),
        num_cols=len(headers) if headers else (len(rows[0]) if rows else 0),
        markdown=markdown,
    )


def _render_markdown_table(headers: list[str], rows: list[list[str]]) -> str:
    if not headers and not rows:
        return ""
    effective_headers = headers or [f"Col {i + 1}" for i in range(len(rows[0]))]
    width = len(effective_headers)
    lines = [
        "| " + " | ".join(h.replace("|", "\\|") for h in effective_headers) + " |",
        "| " + " | ".join("---" for _ in effective_headers) + " |",
    ]
    for row in rows:
        padded = list(row) + [""] * max(0, width - len(row))
        lines.append("| " + " | ".join(str(c).replace("|", "\\|") for c in padded[:width]) + " |")
    return "\n".join(lines)


def _parse_markdown_table(markdown: str) -> tuple[list[str], list[list[str]]]:
    lines = [ln.strip() for ln in markdown.splitlines() if ln.strip().startswith("|")]
    if len(lines) < 2:
        return [], []
    split_row = lambda line: [c.strip() for c in line.strip("|").split("|")]
    headers = split_row(lines[0])
    data_start = 2 if len(lines) > 1 and set(lines[1].replace("|", "").replace("-", "").replace(":", "").strip()) == set() else 1
    rows = [split_row(ln) for ln in lines[data_start:]]
    return headers, rows


def _extract_bbox_and_page(item: Any) -> tuple[int | None, BoundingBoxData | None]:
    prov_list = getattr(item, "prov", None) or []
    if not prov_list:
        return None, None
    first = prov_list[0]
    page_no = getattr(first, "page_no", None)
    raw_bbox = getattr(first, "bbox", None)
    if raw_bbox is None:
        return page_no, None
    coord_origin = getattr(raw_bbox, "coord_origin", "TOPLEFT")
    origin_str = coord_origin.value if hasattr(coord_origin, "value") else str(coord_origin)
    return page_no, BoundingBoxData(
        left=float(getattr(raw_bbox, "l", 0.0)),
        top=float(getattr(raw_bbox, "t", 0.0)),
        right=float(getattr(raw_bbox, "r", 0.0)),
        bottom=float(getattr(raw_bbox, "b", 0.0)),
        coord_origin=origin_str,
        page_no=page_no,
    )


def _ensure_doc_pages(doc: DoclingDocument) -> None:
    """Ensure every ProvenanceItem page_no exists in doc.pages before DocLang serialization."""
    for item, _ in doc.iterate_items(with_groups=False):
        for prov in getattr(item, "prov", None) or []:
            page_no = getattr(prov, "page_no", None)
            if page_no is not None and page_no not in doc.pages:
                doc.add_page(page_no=page_no, size=Size(width=612.0, height=792.0))


def normalize_docling_document(
    doc: DoclingDocument,
    *,
    document_id: str,
    source_filename: str,
    mime_type: str,
    file_extension: str,
    extraction_engine: str,
    model_id: str,
    model_version: str,
    processing_duration_ms: int,
    warnings: list[str] | None = None,
    extra_metadata: dict[str, Any] | None = None,
) -> NormalizedDocument:
    """Transform a DoclingDocument into our canonical NormalizedDocument with DocLang & provenance."""
    _ensure_doc_pages(doc)
    try:
        doclang_xml = doc.export_to_doclang()
    except Exception as exc:
        raise DocLangNormalizationError(f"Failed to export DocLang XML: {exc}") from exc

    try:
        markdown = doc.export_to_markdown()
    except Exception:
        markdown = doc.export_to_text() if hasattr(doc, "export_to_text") else ""

    try:
        raw_dict = doc.export_to_dict()
    except Exception as exc:
        raise DocLangNormalizationError(f"Failed to export Docling dict: {exc}") from exc

    elements: list[NormalizedElement] = []
    heading_stack: list[tuple[int, str]] = []
    max_page = len(getattr(doc, "pages", {}) or {})
    table_count = 0
    formula_count = 0

    for order_idx, (item, tree_level) in enumerate(doc.iterate_items(with_groups=False)):
        raw_label = getattr(item, "label", None)
        label = raw_label.value if hasattr(raw_label, "value") else str(raw_label or "text")
        page_no, bbox = _extract_bbox_and_page(item)
        if page_no is not None and page_no > max_page:
            max_page = page_no

        table_struct: TableStructure | None = None
        heading_level: int | None = None
        content = ""

        if isinstance(item, TableItem) or label == DocItemLabel.TABLE.value:
            table_struct = _extract_table_structure(item, doc)
            content = table_struct.markdown
            table_count += 1
        elif isinstance(item, SectionHeaderItem) or label in {
            DocItemLabel.TITLE.value,
            DocItemLabel.SECTION_HEADER.value,
        }:
            content = str(getattr(item, "text", "") or "").strip()
            heading_level = (
                1
                if label == DocItemLabel.TITLE.value
                else int(getattr(item, "level", None) or max(1, tree_level + 1))
            )
            if content:
                while heading_stack and heading_stack[-1][0] >= heading_level:
                    heading_stack.pop()
                heading_stack.append((heading_level, content))
        else:
            content = str(getattr(item, "text", "") or "").strip()
            if not content and hasattr(item, "orig"):
                content = str(getattr(item, "orig", "") or "").strip()
            if label == DocItemLabel.FORMULA.value:
                formula_count += 1

        if not content and table_struct is None and label != DocItemLabel.PICTURE.value:
            continue

        if label == DocItemLabel.PICTURE.value and not content:
            content = f"[Figure/Image on page {page_no or 1}]"

        elements.append(
            NormalizedElement(
                element_id=f"{document_id}:el:{order_idx}",
                document_id=document_id,
                page_number=page_no,
                element_type=label,
                content=content,
                heading_hierarchy=[h[1] for h in heading_stack],
                heading_level=heading_level,
                reading_order=order_idx,
                bbox=bbox,
                table=table_struct,
                extraction_method=extraction_engine,
                metadata={
                    "self_ref": getattr(item, "self_ref", None),
                    "tree_level": tree_level,
                },
            )
        )

    total_pages = max(max_page, 1 if elements else 0)
    merged_meta = {
        "source_filename": source_filename,
        "extension": file_extension.lower(),
        "total_pages": total_pages,
        "total_elements": len(elements),
        "table_count": table_count,
        "formula_count": formula_count,
        "extraction_engine": extraction_engine,
        "model_id": model_id,
        "model_version": model_version,
        **(extra_metadata or {}),
    }

    return NormalizedDocument(
        document_id=document_id,
        source_filename=source_filename,
        mime_type=mime_type,
        file_extension=file_extension.lower(),
        extraction_engine=extraction_engine,
        model_id=model_id,
        model_version=model_version,
        total_pages=total_pages,
        total_elements=len(elements),
        table_count=table_count,
        formula_count=formula_count,
        processing_duration_ms=processing_duration_ms,
        doclang_xml=doclang_xml,
        markdown=markdown,
        raw_docling_json=raw_dict,
        elements=elements,
        warnings=list(warnings or []),
        metadata=merged_meta,
    )


def _add_table_to_docling(
    doc: DoclingDocument,
    headers: list[str],
    rows: list[list[str]],
    *,
    prov: ProvenanceItem | None = None,
) -> None:
    """Populate a Docling TableData grid preserving column headers and cell offsets."""
    all_rows = ([headers] if headers else []) + rows
    if not all_rows:
        return
    num_cols = max(len(r) for r in all_rows)
    if num_cols == 0:
        return
    cells: list[TableCell] = []
    for r_idx, row in enumerate(all_rows):
        padded = list(row) + [""] * (num_cols - len(row))
        for c_idx, val in enumerate(padded):
            cells.append(
                TableCell(
                    text=str(val or "").strip(),
                    start_row_offset_idx=r_idx,
                    end_row_offset_idx=r_idx + 1,
                    start_col_offset_idx=c_idx,
                    end_col_offset_idx=c_idx + 1,
                    column_header=(bool(headers) and r_idx == 0),
                )
            )
    doc.add_table(
        data=TableData(
            table_cells=cells,
            num_rows=len(all_rows),
            num_cols=num_cols,
        ),
        prov=prov,
    )


def _make_page_prov(page_no: int) -> ProvenanceItem:
    return ProvenanceItem(
        page_no=max(1, page_no),
        bbox=DoclingBoundingBox(l=0.0, t=0.0, r=100.0, b=100.0),
        charspan=(0, 0),
    )


def build_structured_docling_document(
    *,
    filename: str,
    extension: str,
    data: bytes,
) -> tuple[DoclingDocument, list[str], dict[str, Any]]:
    """Build a genuine DoclingDocument using deterministic format-specific parsers.

    Used for structured formats (.json, .xml, .txt, .md, .csv, Office docs when Docling
    VLM is bypassed) or when DOCLING_ALLOW_FALLBACK=true on systems without full VLM runtime.
    """
    ext = extension.lower()
    doc = DoclingDocument(name=filename)
    warnings: list[str] = []
    extra_meta: dict[str, Any] = {}

    if ext == ".pdf":
        reader = PdfReader(io.BytesIO(data))
        extra_meta["page_count"] = len(reader.pages)
        has_text = False
        for page_idx, page in enumerate(reader.pages, start=1):
            prov = _make_page_prov(page_idx)
            page_txt = (page.extract_text() or "").strip()
            if not page_txt:
                continue
            has_text = True
            for para in re.split(r"\n{2,}", page_txt):
                cleaned = para.strip()
                if not cleaned:
                    continue
                if len(cleaned) <= 90 and "\n" not in cleaned and cleaned.isupper():
                    doc.add_heading(cleaned, level=2, prov=prov)
                else:
                    doc.add_text(DocItemLabel.PARAGRAPH, cleaned, prov=prov)
        if not has_text:
            warnings.append("No embedded PDF text layer detected; VLM/OCR required for scanned PDF.")
            extra_meta["ocr_recommended"] = True
            doc.add_text(
                DocItemLabel.TEXT,
                f"[Scanned PDF with {len(reader.pages)} page(s); no embedded text layer extracted]",
                prov=_make_page_prov(1),
            )
        return doc, warnings, extra_meta

    if ext == ".docx":
        docx_doc = DocxDocument(io.BytesIO(data))
        extra_meta["paragraph_count"] = len(docx_doc.paragraphs)
        extra_meta["table_count"] = len(docx_doc.tables)
        for p in docx_doc.paragraphs:
            txt = p.text.strip()
            if not txt:
                continue
            style_name = (p.style.name if p.style and p.style.name else "").lower()
            if "title" in style_name:
                doc.add_title(txt)
            elif "heading" in style_name:
                m = re.search(r"(\d+)", style_name)
                lvl = int(m.group(1)) if m else 2
                doc.add_heading(txt, level=max(1, min(6, lvl)))
            elif "list" in style_name:
                doc.add_list_item(txt)
            else:
                doc.add_text(DocItemLabel.PARAGRAPH, txt)
        for table in docx_doc.tables:
            grid = [[cell.text.strip() for cell in row.cells] for row in table.rows]
            if grid:
                _add_table_to_docling(doc, grid[0], grid[1:])
        return doc, warnings, extra_meta

    if ext == ".xlsx":
        wb = load_workbook(io.BytesIO(data), data_only=True, read_only=True)
        extra_meta["sheet_names"] = list(wb.sheetnames)
        for idx, sheet_name in enumerate(wb.sheetnames, start=1):
            prov = _make_page_prov(idx)
            doc.add_heading(f"Sheet: {sheet_name}", level=2, prov=prov)
            ws = wb[sheet_name]
            grid: list[list[str]] = []
            for row in ws.iter_rows(values_only=True):
                vals = [str(v) if v is not None else "" for v in row]
                if any(vals):
                    grid.append(vals)
            if grid:
                _add_table_to_docling(doc, grid[0], grid[1:], prov=prov)
        wb.close()
        return doc, warnings, extra_meta

    if ext == ".pptx":
        prs = Presentation(io.BytesIO(data))
        extra_meta["slide_count"] = len(prs.slides)
        for slide_idx, slide in enumerate(prs.slides, start=1):
            prov = _make_page_prov(slide_idx)
            doc.add_heading(f"Slide {slide_idx}", level=2, prov=prov)
            for shape in slide.shapes:
                if getattr(shape, "has_table", False):
                    grid = [[cell.text.strip() for cell in row.cells] for row in shape.table.rows]
                    if grid:
                        _add_table_to_docling(doc, grid[0], grid[1:], prov=prov)
                elif hasattr(shape, "text") and shape.text.strip():
                    doc.add_text(DocItemLabel.PARAGRAPH, shape.text.strip(), prov=prov)
        return doc, warnings, extra_meta

    if ext == ".csv":
        decoded = data.decode("utf-8", errors="replace")
        rows = [r for r in csv.reader(io.StringIO(decoded)) if any(c.strip() for c in r)]
        extra_meta["row_count"] = len(rows)
        if rows:
            extra_meta["columns"] = rows[0]
            _add_table_to_docling(doc, rows[0], rows[1:], prov=_make_page_prov(1))
        return doc, warnings, extra_meta

    if ext == ".json":
        decoded = data.decode("utf-8", errors="replace")
        parsed = json.loads(decoded)
        if isinstance(parsed, dict):
            extra_meta["top_level_keys"] = list(parsed.keys())[:30]
        elif isinstance(parsed, list):
            extra_meta["record_count"] = len(parsed)
        pretty = json.dumps(parsed, indent=2, ensure_ascii=False)
        doc.add_code(pretty, code_language=CodeLanguageLabel.JSON)
        return doc, warnings, extra_meta

    if ext == ".html":
        decoded = data.decode("utf-8", errors="replace")
        soup = BeautifulSoup(decoded, "html.parser")
        for tag in soup(["script", "style", "noscript"]):
            tag.decompose()
        if soup.title and soup.title.string:
            title_txt = soup.title.string.strip()
            extra_meta["html_title"] = title_txt
            doc.add_title(title_txt)
        for tag in soup.find_all(["h1", "h2", "h3", "h4", "p", "li", "table", "pre"]):
            if tag.name.startswith("h"):
                txt = tag.get_text(" ", strip=True)
                if txt:
                    doc.add_heading(txt, level=int(tag.name[1]))
            elif tag.name == "table":
                grid = [
                    [c.get_text(" ", strip=True) for c in tr.find_all(["th", "td"])]
                    for tr in tag.find_all("tr")
                ]
                grid = [r for r in grid if any(r)]
                if grid:
                    _add_table_to_docling(doc, grid[0], grid[1:])
            elif tag.name == "li":
                txt = tag.get_text(" ", strip=True)
                if txt:
                    doc.add_list_item(txt)
            elif tag.name == "pre":
                txt = tag.get_text("\n", strip=True)
                if txt:
                    doc.add_code(txt)
            else:
                txt = tag.get_text(" ", strip=True)
                if txt:
                    doc.add_text(DocItemLabel.PARAGRAPH, txt)
        return doc, warnings, extra_meta

    if ext == ".xml":
        decoded = data.decode("utf-8", errors="replace")
        root = ET.fromstring(decoded)
        extra_meta["root_tag"] = root.tag
        texts = [t.strip() for t in root.itertext() if t and t.strip()]
        if texts:
            doc.add_text(DocItemLabel.PARAGRAPH, "\n".join(texts))
        return doc, warnings, extra_meta

    if ext in {".png", ".jpg", ".jpeg", ".webp", ".tiff"}:
        image = Image.open(io.BytesIO(data))
        extra_meta["width"] = image.width
        extra_meta["height"] = image.height
        extra_meta["format"] = image.format
        prov = _make_page_prov(1)
        try:
            ocr_text = pytesseract.image_to_string(image).strip()
            extra_meta["ocr_engine"] = "tesseract"
            if ocr_text:
                doc.add_text(DocItemLabel.PARAGRAPH, ocr_text, prov=prov)
            else:
                doc.add_text(DocItemLabel.TEXT, f"[Image {image.width}x{image.height}]", prov=prov)
        except Exception as exc:
            extra_meta["ocr_engine"] = "unavailable"
            warnings.append(f"Tesseract OCR unavailable in environment: {exc}")
            doc.add_text(
                DocItemLabel.TEXT,
                f"[Image {image.width}x{image.height}; OCR unavailable in local env: {exc}]",
                prov=prov,
            )
        return doc, warnings, extra_meta

    # .md / .txt / legacy fallback: parse markdown headings, code fences, and tables
    decoded = data.decode("utf-8", errors="replace").replace("\r\n", "\n")
    in_code = False
    code_buf: list[str] = []
    table_buf: list[str] = []
    para_buf: list[str] = []

    def _flush_para() -> None:
        if para_buf:
            doc.add_text(DocItemLabel.PARAGRAPH, "\n".join(para_buf).strip())
            para_buf.clear()

    def _flush_table() -> None:
        if table_buf:
            headers, rows = _parse_markdown_table("\n".join(table_buf))
            if headers or rows:
                _add_table_to_docling(doc, headers, rows)
            else:
                doc.add_text(DocItemLabel.PARAGRAPH, "\n".join(table_buf))
            table_buf.clear()

    for line in decoded.splitlines():
        stripped = line.strip()
        if stripped.startswith("```"):
            _flush_para()
            _flush_table()
            if in_code:
                doc.add_code("\n".join(code_buf))
                code_buf.clear()
                in_code = False
            else:
                in_code = True
            continue
        if in_code:
            code_buf.append(line)
            continue
        if stripped.startswith("|") and "|" in stripped[1:]:
            _flush_para()
            table_buf.append(stripped)
            continue
        _flush_table()
        if not stripped:
            _flush_para()
            continue
        m_heading = HEADING_LINE_RE.match(stripped)
        if m_heading:
            _flush_para()
            lvl = len(m_heading.group(1))
            heading_txt = m_heading.group(2).strip()
            if lvl == 1:
                doc.add_title(heading_txt)
            else:
                doc.add_heading(heading_txt, level=lvl)
            continue
        if stripped.startswith(("- ", "* ")) or re.match(r"^\d+\.\s+", stripped):
            _flush_para()
            item_txt = re.sub(r"^(?:[-*]|\d+\.)\s+", "", stripped)
            doc.add_list_item(item_txt)
            continue
        para_buf.append(line.rstrip())

    _flush_para()
    _flush_table()
    if code_buf:
        doc.add_code("\n".join(code_buf))

    return doc, warnings, extra_meta
