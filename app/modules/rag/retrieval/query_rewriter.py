"""Conversational follow-up resolution, query rewriting, and multi-query expansion."""

import re
from dataclasses import dataclass

_PRONOUN_FOLLOWUP_RE = re.compile(
    r"\b(it|its|that|this|those|these|them|the\s+rule|the\s+document|that\s+bill|last\s+receipt)\b",
    re.IGNORECASE,
)

_ACRONYM_EXPANSIONS: dict[str, str] = {
    "80c": "Section 80C tax deduction ELSS PPF EPF",
    "80d": "Section 80D health insurance medical deduction",
    "80ccd": "Section 80CCD NPS National Pension System",
    "ltcg": "Long Term Capital Gains Section 112A equity mutual funds",
    "stcg": "Short Term Capital Gains Section 111A",
    "nps": "National Pension System Tier I Tier II",
    "rbi": "Reserve Bank of India credit card digital lending",
    "sebi": "SEBI mutual fund TER direct regular",
    "mad": "Minimum Amount Due credit card grace period",
    "emi": "loan EMI prepayment interest principal",
    "ter": "Total Expense Ratio direct vs regular mutual fund",
    "kfs": "Key Fact Statement digital lending APR",
    "gst": "GST CGST SGST tax invoice",
}


@dataclass(frozen=True, slots=True)
class RewrittenQueryPlan:
    """Resolved standalone query plus multi-query variants for recall boost."""

    resolved_query: str
    sub_queries: list[str]
    was_followup_resolved: bool


def rewrite_query_for_rag(
    *,
    query: str,
    conversation_history: list[dict[str, str]] | None = None,
    max_queries: int = 3,
) -> RewrittenQueryPlan:
    """Resolve conversational pronouns and expand domain acronyms into clean sub-queries."""
    base = " ".join(query.strip().split())
    was_resolved = False

    if conversation_history and _PRONOUN_FOLLOWUP_RE.search(base):
        prior_users = [
            m.get("content", "").strip()
            for m in conversation_history
            if m.get("role") == "user" and m.get("content", "").strip()
        ]
        if prior_users:
            anchor = prior_users[-1][:140]
            if anchor.lower() not in base.lower():
                base = f"{base} (context: {anchor})"
                was_resolved = True

    variants: list[str] = [base]

    # Expansion variant adding key Indian financial definitions
    tokens = re.findall(r"[a-z0-9]+", base.lower())
    expansions = [_ACRONYM_EXPANSIONS[t] for t in tokens if t in _ACRONYM_EXPANSIONS]
    if expansions:
        expanded = f"{base} {' '.join(dict.fromkeys(expansions))}".strip()
        if expanded != base:
            variants.append(expanded)

    # Focused keyword variant stripping conversational filler
    keywords = [
        t
        for t in tokens
        if t
        not in {
            "what",
            "is",
            "the",
            "for",
            "my",
            "how",
            "much",
            "can",
            "do",
            "does",
            "explain",
            "tell",
            "me",
            "about",
            "please",
            "under",
            "with",
        }
    ]
    if len(keywords) >= 2:
        kw_query = " ".join(keywords)
        if kw_query.lower() not in {v.lower() for v in variants}:
            variants.append(kw_query)

    return RewrittenQueryPlan(
        resolved_query=base,
        sub_queries=variants[:max_queries],
        was_followup_resolved=was_resolved,
    )
