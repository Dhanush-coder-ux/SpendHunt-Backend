"""Abstract EmbeddingProvider interface and vector math utilities."""

import math
from abc import ABC, abstractmethod
from collections.abc import Sequence


def normalize_l2(vec: Sequence[float]) -> list[float]:
    """L2-normalize a vector safely; return zero vector if norm is 0."""
    norm = math.sqrt(sum(float(x) * float(x) for x in vec))
    if norm <= 1e-12:
        return [0.0 for _ in vec]
    return [float(x) / norm for x in vec]


def cosine_similarity(a: Sequence[float], b: Sequence[float]) -> float:
    """Compute bounded cosine similarity [-1, 1] between equal-length vectors."""
    if not a or len(a) != len(b):
        return 0.0
    dot = sum(float(x) * float(y) for x, y in zip(a, b, strict=True))
    na = math.sqrt(sum(float(x) * float(x) for x in a))
    nb = math.sqrt(sum(float(y) * float(y) for y in b))
    if na <= 1e-12 or nb <= 1e-12:
        return 0.0
    return max(-1.0, min(1.0, dot / (na * nb)))


class EmbeddingProvider(ABC):
    """Vendor-neutral batch document and query embedding interface."""

    provider_name: str = "deterministic"
    model_name: str = "finpilot-hash-v1"
    embedding_version: str = "v1"

    def __init__(self, dimensions: int = 768) -> None:
        self.dimensions = dimensions

    @property
    def is_configured(self) -> bool:
        """Whether remote API credentials are configured (local is always ready)."""
        return True

    @abstractmethod
    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        """Generate normalized embeddings for document chunks in batches."""

    @abstractmethod
    async def embed_query(self, text: str) -> list[float]:
        """Generate normalized embedding for a retrieval query."""
