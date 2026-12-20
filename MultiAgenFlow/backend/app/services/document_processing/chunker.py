"""Structure-aware chunking for NormalizedDocument (headings, tables, code, formulas, pages)."""

from __future__ import annotations

import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from app.core.config import Settings, get_settings
from app.rag.embeddings import TOKEN_RE
from app.services.document_processing.extraction_models import (
    NormalizedDocument,
    NormalizedElement,
    TableStructure,
)

SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")


def default_token_counter(text: str) -> int:
    """Count tokens using the embedding tokenizer vocabulary plus punctuation allowance."""
    if not text or not text.strip():
        return 0
    word_tokens = len(TOKEN_RE.findall(text.lower()))
    # Include mild overhead for markdown pipes, symbols, and operators
    ws_tokens = len(text.split())
    return max(word_tokens, ws_tokens, 1)


@dataclass(slots=True)
class ChunkingConfig:
    """Configurable parameters governing structure-aware document chunking."""

    max_tokens: int = 512
    min_tokens: int = 64
    overlap_tokens: int = 64
    max_section_tokens: int = 1024
    heading_aware: bool = True
    respect_page_boundaries: bool = False
    table_strategy: Literal["preserve_split_with_header", "keep_whole", "markdown_rows"] = (
        "preserve_split_with_header"
    )
    include_heading_context: bool = True

    @classmethod
    def from_settings(cls, settings: Settings | None = None) -> ChunkingConfig:
        cfg = settings or get_settings()
        return cls(
            max_tokens=cfg.chunk_max_tokens,
            min_tokens=cfg.chunk_min_tokens,
            overlap_tokens=cfg.chunk_overlap_tokens,
            max_section_tokens=cfg.chunk_max_section_tokens,
            heading_aware=cfg.chunk_heading_aware,
            table_strategy=cfg.chunk_table_strategy,
        )


@dataclass(slots=True)
class StructureAwareChunk:
    """Chunk retaining section hierarchy, page provenance, table metadata, and neighbor links."""

    chunk_id: str
    document_id: str
    chunk_index: int
    content: str
    page_number: int | None
    section_title: str | None
    heading_path: list[str]
    element_type: str
    source_element_ids: list[str]
    token_count: int
    previous_chunk_id: str | None = None
    next_chunk_id: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "chunk_id": self.chunk_id,
            "document_id": self.document_id,
            "chunk_index": self.chunk_index,
            "content": self.content,
            "page_number": self.page_number,
            "section_title": self.section_title,
            "heading_path": list(self.heading_path),
            "element_type": self.element_type,
            "source_element_ids": list(self.source_element_ids),
            "token_count": self.token_count,
            "previous_chunk_id": self.previous_chunk_id,
            "next_chunk_id": self.next_chunk_id,
            "metadata": dict(self.metadata),
        }


def _render_heading_prefix(heading_path: list[str]) -> str:
    if not heading_path:
        return ""
    return f"[Section: {' > '.join(heading_path)}]\n"


def _render_markdown_table(headers: list[str], rows: list[list[str]]) -> str:
    if not headers and not rows:
        return ""
    cols = headers or [f"Col {i + 1}" for i in range(len(rows[0]))]
    width = len(cols)
    lines = [
        "| " + " | ".join(str(c).replace("|", "\\|") for c in cols) + " |",
        "| " + " | ".join("---" for _ in cols) + " |",
    ]
    for row in rows:
        padded = list(row) + [""] * max(0, width - len(row))
        lines.append("| " + " | ".join(str(c).replace("|", "\\|") for c in padded[:width]) + " |")
    return "\n".join(lines)


