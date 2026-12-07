"""Unit tests for recurrence date stepping, edge cases, and cost normalization."""

from datetime import UTC, datetime
from decimal import Decimal

from app.modules.subscriptions.recurrence import (
    advance_billing_date,
    generate_upcoming_dates,
    normalize_to_monthly_cost,
    normalize_to_yearly_cost,
)


def test_month_end_and_leap_year_stepping() -> None:
    jan31 = datetime(2026, 1, 31, 9, 0, tzinfo=UTC)
    feb = advance_billing_date(current=jan31, billing_cycle="monthly", anchor_day=31)
    assert feb.month == 2 and feb.day == 28
    mar = advance_billing_date(current=feb, billing_cycle="monthly", anchor_day=31)
    assert mar.month == 3 and mar.day == 31

    leap_day = datetime(2024, 2, 29, tzinfo=UTC)
    next_year = advance_billing_date(current=leap_day, billing_cycle="yearly", anchor_day=29)
    assert next_year.year == 2025 and next_year.month == 2 and next_year.day == 28

    q = advance_billing_date(current=datetime(2026, 1, 15, tzinfo=UTC), billing_cycle="quarterly")
    assert q.month == 4 and q.day == 15

    custom = advance_billing_date(
        current=datetime(2026, 1, 1, tzinfo=UTC),
        billing_cycle="custom",
        billing_interval=10,
    )
    assert custom.day == 11


def test_generate_upcoming_dates_and_cost_normalization() -> None:
    dates = generate_upcoming_dates(
        next_billing_date=datetime(2026, 3, 1, tzinfo=UTC),
        billing_cycle="weekly",
        billing_interval=1,
        horizon_end=datetime(2026, 3, 20, tzinfo=UTC),
    )
    assert [d.day for d in dates] == [1, 8, 15]

    assert normalize_to_monthly_cost(
        amount=Decimal("3000.00"), billing_cycle="quarterly"
    ) == Decimal("1000.00")
    assert normalize_to_yearly_cost(amount=Decimal("499.00"), billing_cycle="monthly") == Decimal(
        "5988.00"
    )
    assert normalize_to_monthly_cost(amount=Decimal("12000.00"), billing_cycle="yearly") == Decimal(
        "1000.00"
    )
