"""File upload validation, MIME magic-byte verification, and security scanning."""

from __future__ import annotations

import hashlib
import io
import zipfile
from dataclasses import dataclass
from pathlib import Path

from app.core.config import get_settings
from app.core.exceptions import AppError

ALLOWED_EXTENSIONS: dict[str, set[str]] = {
    ".pdf": {"application/pdf"},
    ".docx": {
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "application/zip",
        "application/octet-stream",
    },
    ".doc": {"application/msword", "application/octet-stream"},
    ".txt": {"text/plain"},
    ".md": {"text/markdown", "text/plain"},
    ".csv": {"text/csv", "text/plain", "application/csv"},
    ".xlsx": {
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "application/zip",
        "application/octet-stream",
    },
    ".xls": {"application/vnd.ms-excel", "application/octet-stream"},
    ".json": {"application/json", "text/json", "text/plain"},
    ".xml": {"application/xml", "text/xml", "text/plain"},
    ".html": {"text/html", "text/plain"},
    ".pptx": {
        "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        "application/zip",
        "application/octet-stream",
    },
    ".png": {"image/png"},
    ".jpg": {"image/jpeg"},
    ".jpeg": {"image/jpeg"},
    ".webp": {"image/webp"},
    ".tiff": {"image/tiff"},
}

MAX_FILE_SIZE_BYTES = 50 * 1024 * 1024  # 50 MB default per file
MAX_ZIP_UNCOMPRESSED_BYTES = 150 * 1024 * 1024  # ZIP bomb protection


@dataclass
class FileValidationResult:
    safe_filename: str
    extension: str
    mime_type: str
    size_bytes: int
    checksum_sha256: str
    scan_findings: list[str]


def sanitize_filename(raw_name: str) -> str:
    name = Path(raw_name).name.strip().replace("\x00", "")
    return name or "unnamed_file"


def validate_extension_and_mime(filename: str, mime_type: str, size_bytes: int) -> tuple[str, str]:
    settings = get_settings()
    allowed_exts = {e.lower() for e in settings.allowed_upload_extensions} & set(ALLOWED_EXTENSIONS.keys())
    max_bytes = max(1, int(settings.max_upload_size_bytes or MAX_FILE_SIZE_BYTES))

    safe_name = sanitize_filename(filename)
    ext = Path(safe_name).suffix.lower()
    if ext not in allowed_exts:
        raise AppError(
            code="UNSUPPORTED_FILE_TYPE",
            message=f"File extension '{ext or 'none'}' is not supported.",
            status_code=400,
        )
    if size_bytes <= 0:
        raise AppError(code="EMPTY_FILE", message="Uploaded file cannot be empty.", status_code=400)
    if size_bytes > max_bytes:
        raise AppError(
            code="FILE_TOO_LARGE",
            message=f"File exceeds maximum allowed size of {max_bytes // (1024 * 1024)} MB.",
            status_code=413,
        )
    norm_mime = mime_type.split(";")[0].strip().lower()
    if norm_mime and norm_mime != "application/octet-stream":
        allowed_mimes = ALLOWED_EXTENSIONS[ext]
        if norm_mime not in allowed_mimes:
            raise AppError(
                code="MIME_MISMATCH",
                message=f"MIME type '{norm_mime}' does not match extension '{ext}'.",
                status_code=400,
            )
    return safe_name, ext


def validate_and_scan_bytes(
    *,
    filename: str,
    mime_type: str,
    data: bytes,
) -> FileValidationResult:
    safe_name, ext = validate_extension_and_mime(filename, mime_type, len(data))

    # Reject executable binaries masquerading as documents
    if data.startswith(b"MZ") or data.startswith(b"\x7fELF") or data.startswith(b"\xca\xfe\xba\xbe"):
        raise AppError(
            code="SECURITY_SCAN_FAILED",
            message="Executable binary signatures are blocked by file security policy.",
            status_code=400,
        )

    # Magic-byte verification for binary formats
    if ext == ".pdf" and not data.lstrip().startswith(b"%PDF-"):
        raise AppError(code="INVALID_MAGIC_BYTES", message="Invalid PDF header.", status_code=400)
    if ext == ".png" and not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise AppError(code="INVALID_MAGIC_BYTES", message="Invalid PNG signature.", status_code=400)
    if ext in {".jpg", ".jpeg"} and not data.startswith(b"\xff\xd8\xff"):
        raise AppError(code="INVALID_MAGIC_BYTES", message="Invalid JPEG signature.", status_code=400)
    if ext in {".docx", ".xlsx", ".pptx"}:
        if not data.startswith(b"PK\x03\x04"):
            raise AppError(
                code="INVALID_MAGIC_BYTES",
                message=f"Invalid OOXML archive signature for '{ext}'.",
                status_code=400,
            )
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                total_uncompressed = sum(info.file_size for info in zf.infolist())
                if total_uncompressed > MAX_ZIP_UNCOMPRESSED_BYTES:
                    raise AppError(
                        code="SECURITY_SCAN_FAILED",
                        message="Archive uncompressed size exceeds safety threshold.",
                        status_code=400,
                    )
        except zipfile.BadZipFile as exc:
            raise AppError(
                code="CORRUPTED_FILE",
                message=f"Corrupted OOXML file '{safe_name}'.",
                status_code=400,
            ) from exc

    findings: list[str] = []
    if ext == ".html" and b"<script" in data.lower():
        findings.append("stripped_inline_script_tags_during_extraction")

    digest = hashlib.sha256(data).hexdigest()
    return FileValidationResult(
        safe_filename=safe_name,
        extension=ext,
        mime_type=mime_type.split(";")[0].strip().lower(),
        size_bytes=len(data),
        checksum_sha256=digest,
        scan_findings=findings,
    )
