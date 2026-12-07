"""Exact Decimal EMI calculation, amortization schedules, and prepayment simulation."""

import calendar
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from app.core.constants import MONEY_QUANTIZE

InterestType = Literal["reducing_balance", "flat_rate"]
_ZERO = Decimal("0.00")
_HIGH_PREC = Decimal("0.0000000001")


def add_months(dt: datetime, months: int) -> datetime:
    """Add calendar months while clamping day-of-month (handles Jan 31 -> Feb 28/29)."""
    normalized = dt.astimezone(UTC) if dt.tzinfo else dt.replace(tzinfo=UTC)
    total_months = (normalized.month - 1) + months
    year = normalized.year + total_months // 12
    month = (total_months % 12) + 1
    max_day = calendar.monthrange(year, month)[1]
    day = min(normalized.day, max_day)
    return normalized.replace(year=year, month=month, day=day)


@dataclass(frozen=True, slots=True)
class ScheduleEntry:
    """Single row of a loan amortization schedule."""

    installment_number: int
    due_date: datetime
    principal_component: Decimal
    interest_component: Decimal
    total_amount: Decimal
    remaining_principal: Decimal


def calculate_emi(
    *,
    principal_amount: Decimal,
    annual_interest_rate: Decimal,
    tenure_months: int,
    interest_type: InterestType = "reducing_balance",
) -> Decimal:
    """Calculate monthly EMI strictly with Decimal arithmetic (no float)."""
    principal = Decimal(principal_amount)
    rate = Decimal(annual_interest_rate)
    if principal <= _ZERO:
        raise ValueError("Principal amount must be positive")
    if rate < Decimal("0"):
        raise ValueError("Interest rate cannot be negative")
    if tenure_months <= 0:
        raise ValueError("Tenure months must be positive")

    months_dec = Decimal(tenure_months)
    if rate == Decimal("0"):
        return (principal / months_dec).quantize(MONEY_QUANTIZE, rounding=ROUND_HALF_UP)

    if interest_type == "flat_rate":
        years = months_dec / Decimal("12")
        total_interest = principal * (rate / Decimal("100")) * years
        return ((principal + total_interest) / months_dec).quantize(
            MONEY_QUANTIZE, rounding=ROUND_HALF_UP
        )

    monthly_rate = rate / Decimal("1200")
    compound = (Decimal("1") + monthly_rate) ** tenure_months
    emi = (principal * monthly_rate * compound) / (compound - Decimal("1"))
    return emi.quantize(MONEY_QUANTIZE, rounding=ROUND_HALF_UP)


def generate_amortization_schedule(
    *,
    principal_amount: Decimal,
    annual_interest_rate: Decimal,
    tenure_months: int,
    start_date: datetime,
    interest_type: InterestType = "reducing_balance",
    emi_override: Decimal | None = None,
) -> tuple[Decimal, list[ScheduleEntry]]:
    """Build exact amortization schedule whose principal components sum exactly to principal."""
    principal = Decimal(principal_amount).quantize(MONEY_QUANTIZE, rounding=ROUND_HALF_UP)
    rate = Decimal(annual_interest_rate)
    emi = (
        Decimal(emi_override).quantize(MONEY_QUANTIZE, rounding=ROUND_HALF_UP)
        if emi_override is not None
        else calculate_emi(
            principal_amount=principal,
            annual_interest_rate=rate,
            tenure_months=tenure_months,
            interest_type=interest_type,
        )
    )

    entries: list[ScheduleEntry] = []
    remaining = principal
    monthly_rate = rate / Decimal("1200")

    if interest_type == "flat_rate" or rate == Decimal("0"):
        total_interest = (
            (
                principal * (rate / Decimal("100")) * (Decimal(tenure_months) / Decimal("12"))
            ).quantize(MONEY_QUANTIZE, rounding=ROUND_HALF_UP)
            if rate > Decimal("0")
            else _ZERO
        )
        base_principal = (principal / Decimal(tenure_months)).quantize(
            MONEY_QUANTIZE, rounding=ROUND_HALF_UP
        )
        base_interest = (total_interest / Decimal(tenure_months)).quantize(
            MONEY_QUANTIZE, rounding=ROUND_HALF_UP
        )
        interest_remaining = total_interest

        for month_idx in range(1, tenure_months + 1):
            due_date = add_months(start_date, month_idx)
            if month_idx == tenure_months:
                principal_comp = remaining
                interest_comp = interest_remaining
            else:
                principal_comp = min(base_principal, remaining)
                interest_comp = min(base_interest, interest_remaining)
            total = (principal_comp + interest_comp).quantize(
                MONEY_QUANTIZE, rounding=ROUND_HALF_UP
            )
            remaining = (remaining - principal_comp).quantize(
                MONEY_QUANTIZE, rounding=ROUND_HALF_UP
            )
            interest_remaining = (interest_remaining - interest_comp).quantize(
                MONEY_QUANTIZE, rounding=ROUND_HALF_UP
            )
            entries.append(
                ScheduleEntry(
                    installment_number=month_idx,
                    due_date=due_date,
                    principal_component=principal_comp,
                    interest_component=interest_comp,
                    total_amount=total,
                    remaining_principal=remaining,
                )
            )
        return emi, entries

    # Reducing balance schedule with exact final-installment reconciliation.
    for month_idx in range(1, tenure_months + 1):
        due_date = add_months(start_date, month_idx)
        interest_comp = (remaining * monthly_rate).quantize(MONEY_QUANTIZE, rounding=ROUND_HALF_UP)
        if month_idx == tenure_months or remaining <= _ZERO:
            principal_comp = remaining
            total = (principal_comp + interest_comp).quantize(
                MONEY_QUANTIZE, rounding=ROUND_HALF_UP
            )
            remaining = _ZERO
        else:
            principal_comp = (emi - interest_comp).quantize(MONEY_QUANTIZE, rounding=ROUND_HALF_UP)
            if principal_comp < _ZERO:
                principal_comp = _ZERO
            if principal_comp >= remaining:
                principal_comp = remaining
            total = (principal_comp + interest_comp).quantize(
                MONEY_QUANTIZE, rounding=ROUND_HALF_UP
            )
            remaining = (remaining - principal_comp).quantize(
                MONEY_QUANTIZE, rounding=ROUND_HALF_UP
            )

        entries.append(
            ScheduleEntry(
                installment_number=month_idx,
                due_date=due_date,
                principal_component=principal_comp,
                interest_component=interest_comp,
                total_amount=total,
                remaining_principal=remaining,
            )
        )
        if remaining == _ZERO and month_idx < tenure_months:
            # Remaining months if custom higher EMI paid down principal early.
            break

    return emi, entries


