"""Docling DocumentConverter factory configured for IBM Granite Docling V2."""

from __future__ import annotations

import importlib.util
import os
import threading
from dataclasses import dataclass
from typing import Any

from app.core.config import Settings, get_settings
from app.observability.logging import get_logger
from app.services.document_processing.exceptions import DoclingModelUnavailableError

logger = get_logger("docling_converter")

VISUAL_VLM_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg", ".webp", ".tiff"}
DOCLING_STRUCTURED_EXTENSIONS = {".docx", ".pptx", ".xlsx", ".html", ".md", ".csv"}
ALL_SUPPORTED_EXTRACTION_EXTENSIONS = VISUAL_VLM_EXTENSIONS | DOCLING_STRUCTURED_EXTENSIONS | {
    ".txt",
    ".json",
    ".xml",
    ".doc",
    ".xls",
}

_converter_lock = threading.Lock()
_converter_cache: dict[tuple[Any, ...], Any] = {}


@dataclass(frozen=True, slots=True)
class DoclingRuntimeStatus:
    """Describes whether full Docling VLM runtime is installed and how it is configured."""

    docling_installed: bool
    vlm_pipeline_available: bool
    preset: str
    model_id: str
    device: str
    gpu_enabled: bool
    remote_vlm_api_configured: bool


def is_docling_runtime_available() -> bool:
    """Return True if the full `docling` package and VlmPipeline are importable."""
    return (
        importlib.util.find_spec("docling") is not None
        and importlib.util.find_spec("docling.pipeline.vlm_pipeline") is not None
    )


def get_docling_runtime_status(settings: Settings | None = None) -> DoclingRuntimeStatus:
    cfg = settings or get_settings()
    installed = is_docling_runtime_available()
    return DoclingRuntimeStatus(
        docling_installed=installed,
        vlm_pipeline_available=installed,
        preset=cfg.resolved_docling_preset,
        model_id=cfg.docling_model_id,
        device=cfg.docling_device,
        gpu_enabled=cfg.docling_enable_gpu,
        remote_vlm_api_configured=bool(cfg.docling_vlm_api_url.strip()),
    )


def _configure_cache_environment(settings: Settings) -> None:
    cache_dir = settings.docling_model_cache_dir.strip()
    if cache_dir:
        os.makedirs(cache_dir, exist_ok=True)
        os.environ.setdefault("HF_HOME", cache_dir)
        os.environ.setdefault("HUGGINGFACE_HUB_CACHE", cache_dir)


def build_vlm_options(settings: Settings) -> tuple[Any, Any]:
    """Build official Docling VlmConvertOptions and VlmPipelineOptions for Granite Docling V2."""
    try:
        from docling.datamodel.pipeline_options import VlmConvertOptions, VlmPipelineOptions
    except ImportError as exc:
        raise DoclingModelUnavailableError(
            "Docling VLM runtime is not installed. Install `requirements-docling.txt` on the worker.",
            model_id=settings.docling_model_id,
        ) from exc

    preset = settings.resolved_docling_preset
    api_url = settings.docling_vlm_api_url.strip()

    if api_url:
        from docling.datamodel.vlm_engine_options import ApiVlmEngineOptions, VlmEngineType

        headers: dict[str, str] = {}
        if settings.docling_vlm_api_key.strip():
            headers["Authorization"] = f"Bearer {settings.docling_vlm_api_key.strip()}"

        engine_options = ApiVlmEngineOptions(
            engine_type=VlmEngineType.API,
            url=api_url,
            headers=headers,
            params={
                "model": settings.docling_model_id,
                "max_tokens": 4096,
                "temperature": 0.0,
            },
            timeout=float(settings.docling_timeout),
        )
        vlm_options = VlmConvertOptions.from_preset(preset, engine_options=engine_options)
        pipeline_options = VlmPipelineOptions(
            enable_remote_services=True,
            vlm_options=vlm_options,
            generate_page_images=True,
        )
        return vlm_options, pipeline_options

    try:
        from docling.datamodel.vlm_engine_options import TransformersVlmEngineOptions

        kwargs: dict[str, Any] = {"trust_remote_code": True}
        if settings.docling_device != "auto":
            kwargs["device"] = settings.docling_device
        elif settings.docling_enable_gpu:
            kwargs["device"] = "cuda"
        engine_options = TransformersVlmEngineOptions(**kwargs)
        vlm_options = VlmConvertOptions.from_preset(preset, engine_options=engine_options)
    except Exception:
        # Fall back to Docling AUTO_INLINE engine selection for the preset
        vlm_options = VlmConvertOptions.from_preset(preset)

    pipeline_options = VlmPipelineOptions(
        vlm_options=vlm_options,
        generate_page_images=True,
    )
    return vlm_options, pipeline_options


def get_or_create_document_converter(settings: Settings | None = None) -> Any:
    """Return a cached Docling DocumentConverter configured for VLM + native structured inputs."""
    cfg = settings or get_settings()
    if not is_docling_runtime_available():
        raise DoclingModelUnavailableError(
            "Docling VLM runtime is not installed in this Python environment.",
            model_id=cfg.docling_model_id,
        )

    cache_key = (
        cfg.docling_model_id,
        cfg.resolved_docling_preset,
        cfg.docling_device,
        cfg.docling_enable_gpu,
        cfg.docling_vlm_api_url.strip(),
        cfg.docling_timeout,
        cfg.docling_model_cache_dir,
    )

    with _converter_lock:
        existing = _converter_cache.get(cache_key)
        if existing is not None:
            return existing

        _configure_cache_environment(cfg)

        from docling.datamodel.base_models import InputFormat
        from docling.document_converter import DocumentConverter, ImageFormatOption, PdfFormatOption
        from docling.pipeline.vlm_pipeline import VlmPipeline

        _, pipeline_options = build_vlm_options(cfg)

        format_options: dict[Any, Any] = {
            InputFormat.PDF: PdfFormatOption(
                pipeline_cls=VlmPipeline,
                pipeline_options=pipeline_options,
            ),
            InputFormat.IMAGE: ImageFormatOption(
                pipeline_cls=VlmPipeline,
                pipeline_options=pipeline_options,
            ),
        }

        converter = DocumentConverter(format_options=format_options)
        _converter_cache[cache_key] = converter
        logger.info(
            "docling_converter_initialized",
            model_id=cfg.docling_model_id,
            preset=cfg.resolved_docling_preset,
            device=cfg.docling_device,
            gpu_enabled=cfg.docling_enable_gpu,
            remote_api=bool(cfg.docling_vlm_api_url.strip()),
        )
        return converter


def clear_converter_cache() -> None:
    """Clear cached Docling converters (useful for tests and config reloads)."""
    with _converter_lock:
        _converter_cache.clear()
