"""Deterministic rule engines evaluating all 10 personal finance recommendation categories."""

from app.modules.recommendations.rules.budget_rules import evaluate_budget_rules
from app.modules.recommendations.rules.candidate import RecommendationCandidate
from app.modules.recommendations.rules.debt_rules import evaluate_debt_rules
from app.modules.recommendations.rules.emergency_fund_rules import evaluate_emergency_fund_rules
from app.modules.recommendations.rules.goal_rules import evaluate_goal_rules
from app.modules.recommendations.rules.savings_rules import evaluate_savings_rules
from app.modules.recommendations.rules.spending_rules import evaluate_spending_rules
from app.modules.recommendations.rules.subscription_rules import evaluate_subscription_rules

__all__ = [
    "RecommendationCandidate",
    "evaluate_budget_rules",
    "evaluate_debt_rules",
    "evaluate_emergency_fund_rules",
    "evaluate_goal_rules",
    "evaluate_savings_rules",
    "evaluate_spending_rules",
    "evaluate_subscription_rules",
]
