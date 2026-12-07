"""Pydantic v2 schemas for deterministic forecasting and scenario simulation."""

from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

ForecastMethodLiteral = Literal["simple_moving_average", "exponential_smoothing"]
ConfidenceLiteral = Literal["high", "medium", "low", "none"]
ForecastStatusLiteral = Literal["computed", "insufficient_data"]

FORECAST_DISCLAIMER = (
    "Statistical projection built from historical posted transactions and scheduled recurring "
    "obligations. Actual outcomes are uncertain and are not guaranteed."
)


class ForecastPoint(BaseModel):
    """Single historical actual or projected future monthly point."""

    month: str
    data_type: Literal["actual", "forecasted"]
    income: Decimal
    expenses: Decimal
    net_cash_flow: Decimal
    expected_savings: Decimal
    recurring_obligations: Decimal
    expense_lower_bound: Decimal | None = None
    expense_upper_bound: Decimal | None = None


class FinancialForecastResponse(BaseModel):
    """Comprehensive deterministic forecast across income, expenses, savings, and obligations."""

    currency: str
    method: ForecastMethodLiteral
    status: ForecastStatusLiteral
    confidence: ConfidenceLiteral
    observations_months: int
    months_ahead: int
    projected_monthly_income: Decimal
    projected_monthly_expenses: Decimal
    projected_monthly_savings: Decimal
    upcoming_recurring_obligations_monthly: Decimal
    series: list[ForecastPoint]
    assumptions: list[str]
    disclaimer: str = FORECAST_DISCLAIMER


class CategoryExpenseForecastItem(BaseModel):
    """Projected monthly spending run-rate for an expense category."""

    category_id: UUID | None
    category_name: str
    projected_monthly_spend: Decimal
    trailing_average_spend: Decimal


class ExpenseForecastResponse(BaseModel):
    """Focused expense forecast with category breakdown and uncertainty bounds."""

    currency: str
    method: ForecastMethodLiteral
    status: ForecastStatusLiteral
    confidence: ConfidenceLiteral
    observations_months: int
    projected_monthly_expenses: Decimal
    expense_lower_bound: Decimal
    expense_upper_bound: Decimal
    scheduled_obligations_monthly: Decimal
    category_forecasts: list[CategoryExpenseForecastItem]
    series: list[ForecastPoint]
    assumptions: list[str]
    disclaimer: str = FORECAST_DISCLAIMER


class SavingsGoalForecastItem(BaseModel):
    """Forecasted completion projection for an active savings goal."""

    goal_id: UUID
    name: str
    target_amount: Decimal
    current_amount: Decimal
    remaining_amount: Decimal
    target_date: datetime
    projected_monthly_surplus_available: Decimal
    estimated_months_to_complete: int | None = None
    projected_completion_date: datetime | None = None
    on_track_for_target_date: bool | None = None
    data_type: Literal["estimated"] = "estimated"


class SavingsForecastResponse(BaseModel):
    """Savings trajectory and per-goal completion projection."""

    currency: str
    status: ForecastStatusLiteral
    confidence: ConfidenceLiteral
    projected_monthly_savings_capacity: Decimal
    goals: list[SavingsGoalForecastItem]
    assumptions: list[str]
    disclaimer: str = FORECAST_DISCLAIMER


class ScenarioCategoryAdjustment(BaseModel):
    """Optional percentage cut or boost for a specific category name/ID."""

    category_name: str = Field(..., min_length=1, max_length=100)
    reduction_percent: Decimal = Field(..., ge=Decimal("0"), le=Decimal("100"))


class ScenarioSimulationRequest(BaseModel):
    """Inputs for what-if cash flow & savings scenario simulation."""

    currency: str = Field(default="INR", min_length=3, max_length=3)
    months_ahead: int = Field(default=6, ge=1, le=24)
    method: ForecastMethodLiteral = "exponential_smoothing"
    expense_reduction_percent: Decimal = Field(
        default=Decimal("0.00"), ge=Decimal("0"), le=Decimal("90")
    )
    extra_monthly_income: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    extra_monthly_debt_payment: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    category_cuts: list[ScenarioCategoryAdjustment] = Field(default_factory=list)


class ScenarioSimulationResponse(BaseModel):
    """Comparison of baseline projection vs simulated financial scenario."""

    currency: str
    months_ahead: int
    baseline_monthly_income: Decimal
    baseline_monthly_expenses: Decimal
    baseline_monthly_savings: Decimal
    simulated_monthly_income: Decimal
    simulated_monthly_expenses: Decimal
    simulated_monthly_savings: Decimal
    monthly_savings_gain: Decimal
    cumulative_savings_over_horizon: Decimal
    baseline_cumulative_savings: Decimal
    assumptions: list[str]
    disclaimer: str = FORECAST_DISCLAIMER
