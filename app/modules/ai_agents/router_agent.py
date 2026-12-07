"""Financial Router Agent classifying intent and selecting the narrowest domain agent."""

import re

from app.core.ai.base import LLMProvider
from app.core.ai.schemas import LLMMessage
from app.core.logging import get_logger

logger = get_logger(__name__)

_RULES: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    (
        "scenario_simulation",
        "scenario_simulation_agent",
        (
            "what happens if",
            "what-if",
            "what if",
            "salary cut",
            "income decreases",
            "income increases",
            "major purchase",
            "can i afford",
            "afford a",
            "afford to buy",
        ),
    ),
    (
        "financial_advisory",
        "financial_advisor_agent",
        (
            "recommend",
            "prioritize",
            "prioritise",
            "this week",
            "emergency savings",
            "emergency fund",
            "how much should i save",
            "action plan",
            "improve my financial health",
            "what should i do",
        ),
    ),
    (
        "document_rag",
        "document_agent",
        (
            "uploaded",
            "my receipt",
            "receipt",
            "my bill",
            "my invoice",
            "credit card statement",
            "bank statement",
            "loan statement",
            "my statement",
            "ocr",
            "extracted data",
        ),
    ),
    (
        "knowledge_rag",
        "knowledge_agent",
        (
            "80c",
            "80d",
            "80ccd",
            "ltcg",
            "stcg",
            "capital gain",
            "tax regime",
            "new regime",
            "old regime",
            "standard deduction",
            "income tax",
            "rbi",
            "sebi",
            "nps",
            "ppf",
            "grace period",
            "key fact statement",
            "kfs",
            "tax rule",
            "regulation",
        ),
    ),
    (
        "budget_analysis",
        "budget_agent",
        ("budget", "overspend", "threshold", "allocation", "spending limit", "category cap"),
    ),
    (
        "investment_analysis",
        "investment_agent",
        (
            "invest",
            "portfolio",
            "stock",
            "mutual fund",
            "sip",
            "gold",
            "pnl",
            "p&l",
            "allocation",
            "net worth",
        ),
    ),
    (
        "debt_analysis",
        "debt_agent",
        ("loan", "emi", "debt", "repayment", "interest rate", "installment", "mortgage", "lender"),
    ),
    (
        "financial_health",
        "health_agent",
        ("financial health", "health score", "emergency fund", "debt-to-income", "dti", "score"),
    ),
    (
        "forecasting",
        "forecast_agent",
        (
            "forecast",
            "predict",
            "projection",
            "next month",
            "next three months",
            "afford",
            "scenario",
            "simulate",
            "save ",
        ),
    ),
    (
        "savings_planning",
        "savings_agent",
        ("saving", "savings goal", "goal", "target amount", "save money"),
    ),
    (
        "report_summary",
        "report_agent",
        (
            "report",
            "pdf",
            "csv",
            "export",
            "yearly summary",
            "quarterly summary",
            "monthly summary",
        ),
    ),
    (
        "expense_analysis",
        "expense_agent",
        (
            "spend",
            "expense",
            "merchant",
            "anomal",
            "food",
            "groceries",
            "biggest",
            "recurring",
            "cash flow",
            "cashflow",
            "income",
        ),
    ),
)


def classify_intent_deterministic(message: str) -> tuple[str, str, float]:
    """Map user prompt to `(detected_intent, selected_agent, confidence)` deterministically."""
    lower = message.lower()

    # Check multi-word specific phrases before broader keywords
    best_intent = "general_finance"
    best_agent = "general_agent"
    best_hits = 0

    for intent, agent, keywords in _RULES:
        hits = sum(1 for kw in keywords if kw in lower)
        if hits > best_hits:
            best_hits = hits
            best_intent = intent
            best_agent = agent

    if best_hits == 0:
        return "general_finance", "general_agent", 0.72
    confidence = min(0.96, 0.78 + 0.06 * best_hits)
    return best_intent, best_agent, round(confidence, 2)


def detect_read_only_proposal_intent(message: str) -> dict[str, object] | None:
    """Detect explicit request to propose a budget or savings goal (never auto-executed)."""
    lower = message.lower()
    # Example: "create a budget of 15000" or "set savings goal of 50000 for Travel"
    amount_match = re.search(r"(\d[\d,]*(?:\.\d{1,2})?)", message)
    if not amount_match:
        return None
    raw_amt = amount_match.group(1).replace(",", "")

    if re.search(r"\b(create|set|make|add)\b.*\bbudget\b", lower):
        return {
            "action_type": "create_budget",
            "title": "Proposed Monthly Budget",
            "amount": raw_amt,
        }
    if re.search(r"\b(create|set|start|add)\b.*\b(savings?\s+goal|goal)\b", lower):
        return {
            "action_type": "create_savings_goal",
            "title": "Proposed Savings Goal",
            "amount": raw_amt,
        }
    return None


async def classify_intent(
    *,
    message: str,
    llm_provider: LLMProvider | None = None,
    attached_document_ids: list[str] | None = None,
) -> tuple[str, str, float]:
    """Classify user intent with deterministic rules, document routing, and optional LLM."""
    if attached_document_ids:
        lower = message.lower()
        # Explicit non-document overrides only if user clearly asks unrelated personal telemetry
        non_doc_only = (
            "health score",
            "what-if",
            "what happens if",
            "net worth",
            "portfolio",
            "emi schedule",
        )
        if not any(tok in lower for tok in non_doc_only):
            return "document_rag", "document_agent", 0.96

    intent, agent, conf = classify_intent_deterministic(message)
    if agent != "general_agent" or llm_provider is None or not llm_provider.is_configured:
        return intent, agent, conf

    valid_map = {
        "expense_agent": "expense_analysis",
        "budget_agent": "budget_analysis",
        "savings_agent": "savings_planning",
        "investment_agent": "investment_analysis",
        "debt_agent": "debt_analysis",
        "health_agent": "financial_health",
        "forecast_agent": "forecasting",
        "report_agent": "report_summary",
        "knowledge_agent": "knowledge_rag",
        "document_agent": "document_rag",
        "financial_advisor_agent": "financial_advisory",
        "scenario_simulation_agent": "scenario_simulation",
        "general_agent": "general_finance",
    }
    try:
        prompt = (
            "Classify the user finance query into ONE agent name from: "
            + ", ".join(valid_map.keys())
            + ". Reply with ONLY the single agent name."
        )
        res = await llm_provider.generate(
            messages=[
                LLMMessage(role="system", content=prompt),
                LLMMessage(role="user", content=message[:500]),
            ],
            temperature=0.0,
        )
        candidate = res.text.strip().lower().split()[0]
        if candidate in valid_map:
            return valid_map[candidate], candidate, 0.85
    except Exception as exc:
        logger.debug("llm_intent_tiebreaker_skipped", extra={"error_type": type(exc).__name__})
    return intent, agent, conf