def _render_table_embedding_text(
    *,
    heading_path: list[str],
    table: TableStructure,
    rows_subset: list[list[str]],
    markdown_body: str,
    include_heading: bool,
) -> str:
    prefix = _render_heading_prefix(heading_path) if include_heading else ""
    caption = f"Table Caption: {table.caption}\n" if table.caption else ""
    row_lines: list[str] = []
    if table.headers:
        for row in rows_subset:
            pairs = [
                f"{h}: {val}"
                for h, val in zip(table.headers, row)
                if str(val).strip()
            ]
            if pairs:
                row_lines.append("; ".join(pairs))
    semantic_summary = ("\n\nRow Summary:\n" + "\n".join(row_lines)) if row_lines else ""
    return f"{prefix}{caption}{markdown_body}{semantic_summary}".strip()


def _split_oversized_text(
    text: str,
    *,
    max_tokens: int,
    overlap_tokens: int,
    count_tokens: Callable[[str], int],
) -> list[str]:
    """Split oversized prose along sentence boundaries first, then word boundaries."""
    if count_tokens(text) <= max_tokens:
        return [text]

    sentences = [s.strip() for s in SENTENCE_SPLIT_RE.split(text.strip()) if s.strip()]
    if len(sentences) <= 1:
        # Word-level split preserving overlap
        words = text.split()
        pieces: list[str] = []
        idx = 0
        while idx < len(words):
            end = min(len(words), idx + max(1, max_tokens))
            while end > idx + 1 and count_tokens(" ".join(words[idx:end])) > max_tokens:
                end -= 1
            pieces.append(" ".join(words[idx:end]))
            if end >= len(words):
                break
            step_back = min(overlap_tokens, max(0, (end - idx) // 2))
            idx = max(idx + 1, end - step_back)
        return pieces

    pieces = []
    current: list[str] = []
    for sent in sentences:
        candidate = " ".join(current + [sent]).strip()
        if current and count_tokens(candidate) > max_tokens:
            pieces.append(" ".join(current).strip())
            # Keep trailing sentences up to overlap_tokens
            overlap_buf: list[str] = []
            for prev_sent in reversed(current):
                test_overlap = " ".join([prev_sent] + overlap_buf)
                if count_tokens(test_overlap) <= overlap_tokens:
                    overlap_buf.insert(0, prev_sent)
                else:
                    break
            current = overlap_buf + [sent]
            if count_tokens(" ".join(current)) > max_tokens:
                current = [sent]
        else:
            current.append(sent)

    if current:
        joined = " ".join(current).strip()
        if count_tokens(joined) > max_tokens:
            pieces.extend(
                _split_oversized_text(
                    joined,
                    max_tokens=max_tokens,
                    overlap_tokens=overlap_tokens,
                    count_tokens=count_tokens,
                )
            )
        else:
            pieces.append(joined)
    return [p for p in pieces if p]


def _make_chunk_id(document_id: str, chunk_index: int) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"maf-chunk:{document_id}:{chunk_index}"))


