"""Adaptive explanation formatting (concise, detailed, action_first) & optional LLM polish."""

from app.core.ai.base import LLMProvider
from app.core.ai.schemas import LLMMessage
from app.modules.ai_agents.security import sanitize_llm_output
from app.modules.recommendations.rules.candidate import RecommendationCandidate
from app.modules.recommendations.schemas import ExplanationStyleLiteral


def format_recommendation_description(
    *,
    candidate: RecommendationCandidate,
    style: ExplanationStyleLiteral,
) -> str:
    """Format verified explanation deterministically according to user preference style."""
    base = candidate.description.strip()
    if style == "action_first" and candidate.default_action_steps:
        first_step = candidate.default_action_steps[0]["title"]
        return f"Next step: {first_step}. {base}"
    if style == "detailed":
        return (
            f"{base} Estimated impact: {candidate.currency} "
            f"{candidate.estimated_monthly_impact}/month "
            f"({candidate.currency} {candidate.estimated_annual_impact}/year). "
            f"Evidence strength: {candidate.evidence_strength}."
        )
    return base


async def maybe_polish_overview_narrative(
    *,
    llm_provider: LLMProvider | None,
    summary_facts: str,
) -> str | None:
    """Optionally polish deterministic findings into clear prose without altering numbers."""
    if llm_provider is None or not llm_provider.is_configured:
        return None
    try:
        res = await llm_provider.generate(
            messages=[
                LLMMessage(
                    role="system",
                    content=(
                        "Summarize these verified financial intelligence metrics in 2 concise "
                        "sentences. NEVER change any number, currency, or percentage."
                    ),
                ),
                LLMMessage(role="user", content=summary_facts[:2000]),
            ],
            temperature=0.1,
        )
        cleaned = sanitize_llm_output(res.text)
        return cleaned or None
    except Exception:
        return None
