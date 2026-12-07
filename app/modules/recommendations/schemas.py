"""Pydantic v2 schemas for M8 intelligence, recommendations, feedback, simulations & plans."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.constants import MONEY_QUANTIZE, SUPPORTED_CURRENCIES

RecommendationCategoryLiteral = Literal[
    "spending_optimization",
    "budget_optimization",
    "savings_improvement",
    "emergency_fund_planning",
    "debt_reduction",
    "savings_goal_optimization",
    "subscription_optimization",
    "cash_flow_management",
    "financial_health_improvement",
    "financial_risk_warnings",
]
RecommendationPriorityLiteral = Literal["critical", "high", "medium", "low"]
RecommendationStatusLiteral = Literal[
    "generated",
    "active",
    "viewed",
    "accepted",
    "rejected",
    "dismissed",
    "completed",
    "expired",
]
FeedbackTypeLiteral = Literal[
    "accepted", "rejected", "dismissed", "helpful", "not_helpful", "completed"
]
ExplanationStyleLiteral = Literal["concise", "detailed", "action_first"]
GenerationFrequencyLiteral = Literal["daily", "weekly", "manual"]
ScenarioTypeLiteral = Literal[
    "income_increase",
    "income_decrease",
    "expense_increase",
    "expense_decrease",
    "additional_savings",
    "additional_debt_repayment",
    "major_purchase_affordability",
    "goal_contribution_change",
    "emergency_fund_contribution_change",
]
ActionPlanStatusLiteral = Literal["active", "completed", "archived"]
ActionItemStatusLiteral = Literal["pending", "in_progress", "completed", "skipped"]


def _q_money(v: Decimal | None) -> Decimal | None:
    return v.quantize(MONEY_QUANTIZE) if v is not None else None


# ------------------------------------------------------------------
# Deterministic Financial Intelligence Snapshots
# ------------------------------------------------------------------


class SpendingBehaviorSummary(BaseModel):
    """Deterministic spending burn rates, trends, and explained anomalies."""

    currency: str
    daily_average_spend: Decimal
    weekly_average_spend: Decimal
    monthly_total_spend: Decimal
    monthly_income: Decimal
    expense_to_income_ratio: Decimal
    mom_spend_delta_percent: Decimal | None = None
    recurring_obligations_monthly: Decimal
    top_categories: list[dict[str, Any]] = Field(default_factory=list)
    unusual_categories: list[dict[str, Any]] = Field(default_factory=list)
    data_months_observed: int = 0
    minimum_data_met: bool = False


class SavingsOptimizationSummary(BaseModel):
    """Deterministic savings capacity and feasible optimization headroom."""

    currency: str
    monthly_income: Decimal
    monthly_expenses: Decimal
    current_monthly_savings: Decimal
    current_savings_rate_percent: Decimal
    target_savings_rate_percent: Decimal
    monthly_savings_gap: Decimal
    max_feasible_monthly_savings: Decimal
    potential_expense_reductions: list[dict[str, Any]] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class EmergencyFundSummary(BaseModel):
    """Emergency reserve analysis strictly separating liquid cash from volatile assets."""

    currency: str
    target_months: int
    liquid_emergency_balance: Decimal
    investment_holdings_excluded: Decimal
    monthly_essential_expenses: Decimal
    required_emergency_fund: Decimal
    shortfall_amount: Decimal
    coverage_percentage: Decimal
    months_covered: Decimal
    recommended_monthly_contribution: Decimal
    estimated_months_to_target: int | None = None
    estimated_completion_date: date | None = None
    notes: list[str] = Field(default_factory=list)


class DebtStrategySummary(BaseModel):
    """Debt burden, DTI, and Avalanche vs Snowball simulations without auto-mutations."""

    currency: str
    active_loans_count: int
    total_outstanding_principal: Decimal
    credit_card_liabilities: Decimal
    total_monthly_emi: Decimal
    debt_to_income_percent: Decimal
    loans_snapshot: list[dict[str, Any]] = Field(default_factory=list)
    avalanche_comparison: dict[str, Any] = Field(default_factory=dict)
    snowball_comparison: dict[str, Any] = Field(default_factory=dict)
    refinancing_assessment: str


class GoalTrajectoryItem(BaseModel):
    """Deterministic goal projection across realistic, optimistic & conservative paces."""

    goal_id: UUID
    name: str
    current_amount: Decimal
    target_amount: Decimal
    remaining_amount: Decimal
    target_date: date
    required_monthly_contribution: Decimal
    current_pace_monthly: Decimal
    status_label: Literal["completed", "on_track", "behind_pace", "insufficient_surplus"]
    realistic_months: int | None = None
    optimistic_months: int | None = None
    conservative_months: int | None = None
    realistic_completion_date: date | None = None
    optimistic_completion_date: date | None = None
    conservative_completion_date: date | None = None


class FinancialIntelligenceBundle(BaseModel):
    """Unified deterministic intelligence snapshot powering M8 recommendations & agents."""

    currency: str
    health_score: int | None = None
    health_tier: str = "insufficient_data"
    spending: SpendingBehaviorSummary
    savings: SavingsOptimizationSummary
    emergency_fund: EmergencyFundSummary
    debt: DebtStrategySummary
    goals: list[GoalTrajectoryItem] = Field(default_factory=list)
    snapshot_id: UUID | None = None
    data_quality_score: Decimal = Decimal("0.0000")


# ------------------------------------------------------------------
# Recommendations, Feedback & Preferences
# ------------------------------------------------------------------


class RecommendationResponse(BaseModel):
    """Serialized personalized financial recommendation with explanation & evidence."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    category: RecommendationCategoryLiteral
    dedupe_key: str
    currency: str
    title: str
    description: str
    recommendation_payload: dict[str, Any] = Field(default_factory=dict)
    priority: RecommendationPriorityLiteral
    priority_score: Decimal
    priority_explanation: str
    confidence_score: Decimal
    estimated_monthly_impact: Decimal
    estimated_annual_impact: Decimal
    evidence_metadata: dict[str, Any] = Field(default_factory=dict)
    source_snapshot_id: UUID | None = None
    status: RecommendationStatusLiteral
    generated_at: datetime
    expires_at: datetime
    viewed_at: datetime | None = None
    accepted_at: datetime | None = None
    dismissed_at: datetime | None = None
    completed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class RecommendationOverviewResponse(BaseModel):
    """High-level summary of active recommendations, impact, and key intelligence metrics."""

    currency: str
    active_count: int
    critical_count: int
    high_count: int
    total_estimated_monthly_impact: Decimal
    total_estimated_annual_impact: Decimal
    top_priority_recommendation: RecommendationResponse | None = None
    intelligence_summary: FinancialIntelligenceBundle


