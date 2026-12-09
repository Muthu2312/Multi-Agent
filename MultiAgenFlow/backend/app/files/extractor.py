"""Multi-format document content extraction, OCR, normalization, and chunking."""

from __future__ import annotations

import csv
import io
import json
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import Any

from bs4 import BeautifulSoup
from docx import Document as DocxDocument
from openpyxl import load_workbook
from PIL import Image
from pptx import Presentation
from pypdf import PdfReader
import pytesseract


@dataclass
class ExtractedDocumentContent:
    text: str
    doc_type: str
    metadata: dict[str, Any]


def normalize_text(raw: str) -> str:
    """Normalize line endings, excessive whitespace, and null bytes."""
    cleaned = raw.replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
    cleaned = re.sub(r"[ \t]+", " ", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def extract_content(extension: str, data: bytes, filename: str) -> ExtractedDocumentContent:
    """Extract normalized text and structured metadata from supported document formats."""
    ext = extension.lower()
    metadata: dict[str, Any] = {"source_filename": filename, "extension": ext}

    if ext == ".pdf":
        reader = PdfReader(io.BytesIO(data))
        pages_text: list[str] = []
        for idx, page in enumerate(reader.pages, start=1):
            page_txt = page.extract_text() or ""
            if page_txt.strip():
                pages_text.append(f"[Page {idx}]\n{page_txt}")
        metadata["page_count"] = len(reader.pages)
        text = "\n\n".join(pages_text)
        if not text.strip():
            metadata["ocr_recommended"] = True
            text = f"[Scanned PDF with {len(reader.pages)} page(s); no embedded text layer extracted]"
        return ExtractedDocumentContent(text=normalize_text(text), doc_type="pdf", metadata=metadata)

    if ext == ".docx":
        doc = DocxDocument(io.BytesIO(data))
        parts: list[str] = [p.text for p in doc.paragraphs if p.text.strip()]
        table_count = 0
        for table in doc.tables:
            table_count += 1
            rows_txt = [" | ".join(cell.text.strip() for cell in row.cells) for row in table.rows]
            parts.append(f"[Table {table_count}]\n" + "\n".join(rows_txt))
        metadata["paragraph_count"] = len(doc.paragraphs)
        metadata["table_count"] = table_count
        return ExtractedDocumentContent(
            text=normalize_text("\n\n".join(parts)), doc_type="docx", metadata=metadata
        )

    if ext == ".xlsx":
        wb = load_workbook(io.BytesIO(data), data_only=True, read_only=True)
        sheets_text: list[str] = []
        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            rows_txt: list[str] = []
            for row in ws.iter_rows(values_only=True):
                vals = [str(v) if v is not None else "" for v in row]
                if any(vals):
                    rows_txt.append(" | ".join(vals))
            sheets_text.append(f"[Sheet: {sheet_name}]\n" + "\n".join(rows_txt))
        metadata["sheet_names"] = list(wb.sheetnames)
        wb.close()
        return ExtractedDocumentContent(
            text=normalize_text("\n\n".join(sheets_text)),
            doc_type="spreadsheet",
            metadata=metadata,
        )

    if ext == ".pptx":
        prs = Presentation(io.BytesIO(data))
        slides_txt: list[str] = []
        for idx, slide in enumerate(prs.slides, start=1):
            shapes_txt = [
                shape.text.strip()
                for shape in slide.shapes
                if hasattr(shape, "text") and shape.text.strip()
            ]
            if shapes_txt:
                slides_txt.append(f"[Slide {idx}]\n" + "\n".join(shapes_txt))
        metadata["slide_count"] = len(prs.slides)
        return ExtractedDocumentContent(
            text=normalize_text("\n\n".join(slides_txt)),
            doc_type="presentation",
            metadata=metadata,
        )

    if ext == ".csv":
        decoded = data.decode("utf-8", errors="replace")
        reader = csv.reader(io.StringIO(decoded))
        rows = list(reader)
        metadata["row_count"] = len(rows)
        if rows:
            metadata["columns"] = rows[0]
        formatted = "\n".join(" | ".join(r) for r in rows)
        return ExtractedDocumentContent(
            text=normalize_text(formatted), doc_type="csv", metadata=metadata
        )

    if ext == ".json":
        decoded = data.decode("utf-8", errors="replace")
        parsed = json.loads(decoded)
        if isinstance(parsed, dict):
            metadata["top_level_keys"] = list(parsed.keys())[:30]
        elif isinstance(parsed, list):
            metadata["record_count"] = len(parsed)
        pretty = json.dumps(parsed, indent=2, ensure_ascii=False)
        return ExtractedDocumentContent(
            text=normalize_text(pretty), doc_type="json", metadata=metadata
        )

    if ext == ".html":
        decoded = data.decode("utf-8", errors="replace")
        soup = BeautifulSoup(decoded, "html.parser")
        for tag in soup(["script", "style", "noscript"]):
            tag.decompose()
        if soup.title and soup.title.string:
            metadata["html_title"] = soup.title.string.strip()
        return ExtractedDocumentContent(
            text=normalize_text(soup.get_text(separator="\n")),
            doc_type="html",
            metadata=metadata,
        )

    if ext == ".xml":
        decoded = data.decode("utf-8", errors="replace")
        root = ET.fromstring(decoded)
        metadata["root_tag"] = root.tag
        texts = [t.strip() for t in root.itertext() if t and t.strip()]
        return ExtractedDocumentContent(
            text=normalize_text("\n".join(texts)), doc_type="xml", metadata=metadata
        )

    if ext in {".png", ".jpg", ".jpeg", ".webp", ".tiff"}:
        image = Image.open(io.BytesIO(data))
        metadata["width"] = image.width
        metadata["height"] = image.height
        metadata["format"] = image.format
        try:
            ocr_text = pytesseract.image_to_string(image)
            metadata["ocr_engine"] = "tesseract"
        except Exception as exc:
            ocr_text = f"[Image {image.width}x{image.height}; OCR unavailable in local env: {exc}]"
            metadata["ocr_engine"] = "unavailable"
        return ExtractedDocumentContent(
            text=normalize_text(ocr_text), doc_type="image", metadata=metadata
        )

    # .txt, .md, legacy .doc/.xls fallback
    decoded = data.decode("utf-8", errors="replace")
    doc_type = "markdown" if ext == ".md" else "text"
    return ExtractedDocumentContent(
        text=normalize_text(decoded), doc_type=doc_type, metadata=metadata
    )


def chunk_text(text: str, chunk_size: int = 800, chunk_overlap: int = 120) -> list[str]:
    """Split normalized text into overlapping character chunks respecting word boundaries."""
    if not text:
        return []
    if len(text) <= chunk_size:
        return [text]

    chunks: list[str] = []
    start = 0
    step_back = min(chunk_overlap, chunk_size // 2)
    text_len = len(text)

    while start < text_len:
        end = min(start + chunk_size, text_len)
        if end < text_len:
            last_space = text.rfind(" ", start + max(1, chunk_size // 2), end)
            if last_space > start:
                end = last_space
        piece = text[start:end].strip()
        if piece:
            chunks.append(piece)
        if end >= text_len:
            break
        start = max(end - step_back, start + 1)

    return chunks
