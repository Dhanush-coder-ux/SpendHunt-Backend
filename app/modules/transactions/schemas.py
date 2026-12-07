"""Pydantic v2 schemas for transactions, transfers, filters, and statistics."""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.constants import MONEY_QUANTIZE, SUPPORTED_CURRENCIES

TransactionTypeLiteral = Literal["income", "expense", "transfer"]
TransactionStatusLiteral = Literal["posted", "reversed"]


class TransactionCreate(BaseModel):
    """Request payload for creating an income or expense transaction."""

    account_id: UUID
    transaction_type: Literal["income", "expense"]
    amount: Decimal = Field(gt=Decimal("0.00"))
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    description: str = Field(min_length=1, max_length=255)
    merchant: str | None = Field(default=None, max_length=150)
    category_id: UUID | None = None
    transaction_date: datetime = Field(default_factory=lambda: datetime.now(UTC))
    notes: str | None = Field(default=None, max_length=2000)
    reference_number: str | None = Field(default=None, max_length=100)

    @field_validator("amount")
    @classmethod
    def quantize_amount(cls, v: Decimal) -> Decimal:
        """Quantize amount to 2 decimal places."""
        q = v.quantize(MONEY_QUANTIZE)
        if q <= Decimal("0.00"):
            raise ValueError("Transaction amount must be positive.")
        return q

    @field_validator("currency")
    @classmethod
    def normalize_currency(cls, v: str | None) -> str | None:
        """Normalize and validate ISO currency if supplied."""
        if v is None:
            return None
        code = v.strip().upper()
        if code not in SUPPORTED_CURRENCIES:
            raise ValueError(f"Unsupported currency '{code}'.")
        return code

    @field_validator("description")
    @classmethod
    def clean_description(cls, v: str) -> str:
        """Trim whitespace and forbid blank descriptions."""
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Description cannot be blank.")
        return cleaned


class TransactionUpdate(BaseModel):
    """Update payload for posted non-transfer transactions."""

    amount: Decimal | None = Field(default=None, gt=Decimal("0.00"))
    category_id: UUID | None = None
    description: str | None = Field(default=None, min_length=1, max_length=255)
    merchant: str | None = Field(default=None, max_length=150)
    transaction_date: datetime | None = None
    notes: str | None = Field(default=None, max_length=2000)
    reference_number: str | None = Field(default=None, max_length=100)

    @field_validator("amount")
    @classmethod
    def quantize_amount(cls, v: Decimal | None) -> Decimal | None:
        """Quantize updated amount to 2 decimal places."""
        if v is None:
            return None
        q = v.quantize(MONEY_QUANTIZE)
        if q <= Decimal("0.00"):
            raise ValueError("Transaction amount must be positive.")
        return q

    @field_validator("description")
    @classmethod
    def clean_description(cls, v: str | None) -> str | None:
        """Trim whitespace and forbid blank descriptions."""
        if v is None:
            return None
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Description cannot be blank.")
        return cleaned


class TransferCreate(BaseModel):
    """Request payload for atomic transfer between two user-owned accounts."""

    source_account_id: UUID
    destination_account_id: UUID
    amount: Decimal = Field(gt=Decimal("0.00"))
    description: str = Field(default="Account Transfer", min_length=1, max_length=255)
    transaction_date: datetime = Field(default_factory=lambda: datetime.now(UTC))
    notes: str | None = Field(default=None, max_length=2000)
    reference_number: str | None = Field(default=None, max_length=100)

    @field_validator("amount")
    @classmethod
    def quantize_amount(cls, v: Decimal) -> Decimal:
        """Quantize transfer amount to 2 decimal places."""
        q = v.quantize(MONEY_QUANTIZE)
        if q <= Decimal("0.00"):
            raise ValueError("Transfer amount must be positive.")
        return q


class TransactionResponse(BaseModel):
    """Transaction DTO aligned with Flutter TransactionModel."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    account_id: UUID
    account_name: str | None = None
    destination_account_id: UUID | None = None
    destination_account_name: str | None = None
    transfer_id: UUID | None = None
    category_id: UUID | None = None
    category_name: str | None = None
    transaction_type: TransactionTypeLiteral
    amount: Decimal
    currency: str
    description: str
    merchant: str | None = None
    transaction_date: datetime
    notes: str | None = None
    reference_number: str | None = None
    status: TransactionStatusLiteral
    journal_entry_id: UUID | None = None
    created_at: datetime
    updated_at: datetime


class TransferResponse(BaseModel):
    """Transfer completion payload linking Transfer, Transaction, and JournalEntry."""

    transfer_id: UUID
    source_account_id: UUID
    destination_account_id: UUID
    amount: Decimal
    currency: str
    description: str
    status: Literal["completed", "reversed"]
    transaction_id: UUID
    journal_entry_id: UUID
    created_at: datetime


class TransactionSummaryResponse(BaseModel):
    """Aggregated income/expense/net cashflow totals excluding internal transfers."""

    currency: str
    total_income: Decimal
    total_expenses: Decimal
    net_cash_flow: Decimal
    total_transfers: Decimal
    income_count: int
    expense_count: int
    transfer_count: int


class CategoryStatItem(BaseModel):
    """Category breakdown item for transaction statistics."""

    category_id: UUID | None
    category_name: str
    transaction_type: Literal["income", "expense"]
    total_amount: Decimal
    transaction_count: int


class TransactionStatisticsResponse(BaseModel):
    """Detailed statistical breakdown of user transactions."""

    currency: str
    average_expense: Decimal
    largest_expense: Decimal
    average_income: Decimal
    largest_income: Decimal
    category_totals: list[CategoryStatItem]
