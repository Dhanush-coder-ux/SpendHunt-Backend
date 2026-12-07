"""Unit tests for Milestone 5 forecasting math, health scoring rules, and PDF/CSV exporters."""

from decimal import Decimal

from app.modules.financial_health.scoring_rules import (
    HealthScoringConfig,
    evaluate_financial_health_components,
)
from app.modules.forecasting.methods import (
    confidence_band,
    exponential_smoothing,
    simple_moving_average,
)
from app.modules.reports.csv_exporter import build_financial_report_csv
from app.modules.reports.pdf_exporter import build_financial_report_pdf


def test_forecasting_sma_ema_and_confidence_bands() -> None:
    obs = [Decimal("10000.00"), Decimal("12000.00"), Decimal("14000.00"), Decimal("16000.00")]
    assert simple_moving_average(obs, window=3) == Decimal("14000.00")
    ema = exponential_smoothing(obs, alpha=Decimal("0.40"))
    assert Decimal("12000.00") < ema < Decimal("16000.00")
    low, high = confidence_band(point_estimate=ema, historical_values=obs, step_ahead=2)
    assert low < ema < high


def test_financial_health_scoring_and_insufficient_data() -> None:
    empty_res = evaluate_financial_health_components(
        monthly_income=Decimal("0.00"),
        monthly_expenses=Decimal("0.00"),
        liquid_cash_balance=Decimal("0.00"),
        monthly_debt_emi=Decimal("0.00"),
        credit_card_outstanding=Decimal("0.00"),
        active_budgets_count=0,
        budget_utilization_percent=Decimal("0.00"),
        exceeded_budgets_count=0,
        weekly_expense_buckets=[],
        total_posted_transactions=0,
    )
    assert empty_res.status == "insufficient_data"
    assert empty_res.overall_score is None
    assert "not a regulated credit score" in empty_res.disclaimer.lower()

    strong_res = evaluate_financial_health_components(
        monthly_income=Decimal("100000.00"),
        monthly_expenses=Decimal("45000.00"),
        liquid_cash_balance=Decimal("300000.00"),
        monthly_debt_emi=Decimal("10000.00"),
        credit_card_outstanding=Decimal("0.00"),
        active_budgets_count=2,
        budget_utilization_percent=Decimal("70.00"),
        exceeded_budgets_count=0,
        weekly_expense_buckets=[
            Decimal("11000.00"),
            Decimal("11500.00"),
            Decimal("10800.00"),
            Decimal("11200.00"),
        ],
        total_posted_transactions=12,
        config=HealthScoringConfig(),
    )
    assert strong_res.status == "computed"
    assert strong_res.overall_score is not None and strong_res.overall_score >= 85
    assert strong_res.tier == "strong"


def test_pdf_and_csv_report_serialization() -> None:
    summary = {
        "report_type": "monthly",
        "currency": "INR",
        "period_start": "2026-12-01T00:00:00+00:00",
        "period_end": "2026-12-31T23:59:59+00:00",
        "income_summary": {"total_amount": "100000.00", "transaction_count": 1},
        "expense_summary": {"total_amount": "25000.00", "transaction_count": 4},
        "cash_flow": {"net_cash_flow": "75000.00", "savings_rate_percent": "75.00"},
        "net_worth": {
            "cash_and_bank_balance": "120000.00",
            "investment_value": "50000.00",
            "total_assets": "170000.00",
            "credit_card_liabilities": "5000.00",
            "loan_outstanding": "30000.00",
            "total_liabilities": "35000.00",
            "net_worth": "135000.00",
        },
        "category_breakdown": [
            {
                "category_name": "Food",
                "total_amount": "8000.00",
                "percentage": "32.00",
                "transaction_count": 3,
            }
        ],
        "budget_performance": {
            "deduplicated_total_spent": "8000.00",
            "total_budgeted_amount": "15000.00",
            "overall_utilization_percent": "53.33",
        },
        "savings_progress": {
            "total_saved_amount": "40000.00",
            "total_target_amount": "100000.00",
            "overall_progress_percentage": "40.00",
        },
        "financial_obligations": {
            "monthly_loan_emi": "3000.00",
            "monthly_recurring_subscriptions": "649.00",
            "total_monthly_fixed_obligations": "3649.00",
            "upcoming_30d_loan_emis": "3000.00",
            "upcoming_30d_subscriptions": "649.00",
            "total_upcoming_30d_obligations": "3649.00",
        },
    }
    pdf_bytes = build_financial_report_pdf(summary)
    assert pdf_bytes.startswith(b"%PDF-1.4")
    assert b"%%EOF" in pdf_bytes
    assert b"FINPILOT AI - FINANCIAL INTELLIGENCE REPORT" in pdf_bytes

    csv_text = build_financial_report_csv(summary).decode("utf-8")
    assert "Net Worth,Net Worth,135000.00" in csv_text
    assert "Category Expense,Food,8000.00" in csv_text
