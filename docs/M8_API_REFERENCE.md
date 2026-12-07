# FinPilot AI — Milestone 8 REST API Reference

Base prefix: `/api/v1` (Bearer JWT required on all endpoints).

## Recommendations (`/api/v1/recommendations`)
- `GET /overview?currency=INR` — Active count, impact totals, top recommendation, and full `FinancialIntelligenceBundle`.
- `GET /active` — Active non-expired recommendations sorted by `priority_score`.
- `GET /history?status=&category=&page=1&page_size=20` — Paginated recommendation archive.
- `GET /{recommendation_id}` — Detailed recommendation & evidence (transitions `active` -> `viewed`).
- `POST /generate` — Execute deterministic rule engine (`currency`, `force_refresh`, `max_results`).
- `POST /{recommendation_id}/feedback` — Persist feedback (`accepted|rejected|dismissed|helpful|not_helpful|completed`).
- `POST /{recommendation_id}/accept` — Accept recommendation & optionally auto-build an action plan.
- `POST /{recommendation_id}/dismiss` — Dismiss or reject with reason.
- `GET /preferences`, `PATCH /preferences` — Control disabled categories, explanation style, EF months (`3|6|9|12`), savings rate target, cooldowns.

## Financial Simulations (`/api/v1/financial-simulations`)
- `POST /` — Run & persist any of the 9 deterministic scenarios.
- `GET /` — Paginated saved scenarios.
- `GET /{scenario_id}` — Saved scenario detail.
- `DELETE /{scenario_id}` — Owner-verified scenario deletion.

## Financial Action Plans (`/api/v1/action-plans`)
- `POST /` — Create plan with optional initial checklist items.
- `GET /` — Paginated plans (`status=active|completed|archived`).
- `GET /{plan_id}`, `PATCH /{plan_id}` — Inspect or update plan metadata/status.
- `POST /{plan_id}/items`, `PATCH /{plan_id}/items/{item_id}`, `DELETE /{plan_id}/items/{item_id}` — Manage checklist items with live `progress_percentage` recalculation.
