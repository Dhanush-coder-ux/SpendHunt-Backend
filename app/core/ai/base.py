"""Abstract LLM provider contract decouples domain agents from specific vendor SDKs."""

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator

from langchain_core.language_models.chat_models import BaseChatModel

from app.core.ai.schemas import AIProviderHealth, LLMCompletionResult, LLMMessage


class LLMProvider(ABC):
    """Pluggable LLM provider interface supporting generation and token streaming."""

    provider_name: str = "unconfigured"
    model_name: str = "none"

    @property
    def is_configured(self) -> bool:
        """Whether live provider credentials and configuration are available."""
        return False

    def health(self) -> AIProviderHealth:
        """Return safe operational metadata without exposing secrets."""
        return AIProviderHealth(
            provider=self.provider_name,
            model=self.model_name,
            is_configured=self.is_configured,
            status="ready" if self.is_configured else "unconfigured",
        )

    @abstractmethod
    def as_chat_model(self) -> BaseChatModel | None:
        """Expose underlying LangChain BaseChatModel if configured."""

    @abstractmethod
    async def generate(
        self,
        *,
        messages: list[LLMMessage],
        temperature: float = 0.2,
    ) -> LLMCompletionResult:
        """Generate a complete response with bounded retries and timeouts."""

    @abstractmethod
    def astream_tokens(
        self,
        *,
        messages: list[LLMMessage],
        temperature: float = 0.2,
    ) -> AsyncIterator[str]:
        """Yield incremental response text chunks."""
