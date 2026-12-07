"""Pydantic v2 request and response schemas for investments."""

from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.constants import SUPPORTED_CURRENCIES

AssetTypeLiteral = Literal[
    "stocks",
    "mutual_funds",
    "sip",
    "gold",
    "fixed_deposit",
    "bonds",
    "other",
]
InvestmentStatusLiteral = Literal["active", "archived"]
InvestmentTxTypeLiteral = Literal["buy", "sell", "sip", "dividend", "split", "adjustment"]
ValuationSourceLiteral = Literal["user_provided", "market_provider", "initial"]


def _normalize_currency(value: str) -> str:
    code = value.strip().upper()
    if code not in SUPPORTED_CURRENCIES:
        raise ValueError(f"Unsupported currency code '{code}'")
    return code


class InvestmentCreate(BaseModel):
    """Payload for creating a new tracked investment holding."""

    name: str = Field(..., min_length=1, max_length=150)
    asset_type: AssetTypeLiteral
    symbol: str | None = Field(default=None, max_length=32)
    quantity: Decimal = Field(..., gt=Decimal("0"))
    average_purchase_price: Decimal = Field(..., ge=Decimal("0"))
    current_unit_price: Decimal | None = Field(default=None, ge=Decimal("0"))
    currency: str = Field(default="INR", min_length=3, max_length=3)
    purchase_date: datetime
    notes: str | None = Field(default=None, max_length=2000)

    @field_validator("currency")
    @classmethod
    def validate_currency(cls, value: str) -> str:
        return _normalize_currency(value)

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Investment name must not be blank")
        return stripped

    @field_validator("symbol")
    @classmethod
    def strip_symbol(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().upper()
        return cleaned or None


class InvestmentUpdate(BaseModel):
    """Payload for updating investment metadata or manual current value."""

    name: str | None = Field(default=None, min_length=1, max_length=150)
    symbol: str | None = Field(default=None, max_length=32)
    notes: str | None = Field(default=None, max_length=2000)
    status: InvestmentStatusLiteral | None = None

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("Investment name must not be blank")
        return stripped

    @field_validator("symbol")
    @classmethod
    def strip_symbol(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().upper()
        return cleaned or None


class InvestmentTransactionCreate(BaseModel):
    """Payload for recording a buy, sell, SIP, dividend, or adjustment event."""

    transaction_type: InvestmentTxTypeLiteral
    quantity: Decimal = Field(..., ge=Decimal("0"))
    unit_price: Decimal = Field(..., ge=Decimal("0"))
    amount: Decimal | None = Field(default=None, ge=Decimal("0"))
    transaction_date: datetime
    notes: str | None = Field(default=None, max_length=1000)


class InvestmentValuationCreate(BaseModel):
    """Payload for appending a manual or provider-sourced valuation snapshot."""

    unit_price: Decimal | None = Field(default=None, ge=Decimal("0"))
    total_value: Decimal | None = Field(default=None, ge=Decimal("0"))
    valuation_date: datetime | None = None
    source: Literal["user_provided", "market_provider"] = "user_provided"


class InvestmentTransactionResponse(BaseModel):
    """Serialized investment transaction entry."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    investment_id: UUID
    transaction_type: InvestmentTxTypeLiteral
    quantity: Decimal
    unit_price: Decimal
    amount: Decimal
    realized_pnl: Decimal | None = None
    transaction_date: datetime
    notes: str | None = None
    created_at: datetime


class InvestmentValuationResponse(BaseModel):
    """Serialized historical valuation entry."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    investment_id: UUID
    valuation_date: datetime
    quantity: Decimal
    unit_price: Decimal
    total_value: Decimal
    source: ValuationSourceLiteral
    created_at: datetime


class InvestmentResponse(BaseModel):
    """Serialized investment holding with computed P&L metrics."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    name: str
    asset_type: AssetTypeLiteral
    symbol: str | None = None
    quantity: Decimal
    average_purchase_price: Decimal
    invested_amount: Decimal
    current_value: Decimal
    current_unit_price: Decimal
    unrealized_pnl: Decimal
    unrealized_pnl_pct: Decimal
    realized_pnl: Decimal
    total_pnl: Decimal
    currency: str
    purchase_date: datetime
    notes: str | None = None
    status: InvestmentStatusLiteral
    created_at: datetime
    updated_at: datetime


class InvestmentDetailResponse(InvestmentResponse):
    """Detailed investment response including recent transactions and valuations."""

    transactions: list[InvestmentTransactionResponse] = Field(default_factory=list)
    valuations: list[InvestmentValuationResponse] = Field(default_factory=list)


class PortfolioCurrencyBreakdown(BaseModel):
    """Currency-scoped portfolio totals."""

    currency: str
    holdings_count: int
    total_invested: Decimal
    total_current_value: Decimal
    total_unrealized_pnl: Decimal
    total_realized_pnl: Decimal
    total_pnl: Decimal
    return_percentage: Decimal


class PortfolioSummaryResponse(BaseModel):
    """Portfolio-wide summary metrics filtered by currency."""

    currency: str
    holdings_count: int
    total_invested: Decimal
    total_current_value: Decimal
    total_unrealized_pnl: Decimal
    total_realized_pnl: Decimal
    total_pnl: Decimal
    return_percentage: Decimal
    currency_breakdown: list[PortfolioCurrencyBreakdown] = Field(default_factory=list)


class AssetAllocationItem(BaseModel):
    """Allocation slice grouped by asset type."""

    asset_type: AssetTypeLiteral
    holdings_count: int
    invested_amount: Decimal
    current_value: Decimal
    unrealized_pnl: Decimal
    percentage_share: Decimal


class PortfolioAllocationResponse(BaseModel):
    """Asset-type breakdown for active holdings."""

    currency: str
    total_current_value: Decimal
    allocations: list[AssetAllocationItem]


class PortfolioPerformancePoint(BaseModel):
    """Point-in-time portfolio valuation snapshot."""

    valuation_date: datetime
    total_value: Decimal
    invested_amount: Decimal
    unrealized_pnl: Decimal


class PortfolioPerformanceResponse(BaseModel):
    """Portfolio valuation trajectory built from recorded snapshots."""

    currency: str
    points: list[PortfolioPerformancePoint]
