"""Unit tests for investment P&L metrics and fail-closed market provider."""

from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

from app.integrations.market_data.providers import UnconfiguredMarketDataProvider
from app.modules.investments.models import Investment
from app.modules.investments.service import compute_investment_metrics


def test_compute_investment_metrics_positive_and_zero_qty() -> None:
    holding = Investment(
        user_id=uuid4(),
        name="Nifty 50 ETF",
        asset_type="stocks",
        symbol="NIFTYBEES",
        quantity=Decimal("100.000000"),
        average_purchase_price=Decimal("200.0000"),
        invested_amount=Decimal("20000.00"),
        current_value=Decimal("24500.00"),
        realized_pnl=Decimal("1200.00"),
        currency="INR",
        purchase_date=datetime.now(UTC),
        status="active",
    )
    metrics = compute_investment_metrics(holding)
    assert metrics["unrealized_pnl"] == Decimal("4500.00")
    assert metrics["unrealized_pnl_pct"] == Decimal("22.50")
    assert metrics["total_pnl"] == Decimal("5700.00")
    assert metrics["current_unit_price"] == Decimal("245.0000")

    holding.quantity = Decimal("0.000000")
    holding.invested_amount = Decimal("0.00")
    holding.current_value = Decimal("0.00")
    zero_metrics = compute_investment_metrics(holding)
    assert zero_metrics["current_unit_price"] == Decimal("0.0000")
    assert zero_metrics["unrealized_pnl_pct"] == Decimal("0.00")


async def test_unconfigured_market_provider_never_fabricates_quotes() -> None:
    provider = UnconfiguredMarketDataProvider()
    assert provider.is_configured is False
    assert await provider.fetch_quote(symbol="TCS", asset_type="stocks", currency="INR") is None
    assert await provider.fetch_quotes_batch(items=[("TCS", "stocks", "INR")]) == {}