class RecommendationGenerateRequest(BaseModel):
    """Request to compute fresh recommendations cleanly (respecting dedupe & cooldowns)."""

    currency: str = Field(default="INR", min_length=3, max_length=3)
    force_refresh: bool = False
    max_results: int | None = Field(default=None, ge=1, le=20)

    @field_validator("currency")
    @classmethod
    def check_currency(cls, v: str) -> str:
        code = v.strip().upper()
        if code not in SUPPORTED_CURRENCIES:
            raise ValueError(f"Unsupported currency '{code}'.")
        return code


class RecommendationFeedbackCreate(BaseModel):
    """Submit user feedback on a recommendation."""

    feedback_type: FeedbackTypeLiteral
    reason: str | None = Field(default=None, max_length=1000)
    feedback_metadata: dict[str, Any] = Field(default_factory=dict)


class RecommendationFeedbackResponse(BaseModel):
    """Persisted recommendation feedback record."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    recommendation_id: UUID
    feedback_type: FeedbackTypeLiteral
    reason: str | None = None
    feedback_metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class RecommendationAcceptRequest(BaseModel):
    """Accept a recommendation and optionally generate a multi-step Action Plan."""

    create_action_plan: bool = True
    target_period: str = Field(default="monthly", max_length=64)
    reason: str | None = Field(default=None, max_length=500)


class RecommendationDismissRequest(BaseModel):
    """Dismiss or reject a recommendation with optional reason."""

    status: Literal["dismissed", "rejected"] = "dismissed"
    reason: str | None = Field(default=None, max_length=500)


class RecommendationPreferenceResponse(BaseModel):
    """User recommendation personalization & governance settings."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    disabled_categories: list[RecommendationCategoryLiteral] = Field(default_factory=list)
    category_weights: dict[str, float] = Field(default_factory=dict)
    preferred_explanation_style: ExplanationStyleLiteral
    emergency_fund_target_months: int
    target_savings_rate_percent: Decimal
    max_active_recommendations: int
    generation_frequency: GenerationFrequencyLiteral
    cooldown_days: int
    created_at: datetime
    updated_at: datetime


