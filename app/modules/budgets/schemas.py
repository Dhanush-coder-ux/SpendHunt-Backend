"""Pydantic v2 schemas for Budgets and category spending allocations."""

from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

from app.core.constants import MONEY_QUANTIZE, SUPPORTED_CURRENCIES

BudgetTypeLiteral = Literal["monthly", "weekly", "custom"]
BudgetStatusLiteral = Literal["active", "paused", "archived"]


class BudgetAllocationCreate(BaseModel):
    """Category spending allocation within a Budget."""

    category_id: UUID
    allocated_amount: Decimal = Field(gt=Decimal("0.00"))

    @field_validator("allocated_amount")
    @classmethod
    def quantize_amount(cls, v: Decimal) -> Decimal:
        """Quantize allocation amount to 2 decimals."""
        q = v.quantize(MONEY_QUANTIZE)
        if q <= Decimal("0.00"):
            raise ValueError("Allocated amount must be positive.")
        return q


class BudgetAllocationUpdate(BaseModel):
    """Partial update for a category allocation."""

    allocated_amount: Decimal = Field(gt=Decimal("0.00"))

    @field_validator("allocated_amount")
    @classmethod
    def quantize_amount(cls, v: Decimal) -> Decimal:
        """Quantize allocation amount to 2 decimals."""
        q = v.quantize(MONEY_QUANTIZE)
        if q <= Decimal("0.00"):
            raise ValueError("Allocated amount must be positive.")
        return q


class BudgetAllocationResponse(BaseModel):
    """Computed allocation state against eligible posted expense transactions."""

    id: UUID
    budget_id: UUID
    category_id: UUID
    category_name: str
    allocated_amount: Decimal
    spent_amount: Decimal
    remaining_amount: Decimal
    spending_percentage: Decimal
    is_exceeded: bool


class BudgetCreate(BaseModel):
    """Request payload for creating a budget."""

    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=1000)
    total_amount: Decimal = Field(gt=Decimal("0.00"))
    currency: str = Field(default="INR", min_length=3, max_length=3)
    budget_type: BudgetTypeLiteral = "monthly"
    start_date: datetime
    end_date: datetime
    alert_threshold: Decimal = Field(default=Decimal("0.8000"), gt=Decimal("0"), le=Decimal("1"))
    categories: list[BudgetAllocationCreate] = Field(default_factory=list)

    @field_validator("name")
    @classmethod
    def clean_name(cls, v: str) -> str:
        """Trim whitespace and forbid blank names."""
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Budget name cannot be blank.")
        return cleaned

    @field_validator("currency")
    @classmethod
    def validate_currency(cls, v: str) -> str:
        """Normalize and validate ISO 4217 currency code."""
        code = v.strip().upper()
        if code not in SUPPORTED_CURRENCIES:
            raise ValueError(f"Unsupported currency '{code}'.")
        return code

    @field_validator("total_amount")
    @classmethod
    def quantize_total(cls, v: Decimal) -> Decimal:
        """Quantize total_amount to 2 decimals."""
        q = v.quantize(MONEY_QUANTIZE)
        if q <= Decimal("0.00"):
            raise ValueError("Total amount must be positive.")
        return q

    @model_validator(mode="after")
    def validate_dates(self) -> "BudgetCreate":
        """Ensure end_date is not earlier than start_date."""
        if self.end_date < self.start_date:
            raise ValueError("end_date must be on or after start_date.")
        return self


class BudgetUpdate(BaseModel):
    """Partial update payload for an existing budget."""

    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=1000)
    total_amount: Decimal | None = Field(default=None, gt=Decimal("0.00"))
    budget_type: BudgetTypeLiteral | None = None
    start_date: datetime | None = None
    end_date: datetime | None = None
    alert_threshold: Decimal | None = Field(default=None, gt=Decimal("0"), le=Decimal("1"))
    status: BudgetStatusLiteral | None = None

    @field_validator("name")
    @classmethod
    def clean_name(cls, v: str | None) -> str | None:
        """Trim whitespace and forbid blank names."""
        if v is None:
            return None
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Budget name cannot be blank.")
        return cleaned

    @field_validator("total_amount")
    @classmethod
    def quantize_total(cls, v: Decimal | None) -> Decimal | None:
        """Quantize total_amount to 2 decimals."""
        if v is None:
            return None
        q = v.quantize(MONEY_QUANTIZE)
        if q <= Decimal("0.00"):
            raise ValueError("Total amount must be positive.")
        return q


class BudgetResponse(BaseModel):
    """Budget DTO with SQL-computed actual transaction utilization."""

    id: UUID
    user_id: UUID
    name: str
    description: str | None = None
    total_amount: Decimal
    currency: str
    budget_type: BudgetTypeLiteral
    start_date: datetime
    end_date: datetime
    alert_threshold: Decimal
    status: BudgetStatusLiteral
    spent_amount: Decimal
    remaining_amount: Decimal
    spending_percentage: Decimal
    is_threshold_breached: bool
    is_exceeded: bool
    category_allocations: list[BudgetAllocationResponse]
    created_at: datetime
    updated_at: datetime


class BudgetAnalyticsResponse(BaseModel):
    """Detailed budget analytics comparing current window against previous window."""

    budget: BudgetResponse
    previous_period_start: datetime
    previous_period_end: datetime
    previous_period_spent: Decimal
    period_change_amount: Decimal
    period_change_percent: Decimal


class BudgetsOverviewResponse(BaseModel):
    """Deduplicated portfolio overview across active user budgets."""

    currency: str
    active_budgets_count: int
    total_budgeted_amount: Decimal
    deduplicated_total_spent: Decimal
    total_remaining_amount: Decimal
    overall_utilization_percent: Decimal
    threshold_breached_count: int
    exceeded_count: int
    budgets: list[BudgetResponse]