class StructureAwareChunker:
    """Splits a NormalizedDocument into heading-, page-, table-, and formula-aware chunks."""

    def __init__(
        self,
        config: ChunkingConfig | None = None,
        token_counter: Callable[[str], int] | None = None,
    ) -> None:
        self.config = config or ChunkingConfig.from_settings()
        self.count_tokens = token_counter or default_token_counter

    def chunk_document(self, doc: NormalizedDocument) -> list[StructureAwareChunk]:
        """Convert normalized document elements into linked StructureAwareChunk instances."""
        if not doc.elements:
            fallback_txt = doc.to_plain_text()
            if not fallback_txt:
                return []
            pieces = _split_oversized_text(
                fallback_txt,
                max_tokens=self.config.max_tokens,
                overlap_tokens=self.config.overlap_tokens,
                count_tokens=self.count_tokens,
            )
            chunks = [
                self._build_chunk(
                    doc=doc,
                    chunk_index=idx,
                    content=piece,
                    page_number=1,
                    heading_path=[],
                    element_type="text",
                    source_element_ids=[],
                    extra_meta={"page_numbers": [1]},
                )
                for idx, piece in enumerate(pieces)
            ]
            return self._link_chunks(chunks)

        chunks: list[StructureAwareChunk] = []
        buf_texts: list[str] = []
        buf_el_ids: list[str] = []
        buf_pages: list[int] = []
        buf_types: set[str] = set()
        buf_heading_path: list[str] = []

        def _flush_buffer() -> None:
            if not buf_texts:
                return
            heading_prefix = (
                _render_heading_prefix(buf_heading_path)
                if self.config.include_heading_context
                else ""
            )
            body = "\n\n".join(buf_texts).strip()
            full_text = f"{heading_prefix}{body}".strip()
            el_type = (
                next(iter(buf_types))
                if len(buf_types) == 1
                else ("list_item" if buf_types == {"list_item"} else "section")
            )
            first_page = buf_pages[0] if buf_pages else None
            unique_pages = sorted(set(buf_pages))

            budget = max(32, self.config.max_tokens - self.count_tokens(heading_prefix))
            pieces = _split_oversized_text(
                body,
                max_tokens=budget,
                overlap_tokens=self.config.overlap_tokens,
                count_tokens=self.count_tokens,
            )
            for piece in pieces:
                content = f"{heading_prefix}{piece}".strip()
                # Merge tiny trailing prose chunk backward into previous prose chunk in same section
                if (
                    chunks
                    and self.count_tokens(content) < self.config.min_tokens
                    and chunks[-1].heading_path == list(buf_heading_path)
                    and chunks[-1].element_type not in {"table", "code", "formula"}
                    and el_type not in {"table", "code", "formula"}
                    and (chunks[-1].token_count + self.count_tokens(piece))
                    <= self.config.max_section_tokens
                ):
                    prev = chunks[-1]
                    prev.content = f"{prev.content}\n\n{piece}".strip()
                    prev.token_count = self.count_tokens(prev.content)
                    prev.source_element_ids = list(
                        dict.fromkeys(prev.source_element_ids + list(buf_el_ids))
                    )
                    prev_pages = set(prev.metadata.get("page_numbers") or [])
                    prev_pages.update(unique_pages)
                    if prev_pages:
                        prev.metadata["page_numbers"] = sorted(prev_pages)
                    continue

                chunks.append(
                    self._build_chunk(
                        doc=doc,
                        chunk_index=len(chunks),
                        content=content,
                        page_number=first_page,
                        heading_path=list(buf_heading_path),
                        element_type=el_type,
                        source_element_ids=list(buf_el_ids),
                        extra_meta={"page_numbers": unique_pages} if unique_pages else {},
                    )
                )

            buf_texts.clear()
            buf_el_ids.clear()
            buf_pages.clear()
            buf_types.clear()

        for el in doc.elements:
            if el.element_type in {"title", "section_header"}:
                if self.config.heading_aware:
                    _flush_buffer()
                    buf_heading_path = list(el.heading_hierarchy)
                continue

            if el.element_type == "table" and el.table is not None:
                _flush_buffer()
                table_chunks = self._chunk_table_element(doc, el, start_index=len(chunks))
                chunks.extend(table_chunks)
                buf_heading_path = list(el.heading_hierarchy)
                continue

            if el.element_type in {"code", "formula"}:
                _flush_buffer()
                heading_prefix = (
                    _render_heading_prefix(el.heading_hierarchy)
                    if self.config.include_heading_context
                    else ""
                )
                wrapped = (
                    f"```\n{el.content}\n```"
                    if el.element_type == "code" and not el.content.startswith("```")
                    else (
                        f"$$\n{el.content}\n$$"
                        if el.element_type == "formula" and "$$" not in el.content
                        else el.content
                    )
                )
                content = f"{heading_prefix}{wrapped}".strip()
                if self.count_tokens(content) <= self.config.max_section_tokens:
                    chunks.append(
                        self._build_chunk(
                            doc=doc,
                            chunk_index=len(chunks),
                            content=content,
                            page_number=el.page_number,
                            heading_path=list(el.heading_hierarchy),
                            element_type=el.element_type,
                            source_element_ids=[el.element_id],
                            extra_meta={
                                "page_numbers": [el.page_number] if el.page_number else [],
                                "bbox": el.bbox.to_dict() if el.bbox else None,
                            },
                        )
                    )
                else:
                    # Large code block: split along line boundaries cleanly
                    lines = el.content.splitlines()
                    part_lines: list[str] = []
                    for ln in lines:
                        cand = "\n".join(part_lines + [ln])
                        if part_lines and self.count_tokens(cand) > self.config.max_tokens:
                            chunks.append(
                                self._build_chunk(
                                    doc=doc,
                                    chunk_index=len(chunks),
                                    content=f"{heading_prefix}```\n" + "\n".join(part_lines) + "\n```",
                                    page_number=el.page_number,
                                    heading_path=list(el.heading_hierarchy),
                                    element_type=el.element_type,
                                    source_element_ids=[el.element_id],
                                    extra_meta={"page_numbers": [el.page_number] if el.page_number else []},
                                )
                            )
                            part_lines = [ln]
                        else:
                            part_lines.append(ln)
                    if part_lines:
                        chunks.append(
                            self._build_chunk(
                                doc=doc,
                                chunk_index=len(chunks),
                                content=f"{heading_prefix}```\n" + "\n".join(part_lines) + "\n```",
                                page_number=el.page_number,
                                heading_path=list(el.heading_hierarchy),
                                element_type=el.element_type,
                                source_element_ids=[el.element_id],
                                extra_meta={"page_numbers": [el.page_number] if el.page_number else []},
                            )
                        )
                buf_heading_path = list(el.heading_hierarchy)
                continue

            # Prose, list_item, caption, footnote, picture text
            heading_changed = self.config.heading_aware and (
                list(el.heading_hierarchy) != buf_heading_path
            )
            page_changed = (
                self.config.respect_page_boundaries
                and buf_pages
                and el.page_number is not None
                and el.page_number != buf_pages[-1]
            )
            projected = "\n\n".join(buf_texts + [el.content])
            prefix_tokens = (
                self.count_tokens(_render_heading_prefix(buf_heading_path))
                if self.config.include_heading_context
                else 0
            )
            exceeds_budget = (
                bool(buf_texts)
                and (prefix_tokens + self.count_tokens(projected)) > self.config.max_tokens
            )

            if heading_changed or page_changed or exceeds_budget:
                _flush_buffer()

            buf_heading_path = list(el.heading_hierarchy)
            buf_texts.append(el.content)
            buf_el_ids.append(el.element_id)
            if el.page_number is not None:
                buf_pages.append(el.page_number)
            buf_types.add(el.element_type)

        _flush_buffer()
        return self._link_chunks(chunks)

    def _chunk_table_element(
        self,
        doc: NormalizedDocument,
        el: NormalizedElement,
        *,
        start_index: int,
    ) -> list[StructureAwareChunk]:
        table = el.table
        assert table is not None
        prefix_tokens = (
            self.count_tokens(_render_heading_prefix(el.heading_hierarchy))
            if self.config.include_heading_context
            else 0
        )

        full_md = table.markdown or _render_markdown_table(table.headers, table.rows)
        full_content = _render_table_embedding_text(
            heading_path=el.heading_hierarchy,
            table=table,
            rows_subset=table.rows,
            markdown_body=full_md,
            include_heading=self.config.include_heading_context,
        )

        if (
            self.config.table_strategy == "keep_whole"
            or not table.rows
            or self.count_tokens(full_content) <= self.config.max_tokens
        ):
            return [
                self._build_chunk(
                    doc=doc,
                    chunk_index=start_index,
                    content=full_content,
                    page_number=el.page_number,
                    heading_path=list(el.heading_hierarchy),
                    element_type="table",
                    source_element_ids=[el.element_id],
                    extra_meta={
                        "page_numbers": [el.page_number] if el.page_number else [],
                        "bbox": el.bbox.to_dict() if el.bbox else None,
                        "table_structure": table.to_dict(),
                        "is_split_table": False,
                    },
                )
            ]

        # Split large table into logical row groups while repeating headers in every chunk
        row_groups: list[list[list[str]]] = []
        current_rows: list[list[str]] = []
        header_overhead = prefix_tokens + self.count_tokens(
            _render_markdown_table(table.headers, [])
        )

        for row in table.rows:
            candidate_rows = current_rows + [row]
            cand_md = _render_markdown_table(table.headers, candidate_rows)
            cand_text = _render_table_embedding_text(
                heading_path=el.heading_hierarchy,
                table=table,
                rows_subset=candidate_rows,
                markdown_body=cand_md,
                include_heading=self.config.include_heading_context,
            )
            if current_rows and (
                self.count_tokens(cand_text) > self.config.max_tokens
                and self.count_tokens(cand_text) > header_overhead
            ):
                row_groups.append(current_rows)
                current_rows = [row]
            else:
                current_rows = candidate_rows

        if current_rows:
            row_groups.append(current_rows)

        total_parts = len(row_groups)
        out: list[StructureAwareChunk] = []
        for part_idx, rows_slice in enumerate(row_groups):
            slice_md = _render_markdown_table(table.headers, rows_slice)
            slice_struct = TableStructure(
                headers=list(table.headers),
                rows=rows_slice,
                num_rows=len(rows_slice),
                num_cols=table.num_cols,
                markdown=slice_md,
                caption=table.caption,
            )
            content = _render_table_embedding_text(
                heading_path=el.heading_hierarchy,
                table=slice_struct,
                rows_subset=rows_slice,
                markdown_body=slice_md,
                include_heading=self.config.include_heading_context,
            )
            out.append(
                self._build_chunk(
                    doc=doc,
                    chunk_index=start_index + part_idx,
                    content=content,
                    page_number=el.page_number,
                    heading_path=list(el.heading_hierarchy),
                    element_type="table",
                    source_element_ids=[el.element_id],
                    extra_meta={
                        "page_numbers": [el.page_number] if el.page_number else [],
                        "bbox": el.bbox.to_dict() if el.bbox else None,
                        "table_structure": slice_struct.to_dict(),
                        "is_split_table": total_parts > 1,
                        "table_part": part_idx + 1,
                        "table_total_parts": total_parts,
                    },
                )
            )
        return out

    def _build_chunk(
        self,
        *,
        doc: NormalizedDocument,
        chunk_index: int,
        content: str,
        page_number: int | None,
        heading_path: list[str],
        element_type: str,
        source_element_ids: list[str],
        extra_meta: dict[str, Any] | None = None,
    ) -> StructureAwareChunk:
        section_title = heading_path[-1] if heading_path else None
        meta = {
            "source_filename": doc.source_filename,
            "extraction_engine": doc.extraction_engine,
            "model_id": doc.model_id,
            "file_extension": doc.file_extension,
            "page_number": page_number,
            "section_title": section_title,
            "heading_path": list(heading_path),
            "element_type": element_type,
            "source_element_ids": list(source_element_ids),
            **(extra_meta or {}),
        }
        return StructureAwareChunk(
            chunk_id=_make_chunk_id(doc.document_id, chunk_index),
            document_id=doc.document_id,
            chunk_index=chunk_index,
            content=content,
            page_number=page_number,
            section_title=section_title,
            heading_path=list(heading_path),
            element_type=element_type,
            source_element_ids=list(source_element_ids),
            token_count=self.count_tokens(content),
            metadata=meta,
        )

    def _link_chunks(self, chunks: list[StructureAwareChunk]) -> list[StructureAwareChunk]:
        for idx, ch in enumerate(chunks):
            ch.chunk_index = idx
            ch.chunk_id = _make_chunk_id(ch.document_id, idx)
        for idx, ch in enumerate(chunks):
            ch.previous_chunk_id = chunks[idx - 1].chunk_id if idx > 0 else None
            ch.next_chunk_id = chunks[idx + 1].chunk_id if idx + 1 < len(chunks) else None
            ch.metadata["previous_chunk_id"] = ch.previous_chunk_id
            ch.metadata["next_chunk_id"] = ch.next_chunk_id
        return chunks
