"""Timezone-aware Decimal recurrence stepping and normalized cost calculations."""

import calendar
from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from app.core.constants import MONEY_QUANTIZE

BillingCycle = Literal["daily", "weekly", "monthly", "quarterly", "yearly", "custom"]


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _add_calendar_months(dt: datetime, months: int, anchor_day: int | None = None) -> datetime:
    normalized = _as_utc(dt)
    total_months = (normalized.month - 1) + months
    year = normalized.year + total_months // 12
    month = (total_months % 12) + 1
    target_day = anchor_day if anchor_day is not None else normalized.day
    max_day = calendar.monthrange(year, month)[1]
    return normalized.replace(year=year, month=month, day=min(target_day, max_day))


def advance_billing_date(
    *,
    current: datetime,
    billing_cycle: BillingCycle,
    billing_interval: int = 1,
    anchor_day: int | None = None,
) -> datetime:
    """Compute the next billing timestamp strictly after `current`."""
    if billing_interval < 1:
        raise ValueError("billing_interval must be >= 1")
    normalized = _as_utc(current)
    day_anchor = anchor_day if anchor_day is not None else normalized.day

    if billing_cycle == "daily":
        return normalized + timedelta(days=billing_interval)
    if billing_cycle == "weekly":
        return normalized + timedelta(weeks=billing_interval)
    if billing_cycle == "monthly":
        return _add_calendar_months(normalized, billing_interval, anchor_day=day_anchor)
    if billing_cycle == "quarterly":
        return _add_calendar_months(normalized, 3 * billing_interval, anchor_day=day_anchor)
    if billing_cycle == "yearly":
        return _add_calendar_months(normalized, 12 * billing_interval, anchor_day=day_anchor)
    # "custom": interval represents N days
    return normalized + timedelta(days=billing_interval)


def generate_upcoming_dates(
    *,
    next_billing_date: datetime,
    billing_cycle: BillingCycle,
    billing_interval: int,
    horizon_end: datetime,
    start_anchor_day: int | None = None,
    end_date: datetime | None = None,
    limit: int = 24,
) -> list[datetime]:
    """Generate scheduled occurrence timestamps up to `horizon_end` (inclusive)."""
    current = _as_utc(next_billing_date)
    limit_end = _as_utc(horizon_end)
    if end_date is not None:
        normalized_end = _as_utc(end_date)
        if normalized_end < limit_end:
            limit_end = normalized_end

    anchor = start_anchor_day if start_anchor_day is not None else current.day
    dates: list[datetime] = []
    while current <= limit_end and len(dates) < limit:
        dates.append(current)
        current = advance_billing_date(
            current=current,
            billing_cycle=billing_cycle,
            billing_interval=billing_interval,
            anchor_day=anchor,
        )
    return dates


def normalize_to_monthly_cost(
    *,
    amount: Decimal,
    billing_cycle: BillingCycle,
    billing_interval: int = 1,
) -> Decimal:
    """Normalize a subscription amount to its monthly run-rate cost in Decimal."""
    amt = Decimal(amount)
    interval = Decimal(max(1, billing_interval))

    if billing_cycle == "daily":
        monthly = amt * (Decimal("365") / Decimal("12")) / interval
    elif billing_cycle == "weekly":
        monthly = amt * (Decimal("52") / Decimal("12")) / interval
    elif billing_cycle == "monthly":
        monthly = amt / interval
    elif billing_cycle == "quarterly":
        monthly = amt / (Decimal("3") * interval)
    elif billing_cycle == "yearly":
        monthly = amt / (Decimal("12") * interval)
    else:  # custom N days
        monthly = amt * (Decimal("365") / Decimal("12")) / interval

    return monthly.quantize(MONEY_QUANTIZE, rounding=ROUND_HALF_UP)


def normalize_to_yearly_cost(
    *,
    amount: Decimal,
    billing_cycle: BillingCycle,
    billing_interval: int = 1,
) -> Decimal:
    """Normalize a subscription amount to its annualized cost in Decimal."""
    amt = Decimal(amount)
    interval = Decimal(max(1, billing_interval))

    if billing_cycle == "daily":
        yearly = amt * Decimal("365") / interval
    elif billing_cycle == "weekly":
        yearly = amt * Decimal("52") / interval
    elif billing_cycle == "monthly":
        yearly = amt * Decimal("12") / interval
    elif billing_cycle == "quarterly":
        yearly = amt * Decimal("4") / interval
    elif billing_cycle == "yearly":
        yearly = amt / interval
    else:  # custom N days
        yearly = amt * Decimal("365") / interval

    return yearly.quantize(MONEY_QUANTIZE, rounding=ROUND_HALF_UP)
