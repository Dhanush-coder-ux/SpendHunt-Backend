"""Unit tests for Decimal savings goal progress and ETA projections."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from app.modules.savings.service import compute_goal_metrics


def test_savings_goal_progress_and_projections() -> None:
    now = datetime(2026, 6, 1, tzinfo=UTC)
    created = now - timedelta(days=61)
    target_date = now + timedelta(days=120)

    (
        remaining,
        progress_pct,
        days_remaining,
        _months_remaining,
        required_monthly,
        _avg_pace,
        est_completion,
        is_completed,
    ) = compute_goal_metrics(
        target_amount=Decimal("100000.00"),
        current_amount=Decimal("40000.00"),
        target_date=target_date,
        created_at=created,
        now=now,
    )
    assert remaining == Decimal("60000.00")
    assert progress_pct == Decimal("40.00")
    assert days_remaining == 120
    assert required_monthly > Decimal("0.00")
    assert est_completion is not None
    assert is_completed is False


def test_savings_goal_completed_state() -> None:
    now = datetime(2026, 6, 1, tzinfo=UTC)
    (
        remaining,
        progress_pct,
        _days,
        _months,
        required_monthly,
        _pace,
        _est,
        is_completed,
    ) = compute_goal_metrics(
        target_amount=Decimal("50000.00"),
        current_amount=Decimal("55000.00"),
        target_date=now + timedelta(days=90),
        created_at=now - timedelta(days=30),
        now=now,
    )
    assert remaining == Decimal("0.00")
    assert progress_pct == Decimal("100.00")
    assert required_monthly == Decimal("0.00")
    assert is_completed is True
