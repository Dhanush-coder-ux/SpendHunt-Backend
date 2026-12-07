"""Deterministic local semantic embedding + Gemini text-embedding-004 provider."""

import asyncio
import hashlib
import math
import re
from collections import Counter

from app.config import Settings, get_settings
from app.core.ai.exceptions import AIProviderUnavailableError
from app.core.logging import get_logger
from app.modules.rag.embeddings.base import EmbeddingProvider, normalize_l2

logger = get_logger(__name__)

_TOKEN_RE = re.compile(r"[a-z0-9]+")

# Curated financial synonym clusters so offline semantic retrieval captures Indian finance concepts
_CONCEPT_CLUSTERS: dict[str, tuple[str, ...]] = {
    "tax_80c": ("80c", "elss", "ppf", "epf", "nsc", "deduction", "tax", "150000"),
    "tax_80d": ("80d", "health", "insurance", "mediclaim", "medical", "preventive", "senior"),
    "tax_regime": ("regime", "slab", "rebate", "87a", "standard", "deduction", "cess", "surcharge"),
    "capital_gains": (
        "ltcg",
        "stcg",
        "capital",
        "gain",
        "equity",
        "mutual",
        "12.5%",
        "20%",
        "exemption",
    ),
    "nps_retirement": ("nps", "pension", "80ccd", "tier", "annuity", "pfrda", "retirement"),
    "rbi_card": ("rbi", "credit", "card", "billing", "minimum", "due", "grace", "apr", "late"),
    "upi_lending": ("upi", "npci", "digital", "lending", "kfs", "apr", "cooling", "grievance"),
    "loan_emi": ("emi", "loan", "prepayment", "principal", "interest", "tenure", "amortization"),
    "mutual_funds": (
        "sebi",
        "sip",
        "nav",
        "ter",
        "expense",
        "ratio",
        "large",
        "mid",
        "small",
        "cap",
    ),
    "receipt_invoice": (
        "receipt",
        "invoice",
        "merchant",
        "gst",
        "cgst",
        "sgst",
        "subtotal",
        "total",
    ),
    "bank_statement": ("statement", "opening", "closing", "balance", "debit", "credit", "ifsc"),
}


def _project_token(vec: list[float], token: str, weight: float, dim: int) -> None:
    digest = hashlib.blake2b(token.encode("utf-8"), digest_size=16).digest()
    idx1 = int.from_bytes(digest[:4], "little") % dim
    idx2 = int.from_bytes(digest[4:8], "little") % dim
    sign1 = 1.0 if (digest[8] & 1) == 0 else -1.0
    sign2 = 1.0 if (digest[9] & 1) == 0 else -1.0
    vec[idx1] += sign1 * weight
    vec[idx2] += sign2 * (weight * 0.7)


class DeterministicSemanticEmbeddingProvider(EmbeddingProvider):
    """Fast, deterministic offline embedding preserving lexical + domain-concept similarity."""

    provider_name = "deterministic"
    model_name = "finpilot-semantic-proj-v1"
    embedding_version = "v1"

    def _embed_one(self, text: str) -> list[float]:
        dim = self.dimensions
        vec = [0.0] * dim
        tokens = _TOKEN_RE.findall(text.lower())
        if not tokens:
            return vec

        counts = Counter(tokens)
        for tok, freq in counts.items():
            tf = 1.0 + math.log1p(freq)
            _project_token(vec, f"u:{tok}", tf, dim)
            if len(tok) >= 4:
                for i in range(len(tok) - 2):
                    _project_token(vec, f"c3:{tok[i : i + 3]}", 0.35 * tf, dim)

        for i in range(len(tokens) - 1):
            _project_token(vec, f"b:{tokens[i]}_{tokens[i + 1]}", 1.25, dim)

        token_set = set(tokens)
        for cluster_name, keywords in _CONCEPT_CLUSTERS.items():
            overlap = sum(1 for kw in keywords if kw in token_set)
            if overlap > 0:
                _project_token(vec, f"concept:{cluster_name}", 2.2 * math.sqrt(overlap), dim)

        return normalize_l2(vec)

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        return [self._embed_one(t) for t in texts]

    async def embed_query(self, text: str) -> list[float]:
        return self._embed_one(text)


class GeminiEmbeddingProvider(EmbeddingProvider):
    """Google Gemini text-embedding-004 wrapper with strict dimensions, timeouts, and fallback."""

    provider_name = "gemini"
    embedding_version = "v1"

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        super().__init__(dimensions=self._settings.EMBEDDING_DIMENSIONS)
        self.model_name = self._settings.GEMINI_EMBEDDING_MODEL
        self._api_key = self._settings.GEMINI_API_KEY.get_secret_value().strip()
        self._fallback = DeterministicSemanticEmbeddingProvider(dimensions=self.dimensions)
        self._client: object | None = None

    @property
    def is_configured(self) -> bool:
        return bool(self._api_key)

    def _get_lc_embeddings(self) -> object:
        if self._client is None:
            from langchain_google_genai import GoogleGenerativeAIEmbeddings

            self._client = GoogleGenerativeAIEmbeddings(
                model=self.model_name,
                google_api_key=self._api_key,
            )
        return self._client

    def _validate_dim(self, vec: list[float]) -> list[float]:
        if len(vec) != self.dimensions:
            raise AIProviderUnavailableError(
                f"Embedding dimension mismatch: expected {self.dimensions}, got {len(vec)}."
            )
        return normalize_l2(vec)

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        if not self.is_configured:
            return await self._fallback.embed_documents(texts)

        client = self._get_lc_embeddings()
        batch_size = 32
        results: list[list[float]] = []
        try:
            for i in range(0, len(texts), batch_size):
                batch = texts[i : i + batch_size]
                vecs: list[list[float]] = await asyncio.wait_for(
                    client.aembed_documents(batch),  # type: ignore[attr-defined]
                    timeout=float(self._settings.AI_REQUEST_TIMEOUT_SECONDS),
                )
                results.extend(self._validate_dim(v) for v in vecs)
            return results
        except Exception as exc:
            logger.warning(
                "gemini_embedding_fallback_to_local",
                extra={"error_type": type(exc).__name__},
            )
            return await self._fallback.embed_documents(texts)

    async def embed_query(self, text: str) -> list[float]:
        if not self.is_configured:
            return await self._fallback.embed_query(text)
        client = self._get_lc_embeddings()
        try:
            vec: list[float] = await asyncio.wait_for(
                client.aembed_query(text),  # type: ignore[attr-defined]
                timeout=float(self._settings.AI_REQUEST_TIMEOUT_SECONDS),
            )
            return self._validate_dim(vec)
        except Exception as exc:
            logger.warning(
                "gemini_query_embedding_fallback",
                extra={"error_type": type(exc).__name__},
            )
            return await self._fallback.embed_query(text)


def get_embedding_provider(settings: Settings | None = None) -> EmbeddingProvider:
    """Resolve EmbeddingProvider (Gemini if configured, deterministic local fallback)."""
    cfg = settings or get_settings()
    if cfg.EMBEDDING_PROVIDER == "gemini" and cfg.GEMINI_API_KEY.get_secret_value().strip():
        return GeminiEmbeddingProvider(cfg)
    return DeterministicSemanticEmbeddingProvider(dimensions=cfg.EMBEDDING_DIMENSIONS)
