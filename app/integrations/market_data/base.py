"""Abstract market data provider interface and quote models."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal


@dataclass(frozen=True, slots=True)
class MarketQuote:
    """Normalized market quote returned by an external pricing provider."""

    symbol: str
    price: Decimal
    currency: str
    as_of: datetime
    source: str
    exchange: str | None = None


class MarketDataProvider(ABC):
    """Contract for external market data providers (NSE/BSE/MFAPI/etc.)."""

    provider_name: str = "unconfigured"

    @property
    def is_configured(self) -> bool:
        """Whether this provider is backed by live configuration/credentials."""
        return False

    @abstractmethod
    async def fetch_quote(
        self,
        *,
        symbol: str,
        asset_type: str,
        currency: str,
    ) -> MarketQuote | None:
        """Fetch a single latest quote, or None if unavailable."""

    @abstractmethod
    async def fetch_quotes_batch(
        self,
        *,
        items: list[tuple[str, str, str]],
    ) -> dict[str, MarketQuote]:
        """Fetch latest quotes keyed by symbol for (symbol, asset_type, currency) tuples."""
