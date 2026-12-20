# IBM Granite Docling V2 Integration

## Why Granite Docling V2 Instead of Basic OCR

Basic OCR (`pypdf` text extraction + Tesseract) treats pages as flat character streams: it loses multi-column reading order, breaks table headers from row cells, mangles mathematical formulas, and omits hierarchical section context.

**Granite Docling V2** (`ibm-granite/granite-docling-v2-500m` and `ibm-granite/granite-docling-v2-2b`, plus predecessor `ibm-granite/granite-docling-258M`) is an end-to-end Vision-Language Model integrated into Docling's `VlmPipeline` that converts page images directly into structured **DocLang** markup—preserving layout blocks, tables, equations, code blocks, captions, and reading order with bounding boxes and page provenance.

## Format-Specific Routing (`document_converter.py` & `docling_service.py`)

Not all formats use the VLM image model:

| Format Group | Extensions | Conversion Engine |
| --- | --- | --- |
| **Visual VLM Formats** | `.pdf`, `.png`, `.jpg`, `.jpeg`, `.webp`, `.tiff` | Docling `VlmPipeline` (`VlmConvertOptions.from_preset(...)`) running `granite_docling_v2_500m` / `granite_docling_v2_2b` via local Transformers (`TransformersVlmEngineOptions`) or remote OpenAI-compatible vLLM endpoint (`ApiVlmEngineOptions`). |
| **Structured Office & Markup** | `.docx`, `.pptx`, `.xlsx`, `.html`, `.md`, `.csv` | Docling native structured document backends (or deterministic `docling-core` parser fallback). |
| **Plain / Semi-Structured Text** | `.txt`, `.json`, `.xml`, `.doc`, `.xls` | Deterministic `build_structured_docling_document` producing a valid `DoclingDocument` and `<doclang version="0.11">` XML. |

## Runtime Configuration (`backend/app/core/config.py`)

```env
DOCLING_ENABLED=true
DOCLING_MODEL_ID=ibm-granite/granite-docling-v2-500m
DOCLING_PRESET=
DOCLING_DEVICE=auto
DOCLING_ENABLE_GPU=false
DOCLING_BATCH_SIZE=4
DOCLING_MODEL_CACHE_DIR=/var/cache/docling
DOCLING_TIMEOUT=300
DOCLING_VLM_API_URL=
DOCLING_VLM_API_KEY=
DOCLING_ALLOW_FALLBACK=true
```
