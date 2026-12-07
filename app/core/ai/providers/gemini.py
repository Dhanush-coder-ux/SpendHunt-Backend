"""Google Gemini LangChain provider integration with retries, timeouts, and safe errors."""

import asyncio
import time
from collections.abc import AsyncIterator
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage as LCAIMessage
from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage
from langchain_google_genai import ChatGoogleGenerativeAI

from app.config import Settings, get_settings
from app.core.ai.base import LLMProvider
from app.core.ai.exceptions import (
    AIProviderUnavailableError,
    AIQuotaExceededError,
    AITimeoutError,
)
from app.core.ai.schemas import LLMCompletionResult, LLMMessage, LLMUsage
from app.core.logging import get_logger

logger = get_logger(__name__)


def _to_langchain_messages(messages: list[LLMMessage]) -> list[BaseMessage]:
    converted: list[BaseMessage] = []
    for msg in messages:
        if msg.role == "system":
            converted.append(SystemMessage(content=msg.content))
        elif msg.role == "assistant":
            converted.append(LCAIMessage(content=msg.content))
        else:
            converted.append(HumanMessage(content=msg.content))
    return converted


def _extract_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and "text" in item:
                parts.append(str(item["text"]))
        return "".join(parts)
    return str(content or "")


def _extract_usage(response: Any, latency_ms: int) -> LLMUsage:
    usage_meta = getattr(response, "usage_metadata", None) or {}
    if isinstance(usage_meta, dict):
        prompt_t = int(usage_meta.get("input_tokens", 0) or 0)
        comp_t = int(usage_meta.get("output_tokens", 0) or 0)
        tot_t = int(usage_meta.get("total_tokens", prompt_t + comp_t) or 0)
    else:
        prompt_t = comp_t = tot_t = 0
    return LLMUsage(
        prompt_tokens=prompt_t,
        completion_tokens=comp_t,
        total_tokens=tot_t,
        latency_ms=latency_ms,
    )


def _classify_provider_error(exc: Exception) -> Exception:
    msg = str(exc).lower()
    if "429" in msg or "quota" in msg or "resource_exhausted" in msg or "rate limit" in msg:
        return AIQuotaExceededError("Gemini API quota or rate limit exceeded.")
    if "timeout" in msg or "timed out" in msg or "deadline" in msg:
        return AITimeoutError("Gemini API request timed out.")
    return AIProviderUnavailableError("Gemini provider request failed.")


class UnconfiguredLLMProvider(LLMProvider):
    """Fail-closed provider returned when GEMINI_API_KEY is not configured."""

    provider_name = "unconfigured"
    model_name = "none"

    @property
    def is_configured(self) -> bool:
        return False

    def as_chat_model(self) -> BaseChatModel | None:
        return None

    async def generate(
        self,
        *,
        messages: list[LLMMessage],
        temperature: float = 0.2,
    ) -> LLMCompletionResult:
        _ = (messages, temperature)
        raise AIProviderUnavailableError(
            "No LLM API key configured (set GEMINI_API_KEY in environment)."
        )

    async def astream_tokens(
        self,
        *,
        messages: list[LLMMessage],
        temperature: float = 0.2,
    ) -> AsyncIterator[str]:
        _ = (messages, temperature)
        raise AIProviderUnavailableError(
            "No LLM API key configured (set GEMINI_API_KEY in environment)."
        )
        yield ""  # pragma: no cover


class GeminiLLMProvider(LLMProvider):
    """LangChain ChatGoogleGenerativeAI adapter with bounded retries and sanitized errors."""

    provider_name = "gemini"

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self.model_name = self._settings.GEMINI_MODEL
        self._api_key = self._settings.GEMINI_API_KEY.get_secret_value().strip()
        self._timeout = float(self._settings.AI_REQUEST_TIMEOUT_SECONDS)

    @property
    def is_configured(self) -> bool:
        return bool(self._api_key)

    def as_chat_model(self) -> BaseChatModel | None:
        if not self.is_configured:
            return None
        return ChatGoogleGenerativeAI(
            model=self.model_name,
            google_api_key=self._api_key,
            temperature=0.2,
            timeout=self._timeout,
            max_retries=1,
        )

    async def generate(
        self,
        *,
        messages: list[LLMMessage],
        temperature: float = 0.2,
    ) -> LLMCompletionResult:
        if not self.is_configured:
            raise AIProviderUnavailableError("GEMINI_API_KEY is not configured.")

        model = ChatGoogleGenerativeAI(
            model=self.model_name,
            google_api_key=self._api_key,
            temperature=temperature,
            timeout=self._timeout,
            max_retries=1,
        )
        lc_messages = _to_langchain_messages(messages)
        last_exc: Exception | None = None

        for attempt in range(3):
            started = time.perf_counter()
            try:
                response = await asyncio.wait_for(
                    model.ainvoke(lc_messages),
                    timeout=self._timeout,
                )
                latency_ms = int((time.perf_counter() - started) * 1000)
                return LLMCompletionResult(
                    text=_extract_text(response.content),
                    model=self.model_name,
                    provider=self.provider_name,
                    usage=_extract_usage(response, latency_ms),
                )
            except TimeoutError as exc:
                last_exc = AITimeoutError("Gemini response timed out.")
                logger.warning("gemini_timeout", extra={"attempt": attempt + 1})
                if attempt == 2:
                    raise last_exc from exc
            except Exception as exc:
                mapped = _classify_provider_error(exc)
                last_exc = mapped
                logger.warning(
                    "gemini_request_failed",
                    extra={"attempt": attempt + 1, "error_type": type(mapped).__name__},
                )
                if isinstance(mapped, AIQuotaExceededError) or attempt == 2:
                    raise mapped from exc
            await asyncio.sleep(0.4 * (2**attempt))

        raise last_exc or AIProviderUnavailableError("Gemini provider failed.")

    async def astream_tokens(
        self,
        *,
        messages: list[LLMMessage],
        temperature: float = 0.2,
    ) -> AsyncIterator[str]:
        if not self.is_configured:
            raise AIProviderUnavailableError("GEMINI_API_KEY is not configured.")

        model = ChatGoogleGenerativeAI(
            model=self.model_name,
            google_api_key=self._api_key,
            temperature=temperature,
            timeout=self._timeout,
            max_retries=1,
        )
        lc_messages = _to_langchain_messages(messages)
        try:
            async for chunk in model.astream(lc_messages):
                text = _extract_text(getattr(chunk, "content", ""))
                if text:
                    yield text
        except Exception as exc:
            raise _classify_provider_error(exc) from exc
