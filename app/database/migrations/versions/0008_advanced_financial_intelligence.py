"""Add Milestone 8 advanced financial intelligence, recommendations, scenarios & action plans.

Revision ID: 0008_advanced_financial_intelligence
Revises: 0007_rag_and_multimodal_ocr
Create Date: 2026-12-06
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008_adv_fin_intelligence"
down_revision: str | Sequence[str] | None = "0007_rag_and_multimodal_ocr"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _is_postgresql() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    """Create Milestone 8 tables, indexes, and notification event extensions."""
    op.create_table(
        "financial_recommendations",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("category", sa.String(length=48), nullable=False),
        sa.Column("dedupe_key", sa.String(length=160), nullable=False),
        sa.Column("currency", sa.String(length=3), server_default="INR", nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("recommendation_payload", sa.JSON(), nullable=False),
        sa.Column("priority", sa.String(length=16), nullable=False),
        sa.Column(
            "priority_score",
            sa.Numeric(precision=6, scale=4),
            server_default="0.0000",
            nullable=False,
        ),
        sa.Column("priority_explanation", sa.Text(), nullable=False),
        sa.Column(
            "confidence_score",
            sa.Numeric(precision=5, scale=4),
            server_default="0.0000",
            nullable=False,
        ),
        sa.Column(
            "estimated_monthly_impact",
            sa.Numeric(precision=18, scale=2),
            server_default="0.00",
            nullable=False,
        ),
        sa.Column(
            "estimated_annual_impact",
            sa.Numeric(precision=18, scale=2),
            server_default="0.00",
            nullable=False,
        ),
        sa.Column("evidence_metadata", sa.JSON(), nullable=False),
        sa.Column("source_snapshot_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("status", sa.String(length=24), server_default="active", nullable=False),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("viewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("dismissed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "category IN ("
            "'spending_optimization', 'budget_optimization', 'savings_improvement', "
            "'emergency_fund_planning', 'debt_reduction', 'savings_goal_optimization', "
            "'subscription_optimization', 'cash_flow_management', "
            "'financial_health_improvement', 'financial_risk_warnings'"
            ")",
            name=op.f("ck_financial_recommendations_fin_rec_category_valid"),
        ),
        sa.CheckConstraint(
            "priority IN ('critical', 'high', 'medium', 'low')",
            name=op.f("ck_financial_recommendations_fin_rec_priority_valid"),
        ),
        sa.CheckConstraint(
            "status IN ("
            "'generated', 'active', 'viewed', 'accepted', "
            "'rejected', 'dismissed', 'completed', 'expired'"
            ")",
            name=op.f("ck_financial_recommendations_fin_rec_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["source_snapshot_id"],
            ["financial_health_snapshots.id"],
            name=op.f(
                "fk_financial_recommendations_source_snapshot_id_financial_health_snapshots"
            ),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_financial_recommendations_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_financial_recommendations")),
    )
    op.create_index(
        "ix_fin_recs_user_cat_expires",
        "financial_recommendations",
        ["user_id", "category", "expires_at"],
        unique=False,
    )
    op.create_index(
        "ix_fin_recs_user_dedupe",
        "financial_recommendations",
        ["user_id", "dedupe_key", "generated_at"],
        unique=False,
    )
    op.create_index(
        "ix_fin_recs_user_status_prio",
        "financial_recommendations",
        ["user_id", "status", "priority_score"],
        unique=False,
    )
    op.create_index(
        op.f("ix_financial_recommendations_user_id"),
        "financial_recommendations",
        ["user_id"],
        unique=False,
    )

    op.create_table(
        "recommendation_feedback",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("recommendation_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("feedback_type", sa.String(length=24), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("feedback_metadata", sa.JSON(), nullable=False),
        sa.CheckConstraint(
            "feedback_type IN ("
            "'accepted', 'rejected', 'dismissed', 'helpful', 'not_helpful', 'completed'"
            ")",
            name=op.f("ck_recommendation_feedback_rec_feedback_type_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["recommendation_id"],
            ["financial_recommendations.id"],
            name=op.f("fk_recommendation_feedback_recommendation_id_financial_recommendations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_recommendation_feedback_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_recommendation_feedback")),
    )
    op.create_index(
        "ix_rec_feedback_user_rec",
        "recommendation_feedback",
        ["user_id", "recommendation_id", "created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_recommendation_feedback_recommendation_id"),
        "recommendation_feedback",
        ["recommendation_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_recommendation_feedback_user_id"),
        "recommendation_feedback",
        ["user_id"],
        unique=False,
    )

    op.create_table(
        "recommendation_preferences",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("disabled_categories", sa.JSON(), nullable=False),
        sa.Column("category_weights", sa.JSON(), nullable=False),
        sa.Column(
            "preferred_explanation_style",
            sa.String(length=24),
            server_default="concise",
            nullable=False,
        ),
        sa.Column(
            "emergency_fund_target_months", sa.Integer(), server_default="6", nullable=False
        ),
        sa.Column(
            "target_savings_rate_percent",
            sa.Numeric(precision=5, scale=2),
            server_default="20.00",
            nullable=False,
        ),
        sa.Column("max_active_recommendations", sa.Integer(), server_default="8", nullable=False),
        sa.Column("generation_frequency", sa.String(length=16), server_default="weekly", nullable=False),
        sa.Column("cooldown_days", sa.Integer(), server_default="7", nullable=False),
        sa.CheckConstraint(
            "preferred_explanation_style IN ('concise', 'detailed', 'action_first')",
            name=op.f("ck_recommendation_preferences_rec_pref_style_valid"),
        ),
        sa.CheckConstraint(
            "generation_frequency IN ('daily', 'weekly', 'manual')",
            name=op.f("ck_recommendation_preferences_rec_pref_freq_valid"),
        ),
        sa.CheckConstraint(
            "emergency_fund_target_months IN (3, 6, 9, 12)",
            name=op.f("ck_recommendation_preferences_rec_pref_ef_months_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_recommendation_preferences_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_recommendation_preferences")),
        sa.UniqueConstraint("user_id", name="uq_rec_prefs_user_id"),
    )
    op.create_index(
        op.f("ix_recommendation_preferences_user_id"),
        "recommendation_preferences",
        ["user_id"],
        unique=False,
    )

    op.create_table(
        "financial_scenarios",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("scenario_name", sa.String(length=160), nullable=False),
        sa.Column("scenario_type", sa.String(length=48), nullable=False),
        sa.Column("currency", sa.String(length=3), server_default="INR", nullable=False),
        sa.Column("months_ahead", sa.Integer(), server_default="12", nullable=False),
        sa.Column("input_parameters", sa.JSON(), nullable=False),
        sa.Column("calculated_results", sa.JSON(), nullable=False),
        sa.Column("baseline_snapshot_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.CheckConstraint(
            "scenario_type IN ("
            "'income_increase', 'income_decrease', 'expense_increase', 'expense_decrease', "
            "'additional_savings', 'additional_debt_repayment', 'major_purchase_affordability', "
            "'goal_contribution_change', 'emergency_fund_contribution_change'"
            ")",
            name=op.f("ck_financial_scenarios_fin_scenario_type_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["baseline_snapshot_id"],
            ["financial_health_snapshots.id"],
            name=op.f("fk_financial_scenarios_baseline_snapshot_id_financial_health_snapshots"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_financial_scenarios_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_financial_scenarios")),
    )
    op.create_index(
        "ix_fin_scenarios_user_created",
        "financial_scenarios",
        ["user_id", "created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_financial_scenarios_user_id"),
        "financial_scenarios",
        ["user_id"],
        unique=False,
    )

    op.create_table(
        "financial_action_plans",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("recommendation_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), server_default="", nullable=False),
        sa.Column("target_period", sa.String(length=64), server_default="monthly", nullable=False),
        sa.Column("status", sa.String(length=24), server_default="active", nullable=False),
        sa.Column(
            "progress_percentage",
            sa.Numeric(precision=5, scale=2),
            server_default="0.00",
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('active', 'completed', 'archived')",
            name=op.f("ck_financial_action_plans_fin_action_plan_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["recommendation_id"],
            ["financial_recommendations.id"],
            name=op.f("fk_financial_action_plans_recommendation_id_financial_recommendations"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_financial_action_plans_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_financial_action_plans")),
    )
    op.create_index(
        "ix_fin_action_plans_user_status",
        "financial_action_plans",
        ["user_id", "status", "created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_financial_action_plans_user_id"),
        "financial_action_plans",
        ["user_id"],
        unique=False,
    )

    op.create_table(
        "financial_action_items",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("action_plan_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("recommendation_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), server_default="", nullable=False),
        sa.Column("target_date", sa.Date(), nullable=True),
        sa.Column("sort_order", sa.Integer(), server_default="0", nullable=False),
        sa.Column("status", sa.String(length=24), server_default="pending", nullable=False),
        sa.Column("completion_metadata", sa.JSON(), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('pending', 'in_progress', 'completed', 'skipped')",
            name=op.f("ck_financial_action_items_fin_action_item_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["action_plan_id"],
            ["financial_action_plans.id"],
            name=op.f("fk_financial_action_items_action_plan_id_financial_action_plans"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["recommendation_id"],
            ["financial_recommendations.id"],
            name=op.f("fk_financial_action_items_recommendation_id_financial_recommendations"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_financial_action_items_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_financial_action_items")),
    )
    op.create_index(
        "ix_fin_action_items_plan_status",
        "financial_action_items",
        ["action_plan_id", "status"],
        unique=False,
    )
    op.create_index(
        op.f("ix_financial_action_items_action_plan_id"),
        "financial_action_items",
        ["action_plan_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_financial_action_items_user_id"),
        "financial_action_items",
        ["user_id"],
        unique=False,
    )

    if _is_postgresql():
        op.drop_constraint(
            op.f("ck_notifications_notification_event_type_valid"),
            "notifications",
            type_="check",
        )
        op.create_check_constraint(
            op.f("ck_notifications_notification_event_type_valid"),
            "notifications",
            "event_type IN ("
            "'budget_threshold_reached', 'budget_exceeded', "
            "'savings_milestone_reached', 'loan_payment_upcoming', "
            "'loan_payment_overdue', 'subscription_renewal_upcoming', "
            "'recurring_payment_due', 'investment_valuation_updated', "
            "'document_processed', 'document_processing_failed', "
            "'recommendation_generated', 'action_plan_milestone'"
            ")",
        )


def downgrade() -> None:
    """Drop Milestone 8 tables & constraints cleanly in reverse dependency order."""
    if _is_postgresql():
        op.drop_constraint(
            op.f("ck_notifications_notification_event_type_valid"),
            "notifications",
            type_="check",
        )
        op.create_check_constraint(
            op.f("ck_notifications_notification_event_type_valid"),
            "notifications",
            "event_type IN ("
            "'budget_threshold_reached', 'budget_exceeded', "
            "'savings_milestone_reached', 'loan_payment_upcoming', "
            "'loan_payment_overdue', 'subscription_renewal_upcoming', "
            "'recurring_payment_due', 'investment_valuation_updated', "
            "'document_processed', 'document_processing_failed'"
            ")",
        )

    op.drop_table("financial_action_items")
    op.drop_table("financial_action_plans")
    op.drop_table("financial_scenarios")
    op.drop_table("recommendation_preferences")
    op.drop_table("recommendation_feedback")
    op.drop_table("financial_recommendations")
