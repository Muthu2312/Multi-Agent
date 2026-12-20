"""Centralized application configuration with environment validation."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]
ROOT_DIR = BACKEND_DIR.parent


class Settings(BaseSettings):
    """Typed settings loaded from environment variables and root .env file."""

    model_config = SettingsConfigDict(
        env_file=str(ROOT_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "MultiAgentFlow"
    app_env: Literal["development", "testing", "staging", "production"] = "development"
    debug: bool = True
    log_level: str = "INFO"
    log_format: Literal["json", "console"] = "json"

    backend_host: str = "0.0.0.0"
    backend_port: int = 8000
    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: [
            "http://localhost:3000",
            "http://127.0.0.1:3000",
            "http://localhost",
            "https://multi-agent.mutharasansword.workers.dev",
        ]
    )
    cors_origin_regex: str = r"^https://([a-z0-9-]+-)?(multi-agent|multiagenflow)\.[a-z0-9-]+\.workers\.dev$"

    # Database (PostgreSQL + pgvector in prod; SQLite supported for isolated unit tests)
    database_url: str = "sqlite+aiosqlite:///./dev_platform.db"

    # Redis & Celery
    redis_url: str = "redis://localhost:6379/0"
    celery_broker_url: str = "redis://localhost:6379/1"
    celery_result_backend: str = "redis://localhost:6379/2"

    # Object Storage (Upstash Blob when UPSTASH_BLOB_TOKEN is set; MinIO fallback)
    upstash_blob_token: str = ""
    minio_endpoint: str = "localhost:9000"
    minio_access_key: str = "minioadmin"
    minio_secret_key: str = "minioadmin_dev_secret"
    minio_secure: bool = False
    minio_default_bucket: str = "multiagentflow-artifacts"

    # Security & JWT
    jwt_secret_key: str = "replace_with_64_char_random_hex_secret_for_local_dev_only"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 7
    credentials_encryption_key: str = ""
    rate_limit_per_minute: int = 120

    # Bootstrap Admin
    bootstrap_tenant_name: str = "Default Organization"
    bootstrap_tenant_slug: str = "default-org"
    bootstrap_admin_email: str = "admin@multiagentflow.dev"
    bootstrap_admin_password: str = "ChangeMe!12345"

    # Observability
    otel_service_name: str = "multiagentflow-backend"
    otel_exporter_otlp_endpoint: str = "http://localhost:4317"
    otel_enabled: bool = False

    # IBM Granite Docling V2 & Document Intelligence
    docling_enabled: bool = True
    docling_model_id: str = "ibm-granite/granite-docling-v2-500m"
    docling_preset: str = ""
    docling_device: Literal["auto", "cpu", "cuda", "mps"] = "auto"
    docling_enable_gpu: bool = False
    docling_batch_size: int = 4
    docling_model_cache_dir: str = "./.cache/docling_models"
    docling_timeout: int = 300
    docling_vlm_api_url: str = ""
    docling_vlm_api_key: str = ""
    docling_artifact_prefix: str = "docling-artifacts"
    docling_allow_fallback: bool = True

    # Structure-Aware Chunking & Ingestion Worker
    chunk_max_tokens: int = 512
    chunk_min_tokens: int = 64
    chunk_overlap_tokens: int = 64
    chunk_max_section_tokens: int = 1024
    chunk_heading_aware: bool = True
    chunk_table_strategy: Literal["preserve_split_with_header", "keep_whole", "markdown_rows"] = (
        "preserve_split_with_header"
    )
    max_upload_size_bytes: int = 50 * 1024 * 1024
    allowed_upload_extensions: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: [
            ".pdf",
            ".docx",
            ".doc",
            ".txt",
            ".md",
            ".csv",
            ".xlsx",
            ".xls",
            ".json",
            ".xml",
            ".html",
            ".pptx",
            ".png",
            ".jpg",
            ".jpeg",
            ".webp",
            ".tiff",
        ]
    )
    worker_concurrency: int = 2
    embedding_batch_size: int = 32
    embedding_max_retries: int = 3
    reranker_enabled: bool = True

    @field_validator("database_url", mode="before")
    @classmethod
    def normalize_database_url(cls, value: str) -> str:
        if isinstance(value, str):
            v = value.strip()
            if v.startswith("postgres://"):
                return v.replace("postgres://", "postgresql+asyncpg://", 1)
            if v.startswith("postgresql://"):
                return v.replace("postgresql://", "postgresql+asyncpg://", 1)
        return value

    @field_validator("redis_url", "celery_broker_url", "celery_result_backend", mode="before")
    @classmethod
    def normalize_redis_url(cls, value: str) -> str:
        if isinstance(value, str):
            v = value.strip()
            if ".upstash.io" in v:
                if v.startswith("redis://"):
                    v = v.replace("redis://", "rediss://", 1)
                # Upstash Redis only supports DB 0
                from urllib.parse import urlsplit, urlunsplit

                parsed = urlsplit(v)
                if parsed.path in {"", "/1", "/2"}:
                    v = urlunsplit(
                        (parsed.scheme, parsed.netloc, "/0", parsed.query, parsed.fragment)
                    )
            return v
        return value

    @field_validator("cors_origins", "allowed_upload_extensions", mode="before")
    @classmethod
    def parse_cors_origins(cls, value: str | list[str]) -> list[str]:
        if isinstance(value, str):
            stripped = value.strip()
            if stripped.startswith("["):
                import json
                return [str(item).strip() for item in json.loads(stripped)]
            return [item.strip() for item in stripped.split(",") if item.strip()]
        return value

    @property
    def resolved_docling_preset(self) -> str:
        """Resolve the official Docling VlmConvertOptions preset from configuration."""
        if self.docling_preset.strip():
            return self.docling_preset.strip()
        model_lower = self.docling_model_id.strip().lower()
        if "v2-2b" in model_lower or "v2_2b" in model_lower:
            return "granite_docling_v2_2b"
        if "v2-500m" in model_lower or "v2_500m" in model_lower:
            return "granite_docling_v2_500m"
        if "258m" in model_lower:
            return "granite_docling"
        return "granite_docling_v2_500m"

    @property
    def sync_database_url(self) -> str:
        """Return synchronous SQLAlchemy URL for Alembic migrations."""
        if self.database_url.startswith("postgresql+asyncpg://"):
            return self.database_url.replace("postgresql+asyncpg://", "postgresql+psycopg2://", 1)
        if self.database_url.startswith("sqlite+aiosqlite://"):
            return self.database_url.replace("sqlite+aiosqlite://", "sqlite://", 1)
        return self.database_url


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
