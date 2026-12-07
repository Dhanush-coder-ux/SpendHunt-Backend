"""Pydantic v2 schemas for SavingsGoal, GoalContribution, and progress projections."""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.constants import MONEY_QUANTIZE, SUPPORTED_CURRENCIES

GoalStatusLiteral = Literal["active", "completed", "paused", "archived"]
ContributionTypeLiteral = Literal["deposit", "withdrawal", "adjustment"]


class SavingsGoalCreate(BaseModel):
    """Request payload for creating a savings goal."""

    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=1000)
    target_amount: Decimal = Field(gt=Decimal("0.00"))
    current_amount: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    currency: str = Field(default="INR", min_length=3, max_length=3)
    target_date: datetime
    category: str = Field(default="General", min_length=1, max_length=64)
    icon_name: str = Field(default="piggyBank", min_length=1, max_length=64)

    @field_validator("name")
    @classmethod
    def clean_name(cls, v: str) -> str:
        """Trim whitespace and forbid blank names."""
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Goal name cannot be blank.")
        return cleaned

    @field_validator("currency")
    @classmethod
    def validate_currency(cls, v: str) -> str:
        """Normalize and validate ISO 4217 currency code."""
        code = v.strip().upper()
        if code not in SUPPORTED_CURRENCIES:
            raise ValueError(f"Unsupported currency '{code}'.")
        return code

    @field_validator("target_amount", "current_amount")
    @classmethod
    def quantize_money_fields(cls, v: Decimal) -> Decimal:
        """Quantize amounts to 2 decimal places."""
        return v.quantize(MONEY_QUANTIZE)


class SavingsGoalUpdate(BaseModel):
    """Partial update payload for a SavingsGoal."""

    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=1000)
    target_amount: Decimal | None = Field(default=None, gt=Decimal("0.00"))
    target_date: datetime | None = None
    category: str | None = Field(default=None, min_length=1, max_length=64)
    icon_name: str | None = Field(default=None, min_length=1, max_length=64)
    status: GoalStatusLiteral | None = None

    @field_validator("name")
    @classmethod
    def clean_name(cls, v: str | None) -> str | None:
        """Trim whitespace and forbid blank names."""
        if v is None:
            return None
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Goal name cannot be blank.")
        return cleaned

    @field_validator("target_amount")
    @classmethod
    def quantize_target(cls, v: Decimal | None) -> Decimal | None:
        """Quantize target amount to 2 decimal places."""
        return v.quantize(MONEY_QUANTIZE) if v is not None else None


class GoalContributionCreate(BaseModel):
    """Request to record a commitment contribution or optionally transfer real funds."""

    amount: Decimal = Field(gt=Decimal("0.00"))
    contribution_type: ContributionTypeLiteral = "deposit"
    notes: str | None = Field(default=None, max_length=1000)
    contribution_date: datetime = Field(default_factory=lambda: datetime.now(UTC))

    # Explicit opt-in for executing a real financial core transfer alongside goal tracking
    execute_account_transfer: bool = False
    source_account_id: UUID | None = None
    destination_account_id: UUID | None = None

    @field_validator("amount")
    @classmethod
    def quantize_amount(cls, v: Decimal) -> Decimal:
        """Quantize contribution amount to 2 decimal places."""
        q = v.quantize(MONEY_QUANTIZE)
        if q <= Decimal("0.00"):
            raise ValueError("Contribution amount must be positive.")
        return q

    @model_validator(mode="after")
    def validate_transfer_fields(self) -> "GoalContributionCreate":
        """Require both accounts when execute_account_transfer=True."""
        if self.execute_account_transfer:
            if self.contribution_type == "adjustment":
                raise ValueError("Real account transfer is only supported for deposit/withdrawal.")
            if self.source_account_id is None or self.destination_account_id is None:
                raise ValueError(
                    "source_account_id and destination_account_id are required "
                    "when execute_account_transfer is True."
                )
            if self.source_account_id == self.destination_account_id:
                raise ValueError("source_account_id and destination_account_id must differ.")
        return self


class GoalContributionResponse(BaseModel):
    """GoalContribution output DTO."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    goal_id: UUID
    user_id: UUID
    amount: Decimal
    contribution_type: ContributionTypeLiteral
    transaction_id: UUID | None = None
    notes: str | None = None
    contribution_date: datetime
    created_at: datetime


class SavingsGoalResponse(BaseModel):
    """SavingsGoal DTO aligned with Flutter SavingsGoal model."""

    id: UUID
    user_id: UUID
    name: str
    description: str | None = None
    target_amount: Decimal
    current_amount: Decimal
    remaining_amount: Decimal
    progress_percentage: Decimal
    estimated_monthly_contribution: Decimal
    estimated_completion_date: datetime | None = None
    is_completed: bool
    currency: str
    target_date: datetime
    category: str
    icon_name: str
    status: GoalStatusLiteral
    created_at: datetime
    updated_at: datetime


class GoalProgressResponse(BaseModel):
    """Detailed progress and projection analytics for a savings goal."""

    goal_id: UUID
    name: str
    currency: str
    target_amount: Decimal
    current_amount: Decimal
    remaining_amount: Decimal
    progress_percentage: Decimal
    days_remaining: int
    months_remaining: Decimal
    required_monthly_contribution: Decimal
    average_monthly_pace: Decimal
    estimated_completion_date: datetime | None = None
    is_completed: bool


class SavingsOverviewResponse(BaseModel):
    """Portfolio-wide savings goals summary."""

    currency: str
    total_goals: int
    active_goals: int
    completed_goals: int
    total_target_amount: Decimal
    total_saved_amount: Decimal
    total_remaining_amount: Decimal
    overall_progress_percentage: Decimal
    goals: list[SavingsGoalResponse]
