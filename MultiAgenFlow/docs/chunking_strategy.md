# Structure-Aware Chunking Strategy

Implemented in `backend/app/services/document_processing/chunker.py` (`StructureAwareChunker`).

## Core Rules

1. **Heading Boundaries**: When `CHUNK_HEADING_AWARE=true`, `title` and `section_header` elements close the active prose buffer so sections never bleed together. Every chunk carries `section_title`, `heading_path` (`["Section", "Subsection"]`), and an inline `[Section: ...]` context header for embeddings.
2. **Table Preservation & Header Repetition**:
   - Tables stay typed as `element_type="table"` with structured headers, rows, markdown, and semantic row summaries (`metadata["table_structure"]`).
   - Under `CHUNK_TABLE_STRATEGY=preserve_split_with_header`, oversized tables split along logical row boundaries while **repeating the header row** in every chunk (`is_split_table=true`, `table_part`, `table_total_parts`).
3. **Formulas & Code Blocks**: `formula` (`$$...$$`) and `code` (` ```...``` `) elements are kept atomic up to `CHUNK_MAX_SECTION_TOKENS`; oversized code blocks split strictly along line boundaries.
4. **Oversized Prose & Orphan Merging**: Long paragraphs split at sentence boundaries with `CHUNK_OVERLAP_TOKENS` overlap; tiny trailing prose fragments (`< CHUNK_MIN_TOKENS`) in the same section merge backward.
5. **Chunk Linkage**: Every persisted chunk stores `previous_chunk_id` and `next_chunk_id` for sequential neighborhood expansion.

## Configurable Settings

| Setting | Default | Description |
| --- | --- | --- |
| `CHUNK_MAX_TOKENS` | `512` | Target token budget per chunk |
| `CHUNK_MIN_TOKENS` | `64` | Minimum prose chunk threshold before backward merge |
| `CHUNK_OVERLAP_TOKENS` | `64` | Sentence/word overlap on split prose |
| `CHUNK_MAX_SECTION_TOKENS` | `1024` | Ceiling for atomic formulas/code/merged prose |
| `CHUNK_HEADING_AWARE` | `true` | Flush buffers on section heading transitions |
| `CHUNK_TABLE_STRATEGY` | `preserve_split_with_header` | `preserve_split_with_header`, `keep_whole`, or `markdown_rows` |
