"""SQLAlchemy 2.x ORM models for M8 Recommendations, Feedback, Scenarios, and Action Plans."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import MONEY_NUMERIC, Base, TimestampMixin, UUIDPrimaryKeyMixin


class FinancialRecommendation(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Persistent, explainable, deduplicated personalized financial recommendation."""

    __tablename__ = "financial_recommendations"
    __table_args__ = (
        Index("ix_fin_recs_user_status_prio", "user_id", "status", "priority_score"),
        Index("ix_fin_recs_user_dedupe", "user_id", "dedupe_key", "generated_at"),
        Index("ix_fin_recs_user_cat_expires", "user_id", "category", "expires_at"),
        CheckConstraint(
            "category IN ("
            "'spending_optimization', 'budget_optimization', 'savings_improvement', "
            "'emergency_fund_planning', 'debt_reduction', 'savings_goal_optimization', "
            "'subscription_optimization', 'cash_flow_management', "
            "'financial_health_improvement', 'financial_risk_warnings'"
            ")",
            name="fin_rec_category_valid",
        ),
        CheckConstraint(
            "priority IN ('critical', 'high', 'medium', 'low')",
            name="fin_rec_priority_valid",
        ),
        CheckConstraint(
            "status IN ("
            "'generated', 'active', 'viewed', 'accepted', "
            "'rejected', 'dismissed', 'completed', 'expired'"
            ")",
            name="fin_rec_status_valid",
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    category: Mapped[str] = mapped_column(String(48), nullable=False)
    dedupe_key: Mapped[str] = mapped_column(String(160), nullable=False)
    currency: Mapped[str] = mapped_column(
        String(3), default="INR", server_default="INR", nullable=False
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    recommendation_payload: Mapped[dict[str, Any]] = mapped_column(
        JSON, default=dict, nullable=False
    )
    priority: Mapped[str] = mapped_column(String(16), nullable=False)
    priority_score: Mapped[Decimal] = mapped_column(
        Numeric(precision=6, scale=4, asdecimal=True),
        default=Decimal("0.0000"),
        server_default="0.0000",
        nullable=False,
    )
    priority_explanation: Mapped[str] = mapped_column(Text, nullable=False)
    confidence_score: Mapped[Decimal] = mapped_column(
        Numeric(precision=5, scale=4, asdecimal=True),
        default=Decimal("0.0000"),
        server_default="0.0000",
        nullable=False,
    )
    estimated_monthly_impact: Mapped[Decimal] = mapped_column(
        MONEY_NUMERIC, default=Decimal("0.00"), server_default="0.00", nullable=False
    )
    estimated_annual_impact: Mapped[Decimal] = mapped_column(
        MONEY_NUMERIC, default=Decimal("0.00"), server_default="0.00", nullable=False
    )
    evidence_metadata: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    source_snapshot_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("financial_health_snapshots.id", ondelete="SET NULL"),
        nullable=True,
    )
    status: Mapped[str] = mapped_column(
        String(24), default="active", server_default="active", nullable=False
    )
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    viewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    dismissed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    feedback_entries: Mapped[list["RecommendationFeedback"]] = relationship(
        "RecommendationFeedback",
        back_populates="recommendation",
        cascade="all, delete-orphan",
    )


class RecommendationFeedback(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Persistent user feedback on recommendations for deterministic personalization."""

    __tablename__ = "recommendation_feedback"
    __table_args__ = (
        Index("ix_rec_feedback_user_rec", "user_id", "recommendation_id", "created_at"),
        CheckConstraint(
            "feedback_type IN ("
            "'accepted', 'rejected', 'dismissed', 'helpful', 'not_helpful', 'completed'"
            ")",
            name="rec_feedback_type_valid",
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    recommendation_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("financial_recommendations.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    feedback_type: Mapped[str] = mapped_column(String(24), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    feedback_metadata: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)

    recommendation: Mapped["FinancialRecommendation"] = relationship(
        "FinancialRecommendation", back_populates="feedback_entries"
    )


class RecommendationPreference(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """User-managed preferences controlling recommendation categories, weights & cadence."""

    __tablename__ = "recommendation_preferences"
    __table_args__ = (
        UniqueConstraint("user_id", name="uq_rec_prefs_user_id"),
        CheckConstraint(
            "preferred_explanation_style IN ('concise', 'detailed', 'action_first')",
            name="rec_pref_style_valid",
        ),
        CheckConstraint(
            "generation_frequency IN ('daily', 'weekly', 'manual')",
            name="rec_pref_freq_valid",
        ),
        CheckConstraint(
            "emergency_fund_target_months IN (3, 6, 9, 12)",
            name="rec_pref_ef_months_valid",
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    disabled_categories: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    category_weights: Mapped[dict[str, float]] = mapped_column(JSON, default=dict, nullable=False)
    preferred_explanation_style: Mapped[str] = mapped_column(
        String(24), default="concise", server_default="concise", nullable=False
    )
    emergency_fund_target_months: Mapped[int] = mapped_column(
        Integer, default=6, server_default="6", nullable=False
    )
    target_savings_rate_percent: Mapped[Decimal] = mapped_column(
        Numeric(precision=5, scale=2, asdecimal=True),
        default=Decimal("20.00"),
        server_default="20.00",
        nullable=False,
    )
    max_active_recommendations: Mapped[int] = mapped_column(
        Integer, default=8, server_default="8", nullable=False
    )
    generation_frequency: Mapped[str] = mapped_column(
        String(16), default="weekly", server_default="weekly", nullable=False
    )
    cooldown_days: Mapped[int] = mapped_column(
        Integer, default=7, server_default="7", nullable=False
    )


class FinancialScenario(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Persisted deterministic what-if simulation scenario & calculated projections."""

    __tablename__ = "financial_scenarios"
    __table_args__ = (
        Index("ix_fin_scenarios_user_created", "user_id", "created_at"),
        CheckConstraint(
            "scenario_type IN ("
            "'income_increase', 'income_decrease', 'expense_increase', 'expense_decrease', "
            "'additional_savings', 'additional_debt_repayment', 'major_purchase_affordability', "
            "'goal_contribution_change', 'emergency_fund_contribution_change'"
            ")",
            name="fin_scenario_type_valid",
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    scenario_name: Mapped[str] = mapped_column(String(160), nullable=False)
    scenario_type: Mapped[str] = mapped_column(String(48), nullable=False)
    currency: Mapped[str] = mapped_column(
        String(3), default="INR", server_default="INR", nullable=False
    )
    months_ahead: Mapped[int] = mapped_column(
        Integer, default=12, server_default="12", nullable=False
    )
    input_parameters: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    calculated_results: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    baseline_snapshot_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("financial_health_snapshots.id", ondelete="SET NULL"),
        nullable=True,
    )


class FinancialActionPlan(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Structured multi-step personal finance action plan converted from recommendations."""

    __tablename__ = "financial_action_plans"
    __table_args__ = (
        Index("ix_fin_action_plans_user_status", "user_id", "status", "created_at"),
        CheckConstraint(
            "status IN ('active', 'completed', 'archived')",
            name="fin_action_plan_status_valid",
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    recommendation_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("financial_recommendations.id", ondelete="SET NULL"),
        nullable=True,
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)
    target_period: Mapped[str] = mapped_column(
        String(64), default="monthly", server_default="monthly", nullable=False
    )
    status: Mapped[str] = mapped_column(
        String(24), default="active", server_default="active", nullable=False
    )
    progress_percentage: Mapped[Decimal] = mapped_column(
        Numeric(precision=5, scale=2, asdecimal=True),
        default=Decimal("0.00"),
        server_default="0.00",
        nullable=False,
    )

    items: Mapped[list["FinancialActionItem"]] = relationship(
        "FinancialActionItem",
        back_populates="action_plan",
        cascade="all, delete-orphan",
        order_by="FinancialActionItem.sort_order.asc(), FinancialActionItem.created_at.asc()",
    )


class FinancialActionItem(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Individual trackable checklist step inside a FinancialActionPlan."""

    __tablename__ = "financial_action_items"
    __table_args__ = (
        Index("ix_fin_action_items_plan_status", "action_plan_id", "status"),
        CheckConstraint(
            "status IN ('pending', 'in_progress', 'completed', 'skipped')",
            name="fin_action_item_status_valid",
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    action_plan_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("financial_action_plans.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    recommendation_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("financial_recommendations.id", ondelete="SET NULL"),
        nullable=True,
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)
    target_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    status: Mapped[str] = mapped_column(
        String(24), default="pending", server_default="pending", nullable=False
    )
    completion_metadata: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    action_plan: Mapped["FinancialActionPlan"] = relationship(
        "FinancialActionPlan", back_populates="items"
    )
