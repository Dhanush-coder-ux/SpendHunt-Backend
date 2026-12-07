"""Pydantic v2 request and response schemas for subscriptions and recurring payments."""

from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.constants import SUPPORTED_CURRENCIES

BillingCycleLiteral = Literal["daily", "weekly", "monthly", "quarterly", "yearly", "custom"]
SubscriptionStatusLiteral = Literal["active", "paused", "cancelled"]
RecurringStatusLiteral = Literal["pending", "reminded", "completed", "skipped"]


def _normalize_currency(value: str) -> str:
    code = value.strip().upper()
    if code not in SUPPORTED_CURRENCIES:
        raise ValueError(f"Unsupported currency code '{code}'")
    return code


class SubscriptionCreate(BaseModel):
    """Payload to create a recurring subscription schedule."""

    name: str = Field(..., min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    amount: Decimal = Field(..., gt=Decimal("0"))
    currency: str = Field(default="INR", min_length=3, max_length=3)
    billing_cycle: BillingCycleLiteral
    billing_interval: int = Field(default=1, ge=1, le=3650)
    start_date: datetime
    next_billing_date: datetime | None = None
    end_date: datetime | None = None
    category_id: UUID | None = None
    account_id: UUID | None = None
    reminder_enabled: bool = True

    @field_validator("currency")
    @classmethod
    def validate_currency(cls, value: str) -> str:
        return _normalize_currency(value)

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Subscription name must not be blank")
        return stripped

    @model_validator(mode="after")
    def validate_dates(self) -> "SubscriptionCreate":
        if self.end_date is not None and self.end_date <= self.start_date:
            raise ValueError("end_date must be after start_date")
        if self.next_billing_date is not None and self.next_billing_date < self.start_date:
            raise ValueError("next_billing_date must not precede start_date")
        return self


class SubscriptionUpdate(BaseModel):
    """Payload to update subscription metadata, amount, cycle, or reminder toggle."""

    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    amount: Decimal | None = Field(default=None, gt=Decimal("0"))
    billing_cycle: BillingCycleLiteral | None = None
    billing_interval: int | None = Field(default=None, ge=1, le=3650)
    next_billing_date: datetime | None = None
    end_date: datetime | None = None
    category_id: UUID | None = None
    account_id: UUID | None = None
    reminder_enabled: bool | None = None
    status: SubscriptionStatusLiteral | None = None

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("Subscription name must not be blank")
        return stripped


class RecurringPaymentResponse(BaseModel):
    """Serialized recurring payment occurrence record."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    subscription_id: UUID | None = None
    name: str
    amount: Decimal
    currency: str
    recurrence_rule: str
    next_occurrence: datetime
    last_occurrence: datetime | None = None
    status: RecurringStatusLiteral
    transaction_id: UUID | None = None
    created_at: datetime


class SubscriptionResponse(BaseModel):
    """Serialized subscription with normalized monthly & yearly cost metrics."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    name: str
    description: str | None = None
    amount: Decimal
    currency: str
    billing_cycle: BillingCycleLiteral
    billing_interval: int
    start_date: datetime
    next_billing_date: datetime
    end_date: datetime | None = None
    category_id: UUID | None = None
    account_id: UUID | None = None
    status: SubscriptionStatusLiteral
    reminder_enabled: bool
    monthly_equivalent: Decimal
    yearly_equivalent: Decimal
    days_until_renewal: int
    created_at: datetime
    updated_at: datetime


class SubscriptionDetailResponse(SubscriptionResponse):
    """Subscription response including persisted occurrence records."""

    occurrences: list[RecurringPaymentResponse] = Field(default_factory=list)


class UpcomingRenewalItem(BaseModel):
    """Upcoming renewal event projection."""

    subscription_id: UUID
    name: str
    amount: Decimal
    currency: str
    billing_cycle: BillingCycleLiteral
    due_date: datetime
    days_until_due: int
    reminder_enabled: bool


class UpcomingRenewalsResponse(BaseModel):
    """Upcoming subscription renewals within a forecast window."""

    currency: str
    days_ahead: int
    total_due_amount: Decimal
    renewals: list[UpcomingRenewalItem]


class SubscriptionsOverviewResponse(BaseModel):
    """Normalized subscription spending summary across active/paused/cancelled items."""

    currency: str
    active_count: int
    paused_count: int
    cancelled_count: int
    monthly_recurring_total: Decimal
    yearly_recurring_total: Decimal
    upcoming_7d_total: Decimal
    upcoming_30d_total: Decimal
