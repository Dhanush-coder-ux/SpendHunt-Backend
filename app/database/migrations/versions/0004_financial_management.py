"""Add budgets, savings, investments, loans, subscriptions, and notifications tables.

Revision ID: 0004_financial_management
Revises: 0003_financial_core
Create Date: 2026-12-05
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004_financial_management"
down_revision: str | Sequence[str] | None = "0003_financial_core"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create Milestone 4 financial management and notification tables."""
    op.create_table(
        "notifications",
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
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("category", sa.String(length=48), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("dedupe_key", sa.String(length=160), nullable=False),
        sa.Column("entity_type", sa.String(length=64), nullable=True),
        sa.Column("entity_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("action_route", sa.String(length=200), nullable=True),
        sa.Column("is_read", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "event_type IN ("
            "'budget_threshold_reached', 'budget_exceeded', "
            "'savings_milestone_reached', 'loan_payment_upcoming', "
            "'loan_payment_overdue', 'subscription_renewal_upcoming', "
            "'recurring_payment_due', 'investment_valuation_updated'"
            ")",
            name=op.f("ck_notifications_notification_event_type_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_notifications_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_notifications")),
        sa.UniqueConstraint("user_id", "dedupe_key", name="uq_notifications_user_dedupe"),
    )
    op.create_index(op.f("ix_notifications_user_id"), "notifications", ["user_id"], unique=False)
    op.create_index(
        "ix_notifications_user_read_created",
        "notifications",
        ["user_id", "is_read", "created_at"],
        unique=False,
    )

    op.create_table(
        "budgets",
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
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("total_amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("currency", sa.String(length=3), server_default="INR", nullable=False),
        sa.Column("budget_type", sa.String(length=24), server_default="monthly", nullable=False),
        sa.Column("start_date", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_date", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "alert_threshold", sa.Numeric(precision=5, scale=4), server_default="0.8000", nullable=False
        ),
        sa.Column("status", sa.String(length=24), server_default="active", nullable=False),
        sa.CheckConstraint("total_amount > 0", name=op.f("ck_budgets_budget_total_positive")),
        sa.CheckConstraint(
            "budget_type IN ('monthly', 'weekly', 'custom')",
            name=op.f("ck_budgets_budget_type_valid"),
        ),
        sa.CheckConstraint(
            "status IN ('active', 'paused', 'archived')",
            name=op.f("ck_budgets_budget_status_valid"),
        ),
        sa.CheckConstraint(
            "alert_threshold > 0 AND alert_threshold <= 1",
            name=op.f("ck_budgets_budget_alert_threshold_valid"),
        ),
        sa.CheckConstraint("length(currency) = 3", name=op.f("ck_budgets_budget_currency_iso_length")),
        sa.CheckConstraint("end_date >= start_date", name=op.f("ck_budgets_budget_date_range_valid")),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_budgets_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_budgets")),
    )
    op.create_index(op.f("ix_budgets_user_id"), "budgets", ["user_id"], unique=False)
    op.create_index(
        "ix_budgets_user_status_dates",
        "budgets",
        ["user_id", "status", "start_date", "end_date"],
        unique=False,
    )

    op.create_table(
        "budget_categories",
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
        sa.Column("budget_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("category_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("allocated_amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.CheckConstraint(
            "allocated_amount > 0",
            name=op.f("ck_budget_categories_allocated_amount_positive"),
        ),
        sa.ForeignKeyConstraint(
            ["budget_id"],
            ["budgets.id"],
            name=op.f("fk_budget_categories_budget_id_budgets"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["category_id"],
            ["transaction_categories.id"],
            name=op.f("fk_budget_categories_category_id_transaction_categories"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_budget_categories")),
        sa.UniqueConstraint("budget_id", "category_id", name="uq_budget_categories_budget_cat"),
    )
    op.create_index(
        op.f("ix_budget_categories_budget_id"), "budget_categories", ["budget_id"], unique=False
    )
    op.create_index(
        op.f("ix_budget_categories_category_id"),
        "budget_categories",
        ["category_id"],
        unique=False,
    )

    op.create_table(
        "savings_goals",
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
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("target_amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column(
            "current_amount", sa.Numeric(precision=18, scale=2), server_default="0.00", nullable=False
        ),
        sa.Column("currency", sa.String(length=3), server_default="INR", nullable=False),
        sa.Column("target_date", sa.DateTime(timezone=True), nullable=False),
        sa.Column("category", sa.String(length=64), server_default="General", nullable=False),
        sa.Column("icon_name", sa.String(length=64), server_default="piggyBank", nullable=False),
        sa.Column("status", sa.String(length=24), server_default="active", nullable=False),
        sa.CheckConstraint(
            "target_amount > 0", name=op.f("ck_savings_goals_savings_target_positive")
        ),
        sa.CheckConstraint(
            "current_amount >= 0", name=op.f("ck_savings_goals_savings_current_non_negative")
        ),
        sa.CheckConstraint(
            "length(currency) = 3", name=op.f("ck_savings_goals_savings_currency_iso_length")
        ),
        sa.CheckConstraint(
            "status IN ('active', 'completed', 'paused', 'archived')",
            name=op.f("ck_savings_goals_savings_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_savings_goals_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_savings_goals")),
    )
    op.create_index(op.f("ix_savings_goals_user_id"), "savings_goals", ["user_id"], unique=False)
    op.create_index(
        "ix_savings_goals_user_status", "savings_goals", ["user_id", "status"], unique=False
    )

    op.create_table(
        "savings_contributions",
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
        sa.Column("goal_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("contribution_type", sa.String(length=24), nullable=False),
        sa.Column("transaction_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("contribution_date", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "amount > 0",
            name=op.f("ck_savings_contributions_contribution_amount_positive"),
        ),
        sa.CheckConstraint(
            "contribution_type IN ('deposit', 'withdrawal', 'adjustment')",
            name=op.f("ck_savings_contributions_contribution_type_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["goal_id"],
            ["savings_goals.id"],
            name=op.f("fk_savings_contributions_goal_id_savings_goals"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["transaction_id"],
            ["transactions.id"],
            name=op.f("fk_savings_contributions_transaction_id_transactions"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_savings_contributions_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_savings_contributions")),
    )
    op.create_index(
        "ix_savings_contributions_goal_date",
        "savings_contributions",
        ["goal_id", "contribution_date"],
        unique=False,
    )
    op.create_index(
        op.f("ix_savings_contributions_goal_id"),
        "savings_contributions",
        ["goal_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_savings_contributions_user_id"),
        "savings_contributions",
        ["user_id"],
        unique=False,
    )

    op.create_table(
        "investments",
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
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column("asset_type", sa.String(length=32), nullable=False),
        sa.Column("symbol", sa.String(length=32), nullable=True),
        sa.Column("quantity", sa.Numeric(precision=18, scale=6), nullable=False),
        sa.Column("average_purchase_price", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("invested_amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("current_value", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column(
            "realized_pnl", sa.Numeric(precision=18, scale=2), server_default="0.00", nullable=False
        ),
        sa.Column("currency", sa.String(length=3), server_default="INR", nullable=False),
        sa.Column("purchase_date", sa.DateTime(timezone=True), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=24), server_default="active", nullable=False),
        sa.CheckConstraint(
            "asset_type IN ('stocks', 'mutual_funds', 'sip', 'gold', "
            "'fixed_deposit', 'bonds', 'other')",
            name=op.f("ck_investments_investment_asset_type_valid"),
        ),
        sa.CheckConstraint(
            "quantity >= 0", name=op.f("ck_investments_investment_quantity_non_negative")
        ),
        sa.CheckConstraint(
            "average_purchase_price >= 0",
            name=op.f("ck_investments_investment_avg_price_non_negative"),
        ),
        sa.CheckConstraint(
            "invested_amount >= 0", name=op.f("ck_investments_investment_invested_non_negative")
        ),
        sa.CheckConstraint(
            "current_value >= 0",
            name=op.f("ck_investments_investment_current_val_non_negative"),
        ),
        sa.CheckConstraint(
            "length(currency) = 3", name=op.f("ck_investments_investment_currency_iso_length")
        ),
        sa.CheckConstraint(
            "status IN ('active', 'archived')", name=op.f("ck_investments_investment_status_valid")
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_investments_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_investments")),
    )
    op.create_index(op.f("ix_investments_user_id"), "investments", ["user_id"], unique=False)
    op.create_index(
        "ix_investments_user_status", "investments", ["user_id", "status"], unique=False
    )

    op.create_table(
        "investment_transactions",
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
        sa.Column("investment_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("transaction_type", sa.String(length=24), nullable=False),
        sa.Column("quantity", sa.Numeric(precision=18, scale=6), nullable=False),
        sa.Column("unit_price", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("realized_pnl", sa.Numeric(precision=18, scale=2), nullable=True),
        sa.Column("transaction_date", sa.DateTime(timezone=True), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "transaction_type IN ('buy', 'sell', 'sip', 'dividend', 'split', 'adjustment')",
            name=op.f("ck_investment_transactions_inv_tx_type_valid"),
        ),
        sa.CheckConstraint(
            "quantity >= 0", name=op.f("ck_investment_transactions_inv_tx_qty_non_negative")
        ),
        sa.CheckConstraint(
            "unit_price >= 0",
            name=op.f("ck_investment_transactions_inv_tx_price_non_negative"),
        ),
        sa.CheckConstraint(
            "amount >= 0", name=op.f("ck_investment_transactions_inv_tx_amount_non_negative")
        ),
        sa.ForeignKeyConstraint(
            ["investment_id"],
            ["investments.id"],
            name=op.f("fk_investment_transactions_investment_id_investments"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_investment_transactions_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_investment_transactions")),
    )
    op.create_index(
        "ix_inv_tx_inv_date",
        "investment_transactions",
        ["investment_id", "transaction_date"],
        unique=False,
    )
    op.create_index(
        op.f("ix_investment_transactions_investment_id"),
        "investment_transactions",
        ["investment_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_investment_transactions_user_id"),
        "investment_transactions",
        ["user_id"],
        unique=False,
    )

    op.create_table(
        "investment_valuations",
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
        sa.Column("investment_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("valuation_date", sa.DateTime(timezone=True), nullable=False),
        sa.Column("quantity", sa.Numeric(precision=18, scale=6), nullable=False),
        sa.Column("unit_price", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("total_value", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column(
            "source", sa.String(length=32), server_default="user_provided", nullable=False
        ),
        sa.CheckConstraint(
            "quantity >= 0", name=op.f("ck_investment_valuations_inv_val_qty_non_negative")
        ),
        sa.CheckConstraint(
            "unit_price >= 0", name=op.f("ck_investment_valuations_inv_val_price_non_negative")
        ),
        sa.CheckConstraint(
            "total_value >= 0",
            name=op.f("ck_investment_valuations_inv_val_total_non_negative"),
        ),
        sa.CheckConstraint(
            "source IN ('user_provided', 'market_provider', 'initial')",
            name=op.f("ck_investment_valuations_inv_val_source_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["investment_id"],
            ["investments.id"],
            name=op.f("fk_investment_valuations_investment_id_investments"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_investment_valuations")),
    )
    op.create_index(
        "ix_inv_valuations_inv_date",
        "investment_valuations",
        ["investment_id", "valuation_date"],
        unique=False,
    )
    op.create_index(
        op.f("ix_investment_valuations_investment_id"),
        "investment_valuations",
        ["investment_id"],
        unique=False,
    )

    op.create_table(
        "loans",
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
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column("loan_type", sa.String(length=32), nullable=False),
        sa.Column("lender", sa.String(length=120), server_default="Bank", nullable=False),
        sa.Column("principal_amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("outstanding_principal", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("annual_interest_rate", sa.Numeric(precision=8, scale=4), nullable=False),
        sa.Column(
            "interest_type",
            sa.String(length=24),
            server_default="reducing_balance",
            nullable=False,
        ),
        sa.Column("tenure_months", sa.Integer(), nullable=False),
        sa.Column("emi_amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("start_date", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_date", sa.DateTime(timezone=True), nullable=False),
        sa.Column("next_payment_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("currency", sa.String(length=3), server_default="INR", nullable=False),
        sa.Column("status", sa.String(length=24), server_default="active", nullable=False),
        sa.CheckConstraint(
            "loan_type IN ('personal', 'home', 'vehicle', 'education', 'credit_card', 'other')",
            name=op.f("ck_loans_loan_type_valid"),
        ),
        sa.CheckConstraint(
            "interest_type IN ('reducing_balance', 'flat_rate')",
            name=op.f("ck_loans_loan_interest_type_valid"),
        ),
        sa.CheckConstraint("principal_amount > 0", name=op.f("ck_loans_loan_principal_positive")),
        sa.CheckConstraint(
            "outstanding_principal >= 0", name=op.f("ck_loans_loan_outstanding_non_negative")
        ),
        sa.CheckConstraint(
            "annual_interest_rate >= 0", name=op.f("ck_loans_loan_rate_non_negative")
        ),
        sa.CheckConstraint("tenure_months > 0", name=op.f("ck_loans_loan_tenure_positive")),
        sa.CheckConstraint("emi_amount > 0", name=op.f("ck_loans_loan_emi_positive")),
        sa.CheckConstraint("length(currency) = 3", name=op.f("ck_loans_loan_currency_iso_length")),
        sa.CheckConstraint(
            "status IN ('active', 'closed', 'defaulted')",
            name=op.f("ck_loans_loan_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_loans_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_loans")),
    )
    op.create_index(op.f("ix_loans_user_id"), "loans", ["user_id"], unique=False)
    op.create_index("ix_loans_user_status", "loans", ["user_id", "status"], unique=False)

    op.create_table(
        "loan_installments",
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
        sa.Column("loan_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("installment_number", sa.Integer(), nullable=False),
        sa.Column("due_date", sa.DateTime(timezone=True), nullable=False),
        sa.Column("principal_component", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("interest_component", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("total_amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column(
            "paid_amount", sa.Numeric(precision=18, scale=2), server_default="0.00", nullable=False
        ),
        sa.Column("remaining_principal", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("status", sa.String(length=24), server_default="pending", nullable=False),
        sa.CheckConstraint(
            "installment_number >= 1",
            name=op.f("ck_loan_installments_installment_num_positive"),
        ),
        sa.CheckConstraint(
            "principal_component >= 0",
            name=op.f("ck_loan_installments_installment_principal_non_negative"),
        ),
        sa.CheckConstraint(
            "interest_component >= 0",
            name=op.f("ck_loan_installments_installment_interest_non_negative"),
        ),
        sa.CheckConstraint(
            "total_amount > 0",
            name=op.f("ck_loan_installments_installment_total_positive"),
        ),
        sa.CheckConstraint(
            "paid_amount >= 0",
            name=op.f("ck_loan_installments_installment_paid_non_negative"),
        ),
        sa.CheckConstraint(
            "remaining_principal >= 0",
            name=op.f("ck_loan_installments_installment_remaining_non_negative"),
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'partial', 'paid', 'overdue')",
            name=op.f("ck_loan_installments_installment_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["loan_id"],
            ["loans.id"],
            name=op.f("fk_loan_installments_loan_id_loans"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_loan_installments")),
        sa.UniqueConstraint("loan_id", "installment_number", name="uq_loan_installment_number"),
    )
    op.create_index(
        "ix_loan_installments_due_status",
        "loan_installments",
        ["loan_id", "status", "due_date"],
        unique=False,
    )
    op.create_index(
        op.f("ix_loan_installments_loan_id"), "loan_installments", ["loan_id"], unique=False
    )

    op.create_table(
        "loan_payments",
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
        sa.Column("loan_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("installment_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("principal_paid", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("interest_paid", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("payment_date", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "payment_status", sa.String(length=24), server_default="completed", nullable=False
        ),
        sa.Column("transaction_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.CheckConstraint(
            "amount > 0", name=op.f("ck_loan_payments_loan_payment_amount_positive")
        ),
        sa.CheckConstraint(
            "principal_paid >= 0",
            name=op.f("ck_loan_payments_loan_payment_principal_non_negative"),
        ),
        sa.CheckConstraint(
            "interest_paid >= 0",
            name=op.f("ck_loan_payments_loan_payment_interest_non_negative"),
        ),
        sa.CheckConstraint(
            "payment_status IN ('completed', 'partial')",
            name=op.f("ck_loan_payments_loan_payment_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["installment_id"],
            ["loan_installments.id"],
            name=op.f("fk_loan_payments_installment_id_loan_installments"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["loan_id"],
            ["loans.id"],
            name=op.f("fk_loan_payments_loan_id_loans"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["transaction_id"],
            ["transactions.id"],
            name=op.f("fk_loan_payments_transaction_id_transactions"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_loan_payments_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_loan_payments")),
    )
    op.create_index(
        "ix_loan_payments_loan_date", "loan_payments", ["loan_id", "payment_date"], unique=False
    )
    op.create_index(op.f("ix_loan_payments_loan_id"), "loan_payments", ["loan_id"], unique=False)
    op.create_index(op.f("ix_loan_payments_user_id"), "loan_payments", ["user_id"], unique=False)

    op.create_table(
        "subscriptions",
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
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("currency", sa.String(length=3), server_default="INR", nullable=False),
        sa.Column("billing_cycle", sa.String(length=24), nullable=False),
        sa.Column("billing_interval", sa.Integer(), server_default="1", nullable=False),
        sa.Column("start_date", sa.DateTime(timezone=True), nullable=False),
        sa.Column("next_billing_date", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("category_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("account_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("status", sa.String(length=24), server_default="active", nullable=False),
        sa.Column("reminder_enabled", sa.Boolean(), server_default="true", nullable=False),
        sa.CheckConstraint(
            "amount > 0", name=op.f("ck_subscriptions_subscription_amount_positive")
        ),
        sa.CheckConstraint(
            "billing_cycle IN ('daily', 'weekly', 'monthly', 'quarterly', 'yearly', 'custom')",
            name=op.f("ck_subscriptions_subscription_billing_cycle_valid"),
        ),
        sa.CheckConstraint(
            "billing_interval >= 1", name=op.f("ck_subscriptions_subscription_interval_positive")
        ),
        sa.CheckConstraint(
            "length(currency) = 3",
            name=op.f("ck_subscriptions_subscription_currency_iso_length"),
        ),
        sa.CheckConstraint(
            "status IN ('active', 'paused', 'cancelled')",
            name=op.f("ck_subscriptions_subscription_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["financial_accounts.id"],
            name=op.f("fk_subscriptions_account_id_financial_accounts"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["category_id"],
            ["transaction_categories.id"],
            name=op.f("fk_subscriptions_category_id_transaction_categories"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_subscriptions_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_subscriptions")),
    )
    op.create_index(op.f("ix_subscriptions_user_id"), "subscriptions", ["user_id"], unique=False)
    op.create_index(
        "ix_subscriptions_user_status_next",
        "subscriptions",
        ["user_id", "status", "next_billing_date"],
        unique=False,
    )

    op.create_table(
        "recurring_payments",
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
        sa.Column("subscription_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("currency", sa.String(length=3), server_default="INR", nullable=False),
        sa.Column("recurrence_rule", sa.String(length=64), nullable=False),
        sa.Column("next_occurrence", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_occurrence", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(length=24), server_default="pending", nullable=False),
        sa.Column("transaction_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.CheckConstraint(
            "amount > 0", name=op.f("ck_recurring_payments_recurring_amount_positive")
        ),
        sa.CheckConstraint(
            "length(currency) = 3",
            name=op.f("ck_recurring_payments_recurring_currency_iso_length"),
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'reminded', 'completed', 'skipped')",
            name=op.f("ck_recurring_payments_recurring_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["subscription_id"],
            ["subscriptions.id"],
            name=op.f("fk_recurring_payments_subscription_id_subscriptions"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["transaction_id"],
            ["transactions.id"],
            name=op.f("fk_recurring_payments_transaction_id_transactions"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_recurring_payments_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_recurring_payments")),
        sa.UniqueConstraint(
            "subscription_id",
            "next_occurrence",
            name="uq_recurring_payment_sub_occurrence",
        ),
    )
    op.create_index(
        op.f("ix_recurring_payments_subscription_id"),
        "recurring_payments",
        ["subscription_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_recurring_payments_user_id"), "recurring_payments", ["user_id"], unique=False
    )
    op.create_index(
        "ix_recurring_payments_user_next",
        "recurring_payments",
        ["user_id", "next_occurrence"],
        unique=False,
    )


def downgrade() -> None:
    """Drop Milestone 4 tables cleanly in reverse dependency order."""
    op.drop_index("ix_recurring_payments_user_next", table_name="recurring_payments")
    op.drop_index(op.f("ix_recurring_payments_user_id"), table_name="recurring_payments")
    op.drop_index(op.f("ix_recurring_payments_subscription_id"), table_name="recurring_payments")
    op.drop_table("recurring_payments")

    op.drop_index("ix_subscriptions_user_status_next", table_name="subscriptions")
    op.drop_index(op.f("ix_subscriptions_user_id"), table_name="subscriptions")
    op.drop_table("subscriptions")

    op.drop_index(op.f("ix_loan_payments_user_id"), table_name="loan_payments")
    op.drop_index(op.f("ix_loan_payments_loan_id"), table_name="loan_payments")
    op.drop_index("ix_loan_payments_loan_date", table_name="loan_payments")
    op.drop_table("loan_payments")

    op.drop_index(op.f("ix_loan_installments_loan_id"), table_name="loan_installments")
    op.drop_index("ix_loan_installments_due_status", table_name="loan_installments")
    op.drop_table("loan_installments")

    op.drop_index("ix_loans_user_status", table_name="loans")
    op.drop_index(op.f("ix_loans_user_id"), table_name="loans")
    op.drop_table("loans")

    op.drop_index(op.f("ix_investment_valuations_investment_id"), table_name="investment_valuations")
    op.drop_index("ix_inv_valuations_inv_date", table_name="investment_valuations")
    op.drop_table("investment_valuations")

    op.drop_index(op.f("ix_investment_transactions_user_id"), table_name="investment_transactions")
    op.drop_index(
        op.f("ix_investment_transactions_investment_id"), table_name="investment_transactions"
    )
    op.drop_index("ix_inv_tx_inv_date", table_name="investment_transactions")
    op.drop_table("investment_transactions")

    op.drop_index("ix_investments_user_status", table_name="investments")
    op.drop_index(op.f("ix_investments_user_id"), table_name="investments")
    op.drop_table("investments")

    op.drop_index(op.f("ix_savings_contributions_user_id"), table_name="savings_contributions")
    op.drop_index(op.f("ix_savings_contributions_goal_id"), table_name="savings_contributions")
    op.drop_index("ix_savings_contributions_goal_date", table_name="savings_contributions")
    op.drop_table("savings_contributions")

    op.drop_index("ix_savings_goals_user_status", table_name="savings_goals")
    op.drop_index(op.f("ix_savings_goals_user_id"), table_name="savings_goals")
    op.drop_table("savings_goals")

    op.drop_index(op.f("ix_budget_categories_category_id"), table_name="budget_categories")
    op.drop_index(op.f("ix_budget_categories_budget_id"), table_name="budget_categories")
    op.drop_table("budget_categories")

    op.drop_index("ix_budgets_user_status_dates", table_name="budgets")
    op.drop_index(op.f("ix_budgets_user_id"), table_name="budgets")
    op.drop_table("budgets")

    op.drop_index("ix_notifications_user_read_created", table_name="notifications")
    op.drop_index(op.f("ix_notifications_user_id"), table_name="notifications")
    op.drop_table("notifications")
