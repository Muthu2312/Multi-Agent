"""Granite Docling V2 document extraction, conversion, and DocLang normalization package."""

from app.services.document_processing.chunker import (
    ChunkingConfig,
    StructureAwareChunk,
    StructureAwareChunker,
    default_token_counter,
)
from app.services.document_processing.docling_service import DoclingService
from app.services.document_processing.document_converter import (
    ALL_SUPPORTED_EXTRACTION_EXTENSIONS,
    DOCLING_STRUCTURED_EXTENSIONS,
    VISUAL_VLM_EXTENSIONS,
    DoclingRuntimeStatus,
    clear_converter_cache,
    get_docling_runtime_status,
    get_or_create_document_converter,
    is_docling_runtime_available,
)
from app.services.document_processing.document_normalizer import (
    build_structured_docling_document,
    normalize_docling_document,
)
from app.services.document_processing.exceptions import (
    DocLangNormalizationError,
    DoclingConversionError,
    DoclingModelUnavailableError,
    DoclingTimeoutError,
    DocumentProcessingError,
    UnsupportedDocumentFormatError,
)
from app.services.document_processing.extraction_models import (
    BoundingBoxData,
    ExtractionOutputBundle,
    NormalizedDocument,
    NormalizedElement,
    TableStructure,
)
from app.services.document_processing.extraction_service import (
    ExtractionService,
    build_artifact_keys,
)

__all__ = [
    "ALL_SUPPORTED_EXTRACTION_EXTENSIONS",
    "BoundingBoxData",
    "ChunkingConfig",
    "DOCLING_STRUCTURED_EXTENSIONS",
    "StructureAwareChunk",
    "StructureAwareChunker",
    "default_token_counter",
    "DocLangNormalizationError",
    "DoclingConversionError",
    "DoclingModelUnavailableError",
    "DoclingRuntimeStatus",
    "DoclingService",
    "DoclingTimeoutError",
    "DocumentProcessingError",
    "ExtractionOutputBundle",
    "ExtractionService",
    "NormalizedDocument",
    "NormalizedElement",
    "TableStructure",
    "UnsupportedDocumentFormatError",
    "VISUAL_VLM_EXTENSIONS",
    "build_artifact_keys",
    "build_structured_docling_document",
    "clear_converter_cache",
    "get_docling_runtime_status",
    "get_or_create_document_converter",
    "is_docling_runtime_available",
    "normalize_docling_document",
]
