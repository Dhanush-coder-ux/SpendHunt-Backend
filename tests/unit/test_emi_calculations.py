"""Unit tests for exact Decimal EMI, amortization schedules, and prepayment math."""

from datetime import UTC, datetime
from decimal import Decimal

from app.modules.loans.emi_calculator import (
    add_months,
    calculate_emi,
    generate_amortization_schedule,
    simulate_prepayment,
)


def test_reducing_balance_emi_and_schedule_reconciliation() -> None:
    principal = Decimal("500000.00")
    emi = calculate_emi(
        principal_amount=principal,
        annual_interest_rate=Decimal("10.00"),
        tenure_months=24,
        interest_type="reducing_balance",
    )
    assert emi == Decimal("23072.46")

    _, entries = generate_amortization_schedule(
        principal_amount=principal,
        annual_interest_rate=Decimal("10.00"),
        tenure_months=24,
        start_date=datetime(2026, 1, 31, tzinfo=UTC),
        interest_type="reducing_balance",
    )
    assert len(entries) == 24
    assert sum((e.principal_component for e in entries), Decimal("0.00")) == principal
    assert entries[-1].remaining_principal == Decimal("0.00")
    # Month-end clamping check: Jan 31 + 1 month = Feb 28 (non-leap 2026)
    assert entries[0].due_date.month == 2
    assert entries[0].due_date.day == 28


def test_flat_rate_and_zero_interest_emi() -> None:
    zero_emi = calculate_emi(
        principal_amount=Decimal("12000.00"),
        annual_interest_rate=Decimal("0.00"),
        tenure_months=12,
    )
    assert zero_emi == Decimal("1000.00")

    flat_emi, entries = generate_amortization_schedule(
        principal_amount=Decimal("120000.00"),
        annual_interest_rate=Decimal("10.00"),
        tenure_months=12,
        start_date=datetime(2026, 1, 1, tzinfo=UTC),
        interest_type="flat_rate",
    )
    assert flat_emi == Decimal("11000.00")
    assert sum((e.principal_component for e in entries), Decimal("0.00")) == Decimal("120000.00")
    assert sum((e.interest_component for e in entries), Decimal("0.00")) == Decimal("12000.00")


def test_prepayment_simulation_saves_interest_and_months() -> None:
    sim = simulate_prepayment(
        principal_amount=Decimal("1000000.00"),
        annual_interest_rate=Decimal("9.50"),
        tenure_months=60,
        extra_monthly_payment=Decimal("5000.00"),
        lump_sum_prepayment=Decimal("100000.00"),
        prepayment_month=6,
    )
    assert sim.interest_saved > Decimal("0.00")
    assert sim.months_saved > 0
    assert sim.simulated_tenure_months < sim.base_tenure_months
    assert add_months(datetime(2024, 2, 29, tzinfo=UTC), 12).day == 28
