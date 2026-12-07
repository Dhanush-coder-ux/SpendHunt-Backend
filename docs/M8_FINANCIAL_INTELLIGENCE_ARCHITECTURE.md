# FinPilot AI — M8 Advanced Financial Intelligence Architecture

## 1. Overview

Milestone 8 (`app/modules/recommendations/`) layers deterministic financial advisory intelligence, personalized prioritized recommendations, what-if scenario simulations, feedback personalization, and multi-step action plans onto FinPilot's verified M1–M7 modular monolith.

**Core Design Invariants:**
1. **Zero LLM Math:** Every balance, cash-flow margin, emergency reserve, EMI saving, and goal ETA executes in deterministic Python using `Decimal` (`NUMERIC(18, 2)`).
2. **Reuse Authoritative M3–M5 Services:** Reuses `FinancialIntelligenceFacade`, `SpendingIntelligenceService`, `CashFlowIntelligenceService`, `BudgetService`, `SavingsService` (`compute_goal_metrics`), `LoanService` (`simulate_prepayment`, `compute_emi`), and `SubscriptionService`.
3. **Strict Tenant Isolation & Non-Mutation:** All queries, scenarios, plans, LangGraph tools, and Redis epoch keys (`m8:epoch:user:{user_id}`) bind strictly to verified JWT `AuthContext.user.id`. Neither M8 recommendations nor LangGraph agents automatically move money.

## 2. Database Schema (`0008_advanced_financial_intelligence`)

| Table | Purpose |
| :--- | :--- |
| `financial_recommendations` | Prioritized recommendations (`priority`, `priority_score`, `confidence_score`, `estimated_monthly_impact`, `dedupe_key`, lifecycle timestamps, `expires_at`). |
| `recommendation_feedback` | Accepted/rejected/dismissed/helpful/not_helpful/completed events with reasons. |
| `recommendation_preferences` | User-controlled `disabled_categories`, `category_weights`, `preferred_explanation_style`, `emergency_fund_target_months` (3/6/9/12), `target_savings_rate_percent`, `max_active_recommendations`, `generation_frequency`, `cooldown_days`. |
| `financial_scenarios` | Persisted what-if simulation inputs, `calculated_results`, and `baseline_snapshot_id`. |
| `financial_action_plans` | Multi-step action plans optionally linked to recommendations, tracking `progress_percentage`. |
| `financial_action_items` | Checklist items (`pending`, `in_progress`, `completed`, `skipped`) driving plan progress. |

## 3. LangGraph Agentic Extensions

- `financial_advisor_agent`: combines `get_personalized_recommendations`, `get_savings_and_emergency_intelligence`, `get_spending_behavior_intelligence`, `get_debt_optimization_comparison`, and `search_shared_financial_knowledge`.
- `scenario_simulation_agent`: parses hypothetical queries and runs `simulate_what_if_scenario` deterministically read-only.
- Existing `expense_agent`, `savings_agent`, and `debt_agent` gain optional access to M8 intelligence tools while remaining strictly read-only.
