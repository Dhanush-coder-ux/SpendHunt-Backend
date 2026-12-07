"""Optional Hypothetical Document Embeddings (HyDE) generator — strictly non-evidentiary."""

from dataclasses import dataclass

from app.core.ai.base import LLMProvider
from app.core.ai.schemas import LLMMessage
from app.core.logging import get_logger

logger = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class HyDEPassage:
    """Synthetic hypothetical passage used solely to boost dense vector recall (never cited)."""

    text: str
    is_evidentiary: bool = False  # Always False; never surfaced as a citation


async def generate_hypothetical_passage(
    *, query: str, llm_provider: LLMProvider | None = None
) -> HyDEPassage:
    """Generate a non-evidentiary hypothetical answer passage for dense query projection."""
    if llm_provider is not None and llm_provider.is_configured:
        try:
            res = await llm_provider.generate(
                messages=[
                    LLMMessage(
                        role="system",
                        content=(
                            "Write a concise 2-sentence factual reference paragraph answering the "
                            "financial query to help retrieve matching official documentation."
                        ),
                    ),
                    LLMMessage(role="user", content=query[:500]),
                ],
                temperature=0.1,
            )
            cleaned = res.text.strip()
            if cleaned:
                return HyDEPassage(text=cleaned[:600], is_evidentiary=False)
        except Exception as exc:
            logger.debug("hyde_llm_fallback", extra={"error": type(exc).__name__})

    # Deterministic template fallback when LLM is not configured
    return HyDEPassage(
        text=(
            f"Financial documentation summary regarding: {query.strip()}. "
            "Includes rules, limits, amounts, dates, deductions, and compliance criteria."
        ),
        is_evidentiary=False,
    )
