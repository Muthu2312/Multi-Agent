"""Pluggable embedding generation, batching, deduplication, retries, and dimension validation."""

from __future__ import annotations

import hashlib
import math
import re
import time
from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

import httpx

from app.core.config import Settings, get_settings
from app.core.exceptions import AppError
from app.models.knowledge import EMBEDDING_DIMENSIONS
from app.observability.logging import get_logger

logger = get_logger("embeddings")
TOKEN_RE = re.compile(r"[a-z0-9_]+")


class EmbeddingError(AppError):
    """Raised when embedding generation or vector validation fails."""

    def __init__(self, code: str, message: str, status_code: int = 502) -> None:
        super().__init__(code=code, message=message, status_code=status_code)


@runtime_checkable
class EmbeddingProvider(Protocol):
    """Protocol implemented by local and external embedding providers."""

    provider_name: str
    model_name: str
    dimensions: int

    def embed_text(self, text: str) -> list[float]: ...

    def embed_batch(self, texts: list[str]) -> list[list[float]]: ...


def validate_embedding_vector(
    vector: list[float], *, expected_dim: int = EMBEDDING_DIMENSIONS
) -> list[float]:
    """Validate finite numeric values and exact pgvector Vector(384) dimensionality."""
    if not isinstance(vector, list) or len(vector) != expected_dim:
        actual = len(vector) if isinstance(vector, list) else type(vector).__name__
        raise EmbeddingError(
            "EMBEDDING_DIMENSION_MISMATCH",
            f"Expected {expected_dim}-d embedding vector matching pgvector schema, got {actual}.",
            status_code=422,
        )
    cleaned: list[float] = []
    for val in vector:
        fval = float(val)
        if not math.isfinite(fval):
            raise EmbeddingError(
                "INVALID_EMBEDDING_VALUE",
                "Embedding vector contains non-finite (NaN/Inf) value.",
                status_code=422,
            )
        cleaned.append(fval)
    return cleaned


def content_hash_for_embedding(text: str) -> str:
    """Compute canonical SHA-256 hash of chunk text for embedding deduplication."""
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()


class LocalHashEmbeddingProvider:
    """Deterministic 384-d unit-normalized feature-hashing embedding provider.

    Provides zero-key local embeddings for semantic + subword matching while remaining
    interchangeable with external OpenAI-compatible/Ollama embedding adapters.
    """

    provider_name = "local-hash-384"
    model_name = "maf-embed-v1"
    dimensions = EMBEDDING_DIMENSIONS

    def embed_text(self, text: str) -> list[float]:
        vec = [0.0] * self.dimensions
        if not text or not text.strip():
            return vec
        lowered = text.lower()
        tokens = TOKEN_RE.findall(lowered)
        if not tokens:
            return vec

        features: list[tuple[str, float]] = []
        for tok in tokens:
            features.append((f"w:{tok}", 1.0))
            if len(tok) >= 3:
                for i in range(len(tok) - 2):
                    features.append((f"g:{tok[i : i + 3]}", 0.35))

        for feat, weight in features:
            digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
            idx = int.from_bytes(digest[:4], "little") % self.dimensions
            sign = 1.0 if (digest[4] & 1) == 0 else -1.0
            vec[idx] += sign * weight

        norm = math.sqrt(sum(v * v for v in vec))
        if norm > 0.0:
            vec = [v / norm for v in vec]
        return vec

    def embed_batch(self, texts: list[str]) -> list[list[float]]:
        return [self.embed_text(t) for t in texts]


