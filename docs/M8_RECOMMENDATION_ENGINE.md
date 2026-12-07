# FinPilot AI — Personalized Recommendation Engine (M8)

## 1. Categories Covered (10)

`spending_optimization`, `budget_optimization`, `savings_improvement`, `emergency_fund_planning`, `debt_reduction`, `savings_goal_optimization`, `subscription_optimization`, `cash_flow_management`, `financial_health_improvement`, `financial_risk_warnings`.

## 2. Transparent Prioritization Formula

Each candidate emitted by deterministic domain rules (`app/modules/recommendations/rules/`) is scored transparently in [scoring.py](file:///d:/expense%20tracker/finpilot-backend/app/modules/recommendations/scoring.py):

- **Impact (`0.28`)**: normalized `estimated_monthly_impact` relative to verified monthly income baseline.
- **Urgency (`0.22`)**: rule urgency signal (`0.00–1.00`).
- **Risk (`0.20`)**: risk exposure signal (`0.00–1.00`; risk >= `0.90` elevates to `critical`).
- **Goal Alignment (`0.15`)**: alignment with active user savings/emergency goals.
- **Confidence (`0.15`)**: `0.45 * data_quality_score + 0.55 * evidence_strength`.
- **Feedback Multiplier (`[0.40, 1.40]`)**: deterministic preference adjustment from prior accepted/helpful (`+0.10`) or dismissed/rejected (`-0.12`) actions.

These scores govern priority ranking (`critical`, `high`, `medium`, `low`) and are **not** statistical probability claims.

## 3. Lifecycle, Deduplication & Cooldowns

`generated` / `active` -> `viewed` -> `accepted` / `rejected` / `dismissed` -> `completed` / `expired`.
Active keys and recently dismissed/completed keys inside `cooldown_days` are deduplicated before top-N capping (`max_active_recommendations`).
