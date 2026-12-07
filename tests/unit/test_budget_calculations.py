"""Unit tests for pure budget utilization and threshold calculations."""

from decimal import Decimal

from app.modules.budgets.service import compute_utilization


def test_budget_utilization_under_threshold() -> None:
    remaining, pct, threshold_breached, exceeded = compute_utilization(
        limit_amount=Decimal("10000.00"),
        spent_amount=Decimal("5000.00"),
        alert_threshold=Decimal("0.8000"),
    )
    assert remaining == Decimal("5000.00")
    assert pct == Decimal("50.00")
    assert threshold_breached is False
    assert exceeded is False


def test_budget_utilization_threshold_reached_and_exceeded() -> None:
    remaining, pct, threshold_breached, exceeded = compute_utilization(
        limit_amount=Decimal("10000.00"),
        spent_amount=Decimal("8500.00"),
        alert_threshold=Decimal("0.8000"),
    )
    assert remaining == Decimal("1500.00")
    assert pct == Decimal("85.00")
    assert threshold_breached is True
    assert exceeded is False

    rem_over, pct_over, breached_over, is_exceeded = compute_utilization(
        limit_amount=Decimal("10000.00"),
        spent_amount=Decimal("11250.00"),
        alert_threshold=Decimal("0.8000"),
    )
    assert rem_over == Decimal("-1250.00")
    assert pct_over == Decimal("112.50")
    assert breached_over is True
    assert is_exceeded is True
