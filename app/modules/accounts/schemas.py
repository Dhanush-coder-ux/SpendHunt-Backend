"""Pydantic v2 schemas for FinancialAccount and Balance reconciliation."""

from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.constants import SUPPORTED_CURRENCIES

AccountTypeLiteral = Literal["cash", "savings", "current", "credit_card", "digital_wallet"]
AccountStatusLiteral = Literal["active", "archived", "closed"]


class AccountCreate(BaseModel):
    """Request payload for creating a financial account."""

    name: str = Field(min_length=1, max_length=120)
    account_type: AccountTypeLiteral
    currency: str = Field(default="INR", min_length=3, max_length=3)
    opening_balance: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    account_number_last_four: str | None = Field(default=None, max_length=10)
    institution: str | None = Field(default=None, max_length=120)
    description: str | None = Field(default=None, max_length=1000)

    @field_validator("name")
    @classmethod
    def clean_name(cls, v: str) -> str:
        """Trim whitespace and forbid blank names."""
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Account name cannot be blank.")
        return cleaned

    @field_validator("currency")
    @classmethod
    def validate_currency(cls, v: str) -> str:
        """Normalize and validate ISO 4217 currency code."""
        code = v.strip().upper()
        if code not in SUPPORTED_CURRENCIES:
            raise ValueError(f"Unsupported currency '{code}'.")
        return code

    @field_validator("opening_balance")
    @classmethod
    def quantize_opening_balance(cls, v: Decimal) -> Decimal:
        """Quantize monetary input to 2 decimal places."""
        return v.quantize(Decimal("0.01"))


class AccountUpdate(BaseModel):
    """Partial update payload for account metadata or status (active/archived/closed)."""

    name: str | None = Field(default=None, min_length=1, max_length=120)
    status: AccountStatusLiteral | None = None
    account_number_last_four: str | None = Field(default=None, max_length=10)
    institution: str | None = Field(default=None, max_length=120)
    description: str | None = Field(default=None, max_length=1000)

    @field_validator("name")
    @classmethod
    def clean_name(cls, v: str | None) -> str | None:
        """Trim whitespace and forbid blank names."""
        if v is None:
            return None
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Account name cannot be blank.")
        return cleaned


class AccountResponse(BaseModel):
    """Financial account output aligned with Flutter Account model."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    name: str
    account_type: AccountTypeLiteral
    currency: str
    opening_balance: Decimal
    current_balance: Decimal
    outstanding_liability: Decimal
    is_liability: bool
    status: AccountStatusLiteral
    account_number_last_four: str | None = None
    institution: str | None = None
    description: str | None = None
    created_at: datetime
    updated_at: datetime


class AccountBalanceResponse(BaseModel):
    """Authoritative balance and double-entry ledger reconciliation report."""

    account_id: UUID
    account_type: AccountTypeLiteral
    currency: str
    current_balance: Decimal
    outstanding_liability: Decimal
    ledger_balance: Decimal
    is_reconciled: bool
    discrepancy: Decimal
    as_of: datetime
