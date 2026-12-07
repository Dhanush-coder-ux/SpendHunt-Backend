# FinPilot AI — Deterministic What-If Simulation Engine (M8)

Implemented in [simulation.py](file:///d:/expense%20tracker/finpilot-backend/app/modules/recommendations/simulation.py) using `Decimal` arithmetic anchored to the user's verified ledger state.

## Supported Scenario Types (9)

1. `income_increase`
2. `income_decrease` (flags reserve depletion warnings when expenses exceed reduced income)
3. `expense_increase`
4. `expense_decrease`
5. `additional_savings` (flags when requested savings exceeds current cash-flow surplus)
6. `additional_debt_repayment` (runs M4 `simulate_prepayment` on highest-APR active loan to report exact interest & months saved)
7. `major_purchase_affordability` (evaluates down-payment impact on liquid reserves, post-purchase emergency months, reducing-balance EMI via `compute_emi`, and affordability flag)
8. `goal_contribution_change` (recomputes goal completion horizon & months saved)
9. `emergency_fund_contribution_change` (recomputes months to reach 3/6/9/12-month emergency target)

Every simulation returns `baseline_position`, `projected_position`, `monthly_cashflow_impact`, `savings_impact_over_horizon`, `debt_impact`, `goal_completion_impact`, `assumptions`, and `warnings_and_limitations`. Optional `assumed_annual_return_percent` compounding explicitly labels outputs as non-guaranteed hypothetical illustrations.
