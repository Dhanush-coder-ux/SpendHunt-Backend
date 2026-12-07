"""Pydantic v2 schemas for Financial Health Score and historical snapshots."""

from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

HealthStatusLiteral = Literal["computed", "insufficient_data"]
HealthTierLiteral = Literal["strong", "good", "fair", "needs_attention", "insufficient_data"]


class HealthComponentSchema(BaseModel):
    """Single transparent financial health component score and explanation."""

    key: str
    name: str
    status: Literal["evaluated", "not_evaluated"]
    score: int | None = None
    weight: int
    raw_value: str | None = None
    benchmark: str
    explanation: str


class FinancialHealthMetricsSnapshot(BaseModel):
    """Underlying Decimal metrics used to compute the health score."""

    monthly_income: Decimal
    monthly_expenses: Decimal
    liquid_cash_balance: Decimal
    monthly_debt_emi: Decimal
    credit_card_outstanding: Decimal
    active_budgets_count: int
    budget_utilization_percent: Decimal
    total_posted_transactions: int


class FinancialHealthResponse(BaseModel):
    """Comprehensive financial health response with explicit disclaimer."""

    currency: str
    snapshot_month: str
    computed_at: datetime
    status: HealthStatusLiteral
    overall_score: int | None = None
    tier: HealthTierLiteral
    disclaimer: str
    missing_data_reasons: list[str] = Field(default_factory=list)
    components: list[HealthComponentSchema]
    metrics: FinancialHealthMetricsSnapshot
    strengths: list[str] = Field(default_factory=list)
    recommendations: list[str] = Field(default_factory=list)


class FinancialHealthHistoryItem(BaseModel):
    """Historical monthly snapshot of financial health score."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    currency: str
    snapshot_month: str
    overall_score: int | None = None
    status: HealthStatusLiteral
    tier: HealthTierLiteral
    computed_at: datetime


class FinancialHealthHistoryResponse(BaseModel):
    """Chronological financial health score history."""

    currency: str
    months: int
    disclaimer: str
    snapshots: list[FinancialHealthHistoryItem]
