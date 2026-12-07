"""Factory returning the configured LLMProvider implementation."""

from app.config import Settings, get_settings
from app.core.ai.base import LLMProvider
from app.core.ai.providers.gemini import GeminiLLMProvider, UnconfiguredLLMProvider


def get_llm_provider(settings: Settings | None = None) -> LLMProvider:
    """Resolve active LLMProvider cleanly from environment configuration."""
    cfg = settings or get_settings()
    if cfg.AI_PROVIDER == "gemini":
        provider = GeminiLLMProvider(cfg)
        if provider.is_configured:
            return provider
    return UnconfiguredLLMProvider()
