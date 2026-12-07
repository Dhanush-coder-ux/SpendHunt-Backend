# FinPilot AI — Flutter Integration Guide (Milestone 8)

All endpoints reside under `/api/v1` and require `Authorization: Bearer <access_token>`.

## 1. Recommendation Feed & Priority Badges
- Fetch overview on Financial Intelligence tab: `GET /api/v1/recommendations/overview?currency=INR`.
- Render priority badge colors from `priority` (`critical`, `high`, `medium`, `low`), monthly impact badge (`estimated_monthly_impact`), and expandable "Why this recommendation?" card (`priority_explanation` + `evidence_metadata`).
- Example recommendation payload:
```json
{
  "success": true,
  "data": {
    "id": "8b7d4c61-...",
    "category": "emergency_fund_planning",
    "priority": "critical",
    "priority_score": "0.8420",
    "confidence_score": "0.8950",
    "estimated_monthly_impact": "15000.00",
    "estimated_annual_impact": "180000.00",
    "status": "active"
  }
}
```

## 2. Feedback & Converting to Action Plans
- Tap **Helpful / Not Helpful**: `POST /api/v1/recommendations/{id}/feedback` (`{"feedback_type": "helpful"}`).
- Tap **Dismiss**: `POST /api/v1/recommendations/{id}/dismiss` (`{"status": "dismissed", "reason": "..."}`).
- Tap **Start Action Plan**: `POST /api/v1/recommendations/{id}/accept` (`{"create_action_plan": true, "target_period": "monthly"}`).

## 3. What-If Financial Simulator UI
- Call `POST /api/v1/financial-simulations`:
```json
{
  "scenario_name": "Car Purchase Check",
  "scenario_type": "major_purchase_affordability",
  "currency": "INR",
  "months_ahead": 12,
  "purchase_price": "400000.00",
  "down_payment": "80000.00",
  "loan_tenure_months": 48,
  "annual_interest_rate": "9.50"
}
```
- Render `baseline_position` vs `projected_position`, `monthly_cashflow_impact`, `debt_impact.is_cashflow_affordable`, and display all items in `warnings_and_limitations`.

## 4. Action Plans & Progress Bar
- Track checklist via `GET /api/v1/action-plans/{plan_id}` and toggle checkboxes via `PATCH /api/v1/action-plans/{plan_id}/items/{item_id}` (`{"status": "completed"}`).
- Re-render progress slider directly from server `progress_percentage` (`0.00` to `100.00`).
- Completing an item never transfers money automatically; if an action involves creating a transaction/budget, invoke existing M6 `/api/v1/ai/actions/{id}/approve`.

## 5. Error Handling
- `401/403`: Refresh token or re-authenticate.
- `404`: Resource deleted or outside user scope.
- `422`: Highlight invalid form field (`purchase_price` missing, invalid `emergency_fund_target_months`).
- `429`: Respect rate limits on `/recommendations/generate` and `/financial-simulations`.
