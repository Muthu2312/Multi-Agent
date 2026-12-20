"""Phase F tests for batched embeddings, deduplication, retries, and 384-d validation."""

from __future__ import annotations

import httpx
import pytest

from app.models.knowledge import EMBEDDING_DIMENSIONS
from app.rag.embeddings import (
    EmbeddingError,
    EmbeddingService,
    LocalHashEmbeddingProvider,
    content_hash_for_embedding,
    validate_embedding_vector,
)


def test_embedding_service_batching_dedup_and_empty_handling() -> None:
    calls: list[list[str]] = []

    class CountingLocalProvider(LocalHashEmbeddingProvider):
        def embed_batch(self, texts: list[str]) -> list[list[float]]:
            calls.append(list(texts))
            return [self.embed_text(t) for t in texts]

    svc = EmbeddingService(provider=CountingLocalProvider(), batch_size=2, retry_base_delay_seconds=0.0)
    pre_hash = content_hash_for_embedding("Existing cached chunk")
    pre_vec = [0.0] * EMBEDDING_DIMENSIONS
    pre_vec[0] = 1.0

    result = svc.embed_texts(
        [
            "First unique section",
            "   ",
            "First unique section",  # duplicate within same batch
            "Second unique section",
            "Third unique section",
            "Existing cached chunk",  # reused from existing_by_hash
        ],
        existing_by_hash={pre_hash: pre_vec},
    )

    assert len(result.vectors) == 6
    assert result.empty_skipped == 1
    assert result.deduplicated_hits == 2
    assert result.unique_computed == 3
    assert len(calls) == 2  # batch_size=2 -> [2, 1]
    assert result.vectors[0] == result.vectors[2]
    assert result.vectors[1] == [0.0] * EMBEDDING_DIMENSIONS
    assert result.vectors[5] == pre_vec


def test_embedding_service_retries_rate_limits_and_validates_dimensions() -> None:
    attempts = 0

    class FlakyProvider:
        provider_name = "flaky-api"
        model_name = "embed-384"
        dimensions = EMBEDDING_DIMENSIONS

        def embed_text(self, text: str) -> list[float]:
            return [0.1] * EMBEDDING_DIMENSIONS

        def embed_batch(self, texts: list[str]) -> list[list[float]]:
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                req = httpx.Request("POST", "https://api.example.com/v1/embeddings")
                resp = httpx.Response(429, request=req)
                raise httpx.HTTPStatusError("rate limited", request=req, response=resp)
            return [[0.2] * EMBEDDING_DIMENSIONS for _ in texts]

    svc = EmbeddingService(provider=FlakyProvider(), max_retries=2, retry_base_delay_seconds=0.0)
    res = svc.embed_texts(["Retry succeeds cleanly"])
    assert attempts == 2
    assert res.retries_used == 1
    assert len(res.vectors[0]) == EMBEDDING_DIMENSIONS

    with pytest.raises(EmbeddingError) as exc_info:
        validate_embedding_vector([0.1] * 1536, expected_dim=EMBEDDING_DIMENSIONS)
    assert exc_info.value.code == "EMBEDDING_DIMENSION_MISMATCH"
