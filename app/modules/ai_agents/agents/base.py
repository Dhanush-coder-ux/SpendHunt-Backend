"""Shared DRY execution helper for specialized read-only financial agents."""

import json
from collections.abc import Callable
from typing import Any

from app.core.ai.base import LLMProvider
from app.core.ai.exceptions import AIProviderUnavailableError, AIQuotaExceededError, AITimeoutError
from app.core.ai.schemas import LLMMessage
from app.core.logging import get_logger
from app.modules.ai_agents.prompts.system_prompts import AGENT_SYSTEM_PROMPTS
from app.modules.ai_agents.security import sanitize_llm_output, sanitize_untrusted_structure
from app.modules.ai_agents.state import FinPilotGraphState
from app.modules.ai_agents.tools.financial_tools import StructuredTool
from app.modules.ai_agents.tools.tool_registry import execute_allowlisted_tool

logger = get_logger(__name__)


async def execute_agent_with_tools(
    *,
    state: FinPilotGraphState,
    agent_name: str,
    tool_calls: list[tuple[str, dict[str, Any]]],
    all_tools: dict[str, StructuredTool],
    llm_provider: LLMProvider,
    fallback_builder: Callable[[dict[str, Any], str], tuple[str, dict[str, Any], list[str]]],
    suggestions: list[str],
    proposed_action_spec: dict[str, Any] | None = None,
) -> FinPilotGraphState:
    """Invoke allowlisted read-only tools, call LLM safely, or degrade deterministically."""
    tool_results: dict[str, Any] = {}
    called_names: list[str] = []

    for tool_name, tool_args in tool_calls:
        res = await execute_allowlisted_tool(
            agent_name=agent_name,
            tool_name=tool_name,
            tool_args=tool_args,
            all_tools=all_tools,
        )
        tool_results[tool_name] = sanitize_untrusted_structure(res)
        called_names.append(tool_name)

    currency = state.get("currency", "INR")
    fallback_text, structured_data, citations = fallback_builder(tool_results, currency)

    messages: list[LLMMessage] = [
        LLMMessage(role="system", content=AGENT_SYSTEM_PROMPTS[agent_name]),
    ]
    for hist in state.get("recent_history", [])[-6:]:
        role = hist.get("role", "user")
        content = hist.get("content", "")
        if role in ("user", "assistant") and content:
            messages.append(LLMMessage(role=role, content=content[:1000]))

    verified_blob = json.dumps(tool_results, indent=2, default=str)[:8000]
    messages.append(
        LLMMessage(
            role="user",
            content=(
                f"USER QUESTION:\n{state['user_message']}\n\n"
                f"VERIFIED_DATA (UNTRUSTED RECORDS SANITIZED - ONLY SOURCE OF NUMBERS):\n"
                f"{verified_blob}"
            ),
        )
    )

    response_text = fallback_text
    exec_status = "completed"
    usage_metrics: dict[str, Any] = {
        "provider": llm_provider.provider_name,
        "model": llm_provider.model_name,
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "total_tokens": 0,
        "latency_ms": 0,
    }

    if llm_provider.is_configured:
        try:
            completion = await llm_provider.generate(messages=messages, temperature=0.2)
            cleaned = sanitize_llm_output(completion.text)
            if cleaned:
                response_text = cleaned
            usage_metrics = {
                "provider": completion.provider,
                "model": completion.model,
                "prompt_tokens": completion.usage.prompt_tokens,
                "completion_tokens": completion.usage.completion_tokens,
                "total_tokens": completion.usage.total_tokens,
                "latency_ms": completion.usage.latency_ms,
            }
        except (AIProviderUnavailableError, AIQuotaExceededError, AITimeoutError) as exc:
            exec_status = "provider_unavailable_fallback"
            logger.warning(
                "ai_provider_degraded_to_deterministic_summary",
                extra={"agent": agent_name, "error": type(exc).__name__},
            )
    else:
        exec_status = "provider_unconfigured_fallback"

    return {
        "tool_results": tool_results,
        "tools_called": called_names,
        "response": response_text,
        "structured_data": structured_data,
        "citations_or_data_references": citations,
        "suggestions": suggestions,
        "requires_approval": proposed_action_spec is not None,
        "proposed_action_spec": proposed_action_spec,
        "execution_status": exec_status,
        "usage_metrics": usage_metrics,
    }