class RecommendationPreferenceUpdate(BaseModel):
    """Update user preferences for recommendation categories, targets, and frequency."""

    disabled_categories: list[RecommendationCategoryLiteral] | None = None
    preferred_explanation_style: ExplanationStyleLiteral | None = None
    emergency_fund_target_months: Literal[3, 6, 9, 12] | None = None
    target_savings_rate_percent: Decimal | None = Field(
        default=None, ge=Decimal("1.00"), le=Decimal("80.00")
    )
    max_active_recommendations: int | None = Field(default=None, ge=1, le=20)
    generation_frequency: GenerationFrequencyLiteral | None = None
    cooldown_days: int | None = Field(default=None, ge=0, le=90)


# ------------------------------------------------------------------
# What-If Financial Simulations
# ------------------------------------------------------------------


class FinancialScenarioCreateRequest(BaseModel):
    """Request to run and persist a deterministic what-if financial simulation."""

    scenario_name: str = Field(..., min_length=2, max_length=160)
    scenario_type: ScenarioTypeLiteral
    currency: str = Field(default="INR", min_length=3, max_length=3)
    months_ahead: int = Field(default=12, ge=1, le=120)
    amount_delta: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    purchase_price: Decimal | None = Field(default=None, gt=Decimal("0.00"))
    down_payment: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    loan_tenure_months: int = Field(default=12, ge=1, le=240)
    annual_interest_rate: Decimal = Field(
        default=Decimal("10.00"), ge=Decimal("0.00"), le=Decimal("60.00")
    )
    assumed_annual_return_percent: Decimal | None = Field(
        default=None, ge=Decimal("0.00"), le=Decimal("30.00")
    )
    target_goal_id: UUID | None = None

    @field_validator("currency")
    @classmethod
    def check_currency(cls, v: str) -> str:
        code = v.strip().upper()
        if code not in SUPPORTED_CURRENCIES:
            raise ValueError(f"Unsupported currency '{code}'.")
        return code

    @field_validator("amount_delta", "purchase_price", "down_payment")
    @classmethod
    def quantize_money(cls, v: Decimal | None) -> Decimal | None:
        return _q_money(v)


class FinancialScenarioResponse(BaseModel):
    """Persisted what-if simulation scenario with full deterministic outputs."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    scenario_name: str
    scenario_type: ScenarioTypeLiteral
    currency: str
    months_ahead: int
    input_parameters: dict[str, Any]
    calculated_results: dict[str, Any]
    baseline_snapshot_id: UUID | None = None
    created_at: datetime
    updated_at: datetime


# ------------------------------------------------------------------
# Action Plans & Checklist Items
# ------------------------------------------------------------------


class ActionItemCreateRequest(BaseModel):
    """Add a trackable checklist item to an action plan."""

    title: str = Field(..., min_length=2, max_length=200)
    description: str = Field(default="", max_length=2000)
    target_date: date | None = None
    sort_order: int = Field(default=0, ge=0, le=1000)
    recommendation_id: UUID | None = None


class ActionItemUpdateRequest(BaseModel):
    """Update item title, description, due date, or completion status."""

    title: str | None = Field(default=None, min_length=2, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    target_date: date | None = None
    status: ActionItemStatusLiteral | None = None
    completion_metadata: dict[str, Any] | None = None


class ActionItemResponse(BaseModel):
    """Serialized action plan checklist item."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    action_plan_id: UUID
    recommendation_id: UUID | None = None
    title: str
    description: str
    target_date: date | None = None
    sort_order: int
    status: ActionItemStatusLiteral
    completion_metadata: dict[str, Any] = Field(default_factory=dict)
    completed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class ActionPlanCreateRequest(BaseModel):
    """Create a multi-step FinancialActionPlan optionally from a recommendation."""

    title: str = Field(..., min_length=2, max_length=200)
    description: str = Field(default="", max_length=2000)
    target_period: str = Field(default="monthly", max_length=64)
    recommendation_id: UUID | None = None
    items: list[ActionItemCreateRequest] = Field(default_factory=list)


class ActionPlanUpdateRequest(BaseModel):
    """Update an action plan title, description, period, or status."""

    title: str | None = Field(default=None, min_length=2, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    target_period: str | None = Field(default=None, max_length=64)
    status: ActionPlanStatusLiteral | None = None


class ActionPlanResponse(BaseModel):
    """Serialized financial action plan with nested checklist items."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    recommendation_id: UUID | None = None
    title: str
    description: str
    target_period: str
    status: ActionPlanStatusLiteral
    progress_percentage: Decimal
    items: list[ActionItemResponse] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime
