"""Domain exceptions for Granite Docling V2 document extraction and normalization."""

from __future__ import annotations

from app.core.exceptions import AppError


class DocumentProcessingError(AppError):
    """Base error raised during document conversion, extraction, or normalization."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "DOCUMENT_PROCESSING_ERROR",
        status_code: int = 500,
        details: dict | None = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=status_code, details=details)


class UnsupportedDocumentFormatError(DocumentProcessingError):
    """Raised when a document extension or MIME type is unsupported for extraction."""

    def __init__(self, extension: str) -> None:
        super().__init__(
            f"Unsupported document format for extraction: '{extension}'.",
            code="UNSUPPORTED_DOCUMENT_FORMAT",
            status_code=400,
            details={"extension": extension},
        )


class DoclingModelUnavailableError(DocumentProcessingError):
    """Raised when Granite Docling V2 runtime or model weights are unavailable."""

    def __init__(self, message: str, *, model_id: str = "") -> None:
        super().__init__(
            message,
            code="DOCLING_MODEL_UNAVAILABLE",
            status_code=503,
            details={"model_id": model_id} if model_id else None,
        )


class DoclingTimeoutError(DocumentProcessingError):
    """Raised when Docling document extraction exceeds configured timeout."""

    def __init__(self, timeout_seconds: int, *, filename: str = "") -> None:
        super().__init__(
            f"Document extraction timed out after {timeout_seconds}s.",
            code="DOCLING_EXTRACTION_TIMEOUT",
            status_code=504,
            details={"timeout_seconds": timeout_seconds, "filename": filename},
        )


class DoclingConversionError(DocumentProcessingError):
    """Raised when Docling conversion fails on corrupted or unreadable input."""

    def __init__(self, message: str, *, filename: str = "") -> None:
        super().__init__(
            message,
            code="DOCLING_CONVERSION_FAILED",
            status_code=422,
            details={"filename": filename} if filename else None,
        )


class DocLangNormalizationError(DocumentProcessingError):
    """Raised when normalizing Docling / DocLang output into structured elements fails."""

    def __init__(self, message: str) -> None:
        super().__init__(
            message,
            code="DOCLANG_NORMALIZATION_FAILED",
            status_code=500,
        )
