"""Built-in market data provider implementations and factory."""

from app.integrations.market_data.base import MarketDataProvider, MarketQuote


class UnconfiguredMarketDataProvider(MarketDataProvider):
    """Fail-closed default provider when no live market data feed is configured.

    Never fabricates random or synthetic quotes. Callers must either allow manual
    valuations (`user_provided`) or handle unavailable quotes cleanly.
    """

    provider_name = "unconfigured"

    @property
    def is_configured(self) -> bool:
        return False

    async def fetch_quote(
        self,
        *,
        symbol: str,
        asset_type: str,
        currency: str,
    ) -> MarketQuote | None:
        _ = (symbol, asset_type, currency)
        return None

    async def fetch_quotes_batch(
        self,
        *,
        items: list[tuple[str, str, str]],
    ) -> dict[str, MarketQuote]:
        _ = items
        return {}


def get_market_data_provider() -> MarketDataProvider:
    """Return the active market data provider instance."""
    return UnconfiguredMarketDataProvider()