class OpenAICompatibleEmbeddingProvider:
    """External OpenAI-compatible /embeddings adapter enforcing 384-d pgvector alignment."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model_name: str,
        provider_name: str = "openai-compatible-embeddings",
        dimensions: int = EMBEDDING_DIMENSIONS,
        timeout_seconds: float = 30.0,
    ) -> None:
        self.provider_name = provider_name
        self.model_name = model_name
        self.dimensions = dimensions
        self._endpoint = f"{base_url.rstrip('/')}/embeddings"
        self._api_key = api_key
        self._timeout = timeout_seconds

    def embed_batch(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        payload = {
            "model": self.model_name,
            "input": texts,
            "dimensions": self.dimensions,
        }
        with httpx.Client(timeout=self._timeout) as client:
            resp = client.post(self._endpoint, headers=headers, json=payload)
            resp.raise_for_status()
            body = resp.json()

        data_items = sorted(body.get("data", []), key=lambda item: int(item.get("index", 0)))
        if len(data_items) != len(texts):
            raise EmbeddingError(
                "EMBEDDING_COUNT_MISMATCH",
                f"Expected {len(texts)} embeddings from {self.provider_name}, got {len(data_items)}.",
            )
        return [
            validate_embedding_vector(item.get("embedding", []), expected_dim=self.dimensions)
            for item in data_items
        ]

    def embed_text(self, text: str) -> list[float]:
        return self.embed_batch([text])[0]


@dataclass(slots=True)
class EmbeddingBatchResult:
    """Structured result & metrics from batched embedding generation."""

    vectors: list[list[float]]
    content_hashes: list[str]
    provider_name: str
    model_name: str
    dimensions: int
    total_inputs: int
    unique_computed: int
    deduplicated_hits: int
    empty_skipped: int
    duration_ms: int
    retries_used: int = 0
    errors: list[str] = field(default_factory=list)


class EmbeddingService:
    """Batched embedding service with deduplication, retries, rate-limit backoff, and validation."""

    def __init__(
        self,
        *,
        provider: EmbeddingProvider | None = None,
        settings: Settings | None = None,
        batch_size: int | None = None,
        max_retries: int | None = None,
        retry_base_delay_seconds: float = 0.5,
    ) -> None:
        self._settings = settings or get_settings()
        self.provider: EmbeddingProvider = provider or get_embedding_provider()
        self.batch_size = max(1, int(batch_size or self._settings.embedding_batch_size))
        self.max_retries = max(0, int(max_retries if max_retries is not None else self._settings.embedding_max_retries))
        self._retry_base_delay = max(0.0, retry_base_delay_seconds)
        self._memory_cache: dict[tuple[str, str, str], list[float]] = {}

    def _embed_chunk_with_retries(self, batch_texts: list[str]) -> tuple[list[list[float]], int]:
        retries_used = 0
        last_exc: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                if hasattr(self.provider, "embed_batch"):
                    raw_vecs = self.provider.embed_batch(batch_texts)
                else:
                    raw_vecs = [self.provider.embed_text(t) for t in batch_texts]

                if len(raw_vecs) != len(batch_texts):
                    raise EmbeddingError(
                        "EMBEDDING_COUNT_MISMATCH",
                        f"Provider returned {len(raw_vecs)} vectors for {len(batch_texts)} texts.",
                    )
                validated = [
                    validate_embedding_vector(v, expected_dim=EMBEDDING_DIMENSIONS)
                    for v in raw_vecs
                ]
                return validated, retries_used
            except EmbeddingError as exc:
                # Dimension/count mismatches are non-retryable contract failures
                if exc.code in {"EMBEDDING_DIMENSION_MISMATCH", "INVALID_EMBEDDING_VALUE"}:
                    raise
                last_exc = exc
            except httpx.HTTPStatusError as exc:
                status = exc.response.status_code
                if status not in {429, 500, 502, 503, 504}:
                    raise EmbeddingError(
                        "EMBEDDING_API_ERROR",
                        f"Embedding API failed with HTTP {status}.",
                        status_code=502,
                    ) from exc
                last_exc = exc
            except (httpx.TimeoutException, httpx.ConnectError, TimeoutError, ConnectionError) as exc:
                last_exc = exc
            except Exception as exc:
                raise EmbeddingError(
                    "EMBEDDING_FAILED",
                    f"Unexpected embedding provider failure: {exc}",
                ) from exc

            if attempt < self.max_retries:
                retries_used += 1
                delay = self._retry_base_delay * (2**attempt)
                if delay > 0:
                    time.sleep(delay)

        raise EmbeddingError(
            "EMBEDDING_RETRIES_EXHAUSTED",
            f"Embedding generation failed after {self.max_retries + 1} attempt(s): {last_exc}",
            status_code=503,
        )

    def embed_texts(
        self,
        texts: list[str],
        *,
        existing_by_hash: dict[str, list[float]] | None = None,
    ) -> EmbeddingBatchResult:
        """Generate or reuse validated 384-d embeddings for a list of chunk strings."""
        started_ns = time.perf_counter()
        if not texts:
            return EmbeddingBatchResult(
                vectors=[],
                content_hashes=[],
                provider_name=self.provider.provider_name,
                model_name=self.provider.model_name,
                dimensions=EMBEDDING_DIMENSIONS,
                total_inputs=0,
                unique_computed=0,
                deduplicated_hits=0,
                empty_skipped=0,
                duration_ms=0,
            )

        hashes: list[str] = []
        resolved: list[list[float] | None] = [None] * len(texts)
        pending_order: list[str] = []
        pending_texts: dict[str, str] = {}
        empty_skipped = 0
        dedup_hits = 0

        for idx, raw in enumerate(texts):
            cleaned = (raw or "").strip()
            chash = content_hash_for_embedding(cleaned)
            hashes.append(chash)

            if not cleaned:
                resolved[idx] = [0.0] * EMBEDDING_DIMENSIONS
                empty_skipped += 1
                continue

            if existing_by_hash and chash in existing_by_hash:
                resolved[idx] = validate_embedding_vector(
                    existing_by_hash[chash], expected_dim=EMBEDDING_DIMENSIONS
                )
                dedup_hits += 1
                continue

            cache_key = (self.provider.provider_name, self.provider.model_name, chash)
            cached = self._memory_cache.get(cache_key)
            if cached is not None:
                resolved[idx] = cached
                dedup_hits += 1
                continue

            if chash not in pending_texts:
                pending_order.append(chash)
                pending_texts[chash] = cleaned
            else:
                dedup_hits += 1

        retries_total = 0
        computed_by_hash: dict[str, list[float]] = {}
        for start in range(0, len(pending_order), self.batch_size):
            batch_hashes = pending_order[start : start + self.batch_size]
            batch_strs = [pending_texts[h] for h in batch_hashes]
            vecs, retries_used = self._embed_chunk_with_retries(batch_strs)
            retries_total += retries_used
            for h, vec in zip(batch_hashes, vecs):
                computed_by_hash[h] = vec
                self._memory_cache[(self.provider.provider_name, self.provider.model_name, h)] = vec

        final_vectors: list[list[float]] = []
        for idx, chash in enumerate(hashes):
            vec = resolved[idx]
            if vec is None:
                vec = computed_by_hash[chash]
            final_vectors.append(vec)

        duration_ms = int((time.perf_counter() - started_ns) * 1000)
        logger.info(
            "embedding_batch_completed",
            provider=self.provider.provider_name,
            total=len(texts),
            unique_computed=len(pending_order),
            dedup_hits=dedup_hits,
            empty_skipped=empty_skipped,
            duration_ms=duration_ms,
        )
        return EmbeddingBatchResult(
            vectors=final_vectors,
            content_hashes=hashes,
            provider_name=self.provider.provider_name,
            model_name=self.provider.model_name,
            dimensions=EMBEDDING_DIMENSIONS,
            total_inputs=len(texts),
            unique_computed=len(pending_order),
            deduplicated_hits=dedup_hits,
            empty_skipped=empty_skipped,
            duration_ms=duration_ms,
            retries_used=retries_total,
        )


def cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


def get_embedding_provider(provider_name: str = "local-hash-384") -> EmbeddingProvider:
    # Default deterministic 384-d provider keeps Vector(384) compatibility without external API keys.
    return LocalHashEmbeddingProvider()
