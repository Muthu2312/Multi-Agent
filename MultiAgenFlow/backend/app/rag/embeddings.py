"""Pluggable embedding generation and vector similarity utilities."""

from __future__ import annotations

import hashlib
import math
import re

from app.models.knowledge import EMBEDDING_DIMENSIONS

TOKEN_RE = re.compile(r"[a-z0-9_]+")


class LocalHashEmbeddingProvider:
    """Deterministic 384-d unit-normalized feature-hashing embedding provider.

    Provides zero-key local embeddings for semantic + subword matching while remaining
    interchangeable with external OpenAI/Gemini/Ollama embedding adapters in Phase 3.
    """

    provider_name = "local-hash-384"
    model_name = "maf-embed-v1"
    dimensions = EMBEDDING_DIMENSIONS

    def embed_text(self, text: str) -> list[float]:
        vec = [0.0] * self.dimensions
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


def cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


def get_embedding_provider(provider_name: str = "local-hash-384") -> LocalHashEmbeddingProvider:
    return LocalHashEmbeddingProvider()
