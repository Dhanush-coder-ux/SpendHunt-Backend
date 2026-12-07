# ADR 0007: Deterministic Financial Intelligence, Recommendations & What-If Simulations

## Status
Accepted (Milestone 8)

## Decisions

1. **Pure Deterministic Financial Calculations (`app/modules/recommendations/intelligence_engine.py`, `simulation.py`):**
   - All spending behavior, savings capacity, liquid emergency reserve coverage (explicitly excluding investments), Debt Avalanche/Snowball comparisons, goal ETAs, and 9 what-if simulations compute strictly using `Decimal` and existing M3–M5 services (`FinancialIntelligenceFacade`, `LoanService`, `SavingsService`, `BudgetService`, `SpendingIntelligenceService`).

2. **Transparent Configurable Scoring & Feedback Personalization:**
   - Recommendations rank via transparent weighted domain signals (`impact`, `urgency`, `risk`, `goal_alignment`, `confidence`) modulated by bounded user feedback weights (`[0.40, 1.40]`), with explicit rationale strings, deduplication keys, cooldown windows, and expiry timestamps. No uncalibrated probability percentages or opaque ML black boxes are surfaced.

3. **Non-Mutating LangGraph Advisory & Simulation Agents:**
   - Added `financial_advisor_agent` and `scenario_simulation_agent` to `StateGraph` alongside strictly `user_id`-scoped read-only tools. Account balances and ledgers are never mutated automatically.
