"""High-level ExtractionService orchestrating conversion, normalization, and artifact persistence."""

from __future__ import annotations

import json
from pathlib import Path

from app.core.config import Settings, get_settings
from app.core.minio_client import put_object_bytes
from app.observability.logging import get_logger
from app.services.document_processing.docling_service import DoclingService
from app.services.document_processing.extraction_models import (
    ExtractionOutputBundle,
    NormalizedDocument,
)

logger = get_logger("extraction_service")


def build_artifact_keys(
    *,
    prefix: str,
    tenant_id: str,
    project_id: str,
    document_id: str,
    version: int,
) -> tuple[str, str, str]:
    """Return object storage keys for normalized JSON, DocLang XML, and Markdown artifacts."""
    clean_prefix = prefix.strip("/") or "docling-artifacts"
    base = f"tenants/{tenant_id}/projects/{project_id}/{clean_prefix}/{document_id}/v{version}"
    return (
        f"{base}/extraction.json",
        f"{base}/document.doclang.xml",
        f"{base}/document.md",
    )


class ExtractionService:
    """Coordinates Granite Docling V2 extraction and object-storage artifact preservation."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        docling_service: DoclingService | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._docling = docling_service or DoclingService(self._settings)

    def extract_and_store(
        self,
        *,
        tenant_id: str,
        project_id: str,
        document_id: str,
        version: int,
        filename: str,
        extension: str,
        mime_type: str,
        data: bytes,
        storage_bucket: str | None = None,
        persist_artifacts: bool = True,
    ) -> ExtractionOutputBundle:
        """Extract normalized structured content and persist raw DocLang/Markdown/JSON artifacts."""
        normalized: NormalizedDocument = self._docling.extract_bytes(
            document_id=document_id,
            filename=Path(filename).name or filename,
            extension=extension,
            mime_type=mime_type,
            data=data,
        )

        bucket = storage_bucket or self._settings.minio_default_bucket
        artifact_key: str | None = None
        doclang_key: str | None = None
        markdown_key: str | None = None

        if persist_artifacts:
            json_key, dl_key, md_key = build_artifact_keys(
                prefix=self._settings.docling_artifact_prefix,
                tenant_id=tenant_id,
                project_id=project_id,
                document_id=document_id,
                version=version,
            )
            artifact_payload = json.dumps(
                normalized.to_artifact_dict(), ensure_ascii=False, indent=2
            ).encode("utf-8")

            put_object_bytes(
                bucket=bucket,
                object_key=json_key,
                data=artifact_payload,
                content_type="application/json",
            )
            put_object_bytes(
                bucket=bucket,
                object_key=dl_key,
                data=normalized.doclang_xml.encode("utf-8"),
                content_type="application/xml",
            )
            put_object_bytes(
                bucket=bucket,
                object_key=md_key,
                data=normalized.markdown.encode("utf-8"),
                content_type="text/markdown",
            )
            artifact_key = json_key
            doclang_key = dl_key
            markdown_key = md_key

            normalized.artifact_bucket = bucket
            normalized.artifact_key = artifact_key
            normalized.doclang_artifact_key = doclang_key
            normalized.markdown_artifact_key = markdown_key
            logger.info(
                "extraction_artifacts_persisted",
                document_id=document_id,
                artifact_key=artifact_key,
            )

        return ExtractionOutputBundle(
            normalized=normalized,
            artifact_bucket=bucket if persist_artifacts else None,
            artifact_key=artifact_key,
            doclang_artifact_key=doclang_key,
            markdown_artifact_key=markdown_key,
        )
