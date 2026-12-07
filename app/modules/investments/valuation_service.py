"""Valuation tracking and market-data refresh helpers for investments."""

from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal

from app.core.constants import MONEY_QUANTIZE
from app.integrations.market_data.base import MarketDataProvider
from app.modules.investments.exceptions import (
    InvestmentValidationError,
    MarketDataUnavailableError,
)
from app.modules.investments.models import Investment, InvestmentValuation
from app.modules.investments.repository import InvestmentRepository

_PRICE_QUANTIZE = Decimal("0.0001")


async def record_valuation_snapshot(
    *,
    repo: InvestmentRepository,
    investment: Investment,
    unit_price: Decimal | None,
    total_value: Decimal | None,
    valuation_date: datetime,
    source: str,
) -> InvestmentValuation:
    """Append an InvestmentValuation record and update holding current_value."""
    qty = Decimal(investment.quantity)

    if total_value is not None and unit_price is None:
        resolved_total = Decimal(total_value).quantize(MONEY_QUANTIZE, rounding=ROUND_HALF_UP)
        resolved_price = (
            (resolved_total / qty).quantize(_PRICE_QUANTIZE, rounding=ROUND_HALF_UP)
            if qty > Decimal("0")
            else Decimal("0.0000")
        )
    elif unit_price is not None:
        resolved_price = Decimal(unit_price).quantize(_PRICE_QUANTIZE, rounding=ROUND_HALF_UP)
        resolved_total = (
            Decimal(total_value).quantize(MONEY_QUANTIZE, rounding=ROUND_HALF_UP)
            if total_value is not None
            else (qty * resolved_price).quantize(MONEY_QUANTIZE, rounding=ROUND_HALF_UP)
        )
    else:
        raise InvestmentValidationError(
            message="Either unit_price or total_value must be supplied for valuation.",
        )

    investment.current_value = resolved_total
    snapshot = InvestmentValuation(
        investment_id=investment.id,
        valuation_date=valuation_date,
        quantity=qty,
        unit_price=resolved_price,
        total_value=resolved_total,
        source=source,
    )
    return await repo.add_valuation(snapshot)


async def refresh_investment_from_market_provider(
    *,
    repo: InvestmentRepository,
    investment: Investment,
    provider: MarketDataProvider,
) -> InvestmentValuation:
    """Fetch a live quote from an external MarketDataProvider; never fabricate quotes."""
    if not provider.is_configured:
        raise MarketDataUnavailableError(
            message=(
                f"Market data provider '{provider.provider_name}' is not configured; "
                "submit a manual valuation instead."
            ),
        )
    if not investment.symbol:
        raise InvestmentValidationError(
            message="Cannot fetch market quote for an investment without a ticker symbol.",
        )
    quote = await provider.fetch_quote(
        symbol=investment.symbol,
        asset_type=investment.asset_type,
        currency=investment.currency,
    )
    if quote is None:
        raise MarketDataUnavailableError(
            message=f"No quote returned for symbol '{investment.symbol}'.",
        )

    val_dt = quote.as_of.astimezone(UTC) if quote.as_of.tzinfo else quote.as_of.replace(tzinfo=UTC)
    return await record_valuation_snapshot(
        repo=repo,
        investment=investment,
        unit_price=quote.price,
        total_value=None,
        valuation_date=val_dt,
        source="market_provider",
    )