@dataclass(frozen=True, slots=True)
class PrepaymentSimulation:
    """Comparison of standard schedule vs schedule with extra principal prepayments."""

    base_total_interest: Decimal
    simulated_total_interest: Decimal
    interest_saved: Decimal
    base_tenure_months: int
    simulated_tenure_months: int
    months_saved: int


def simulate_prepayment(
    *,
    principal_amount: Decimal,
    annual_interest_rate: Decimal,
    tenure_months: int,
    extra_monthly_payment: Decimal = _ZERO,
    lump_sum_prepayment: Decimal = _ZERO,
    prepayment_month: int = 1,
) -> PrepaymentSimulation:
    """Simulate interest & tenure savings under reducing-balance prepayment."""
    base_emi = calculate_emi(
        principal_amount=principal_amount,
        annual_interest_rate=annual_interest_rate,
        tenure_months=tenure_months,
        interest_type="reducing_balance",
    )
    _, base_entries = generate_amortization_schedule(
        principal_amount=principal_amount,
        annual_interest_rate=annual_interest_rate,
        tenure_months=tenure_months,
        start_date=datetime.now(UTC),
        interest_type="reducing_balance",
    )
    base_interest = sum((e.interest_component for e in base_entries), _ZERO).quantize(
        MONEY_QUANTIZE, rounding=ROUND_HALF_UP
    )

    remaining = Decimal(principal_amount).quantize(MONEY_QUANTIZE, rounding=ROUND_HALF_UP)
    monthly_rate = Decimal(annual_interest_rate) / Decimal("1200")
    sim_interest = _ZERO
    months_taken = 0
    extra_monthly = Decimal(extra_monthly_payment).quantize(MONEY_QUANTIZE, rounding=ROUND_HALF_UP)
    lump_sum = Decimal(lump_sum_prepayment).quantize(MONEY_QUANTIZE, rounding=ROUND_HALF_UP)

    for month_idx in range(1, tenure_months + 1):
        if remaining <= _ZERO:
            break
        months_taken += 1
        interest_comp = (remaining * monthly_rate).quantize(MONEY_QUANTIZE, rounding=ROUND_HALF_UP)
        sim_interest = (sim_interest + interest_comp).quantize(
            MONEY_QUANTIZE, rounding=ROUND_HALF_UP
        )

        scheduled_principal = max(_ZERO, base_emi - interest_comp) + extra_monthly
        if month_idx == prepayment_month and lump_sum > _ZERO:
            scheduled_principal += lump_sum

        principal_paid = min(remaining, scheduled_principal)
        remaining = (remaining - principal_paid).quantize(MONEY_QUANTIZE, rounding=ROUND_HALF_UP)

    return PrepaymentSimulation(
        base_total_interest=base_interest,
        simulated_total_interest=sim_interest,
        interest_saved=max(_ZERO, (base_interest - sim_interest).quantize(MONEY_QUANTIZE)),
        base_tenure_months=len(base_entries),
        simulated_tenure_months=months_taken,
        months_saved=max(0, len(base_entries) - months_taken),
    )
