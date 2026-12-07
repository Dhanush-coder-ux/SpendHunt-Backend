"""Provider-agnostic Pydantic schemas for LLM requests, usage telemetry, and results."""

from typing import Literal

from pydantic import BaseModel, Field


class LLMMessage(BaseModel):
    """Provider-agnostic chat message."""

    role: Literal["system", "user", "assistant"]
    content: str = Field(..., min_length=1)


class LLMUsage(BaseModel):
    """Normalized token usage and latency telemetry."""

    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    latency_ms: int = 0


class LLMCompletionResult(BaseModel):
    """Normalized completion payload returned by any LLMProvider."""

    text: str
    model: str
    provider: str
    usage: LLMUsage = Field(default_factory=LLMUsage)


class AIProviderHealth(BaseModel):
    """Operational availability status of the configured LLM provider."""

    provider: str
    model: str
    is_configured: bool
    status: Literal["ready", "unconfigured"]
