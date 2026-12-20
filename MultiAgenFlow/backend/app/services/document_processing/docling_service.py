"""Granite Docling V2 extraction service with format routing, timeouts, and cleanup."""

from __future__ import annotations

import concurrent.futures
import tempfile
import time
from pathlib import Path
from typing import Any

from app.core.config import Settings, get_settings
from app.observability.logging import get_logger
from app.services.document_processing.document_converter import (
    ALL_SUPPORTED_EXTRACTION_EXTENSIONS,
    DOCLING_STRUCTURED_EXTENSIONS,
    VISUAL_VLM_EXTENSIONS,
    get_or_create_document_converter,
    is_docling_runtime_available,
)
from app.services.document_processing.document_normalizer import (
    build_structured_docling_document,
    normalize_docling_document,
)
from app.services.document_processing.exceptions import (
    DoclingConversionError,
    DoclingModelUnavailableError,
    DoclingTimeoutError,
    UnsupportedDocumentFormatError,
)
from app.services.document_processing.extraction_models import NormalizedDocument

logger = get_logger("docling_service")


class DoclingService:
    """Extracts structured DocLang / Markdown / JSON documents using Granite Docling V2."""

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()

    def _run_converter_with_timeout(self, converter: Any, file_path: Path) -> Any:
        timeout = max(5, int(self._settings.docling_timeout))
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(converter.convert, str(file_path))
            try:
                return future.result(timeout=timeout)
            except concurrent.futures.TimeoutError as exc:
                raise DoclingTimeoutError(timeout, filename=file_path.name) from exc

    def extract_bytes(
        self,
        *,
        document_id: str,
        filename: str,
        extension: str,
        mime_type: str,
        data: bytes,
    ) -> NormalizedDocument:
        """Convert uploaded document bytes into a canonical NormalizedDocument."""
        ext = extension.lower()
        if not ext.startswith("."):
            ext = f".{ext}"

        if ext not in ALL_SUPPORTED_EXTRACTION_EXTENSIONS:
            raise UnsupportedDocumentFormatError(ext)

        if not data:
            raise DoclingConversionError("Uploaded file bytes are empty.", filename=filename)

        started_ns = time.perf_counter()
        use_docling = (
            self._settings.docling_enabled
            and (ext in VISUAL_VLM_EXTENSIONS or ext in DOCLING_STRUCTURED_EXTENSIONS)
            and is_docling_runtime_available()
        )

        if use_docling:
            try:
                converter = get_or_create_document_converter(self._settings)
                with tempfile.TemporaryDirectory(prefix="docling_") as tmp_dir:
                    safe_name = Path(filename).name or f"document{ext}"
                    tmp_path = Path(tmp_dir) / safe_name
                    tmp_path.write_bytes(data)
                    conv_result = self._run_converter_with_timeout(converter, tmp_path)

                docling_doc = getattr(conv_result, "document", None)
                if docling_doc is None:
                    raise DoclingConversionError(
                        "Docling converter returned an empty document.", filename=filename
                    )

                elapsed_ms = int((time.perf_counter() - started_ns) * 1000)
                is_visual = ext in VISUAL_VLM_EXTENSIONS
                engine_name = (
                    "granite_docling_v2" if is_visual else "docling_structured_backend"
                )
                model_id = (
                    self._settings.docling_model_id if is_visual else "docling-native-parser"
                )
                model_ver = (
                    self._settings.resolved_docling_preset if is_visual else "docling-2.159.1"
                )

                normalized = normalize_docling_document(
                    docling_doc,
                    document_id=document_id,
                    source_filename=filename,
                    mime_type=mime_type,
                    file_extension=ext,
                    extraction_engine=engine_name,
                    model_id=model_id,
                    model_version=model_ver,
                    processing_duration_ms=elapsed_ms,
                    extra_metadata={"conversion_path": "vlm" if is_visual else "native_backend"},
                )
                logger.info(
                    "docling_extraction_succeeded",
                    document_id=document_id,
                    engine=engine_name,
                    pages=normalized.total_pages,
                    elements=normalized.total_elements,
                    tables=normalized.table_count,
                    duration_ms=elapsed_ms,
                )
                return normalized
            except DoclingTimeoutError:
                raise
            except Exception as exc:
                if not self._settings.docling_allow_fallback:
                    if isinstance(exc, DoclingModelUnavailableError):
                        raise
                    raise DoclingConversionError(
                        f"Docling extraction failed for '{filename}': {exc}",
                        filename=filename,
                    ) from exc
                logger.warning(
                    "docling_fallback_triggered",
                    document_id=document_id,
                    filename=filename,
                    reason=str(exc),
                )

        elif (
            self._settings.docling_enabled
            and ext in VISUAL_VLM_EXTENSIONS
            and not self._settings.docling_allow_fallback
        ):
            raise DoclingModelUnavailableError(
                "Granite Docling V2 runtime is required (DOCLING_ALLOW_FALLBACK=false) but not installed.",
                model_id=self._settings.docling_model_id,
            )

        # Structured deterministic fallback producing a valid DoclingDocument + DocLang XML
        try:
            docling_doc, warnings, extra_meta = build_structured_docling_document(
                filename=filename,
                extension=ext,
                data=data,
            )
        except Exception as exc:
            raise DoclingConversionError(
                f"Document parsing failed for '{filename}': {exc}",
                filename=filename,
            ) from exc

        elapsed_ms = int((time.perf_counter() - started_ns) * 1000)
        engine_name = (
            "structured_docling_fallback"
            if ext in VISUAL_VLM_EXTENSIONS
            else "structured_format_parser"
        )
        normalized = normalize_docling_document(
            docling_doc,
            document_id=document_id,
            source_filename=filename,
            mime_type=mime_type,
            file_extension=ext,
            extraction_engine=engine_name,
            model_id="docling-core-structured",
            model_version="doclang-0.11",
            processing_duration_ms=elapsed_ms,
            warnings=warnings,
            extra_metadata={**extra_meta, "conversion_path": "structured_fallback"},
        )
        return normalized
