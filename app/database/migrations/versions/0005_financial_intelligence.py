"""Add financial health snapshots, financial insights, and financial reports tables.

Revision ID: 0005_financial_intelligence
Revises: 0004_financial_management
Create Date: 2026-12-05
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005_financial_intelligence"
down_revision: str | Sequence[str] | None = "0004_financial_management"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create Milestone 5 financial health, insights, and reporting tables."""
    op.create_table(
        "financial_health_snapshots",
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
        sa.Column("currency", sa.String(length=3), server_default="INR", nullable=False),
        sa.Column("snapshot_month", sa.String(length=7), nullable=False),
        sa.Column("overall_score", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("tier", sa.String(length=32), nullable=False),
        sa.Column("components_json", sa.JSON(), nullable=False),
        sa.Column("metrics_json", sa.JSON(), nullable=False),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "overall_score IS NULL OR (overall_score >= 0 AND overall_score <= 100)",
            name=op.f("ck_financial_health_snapshots_health_score_range_valid"),
        ),
        sa.CheckConstraint(
            "status IN ('computed', 'insufficient_data')",
            name=op.f("ck_financial_health_snapshots_health_status_valid"),
        ),
        sa.CheckConstraint(
            "tier IN ('strong', 'good', 'fair', 'needs_attention', 'insufficient_data')",
            name=op.f("ck_financial_health_snapshots_health_tier_valid"),
        ),
        sa.CheckConstraint(
            "length(currency) = 3",
            name=op.f("ck_financial_health_snapshots_health_currency_iso_length"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_financial_health_snapshots_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_financial_health_snapshots")),
        sa.UniqueConstraint(
            "user_id",
            "currency",
            "snapshot_month",
            name="uq_health_snapshot_user_curr_month",
        ),
    )
    op.create_index(
        "ix_health_snapshots_user_curr_month",
        "financial_health_snapshots",
        ["user_id", "currency", "snapshot_month"],
        unique=False,
    )
    op.create_index(
        op.f("ix_financial_health_snapshots_user_id"),
        "financial_health_snapshots",
        ["user_id"],
        unique=False,
    )

    op.create_table(
        "financial_insights",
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
        sa.Column("insight_type", sa.String(length=64), nullable=False),
        sa.Column("severity", sa.String(length=24), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("supporting_metrics", sa.JSON(), nullable=False),
        sa.Column("period_label", sa.String(length=40), nullable=False),
        sa.Column("period_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("period_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("dedupe_key", sa.String(length=160), nullable=False),
        sa.Column("status", sa.String(length=24), server_default="unread", nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "severity IN ('info', 'positive', 'warning', 'critical')",
            name=op.f("ck_financial_insights_insight_severity_valid"),
        ),
        sa.CheckConstraint(
            "status IN ('unread', 'read', 'dismissed')",
            name=op.f("ck_financial_insights_insight_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_financial_insights_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_financial_insights")),
        sa.UniqueConstraint(
            "user_id",
            "dedupe_key",
            name="uq_financial_insights_user_dedupe",
        ),
    )
    op.create_index(
        "ix_financial_insights_user_status_created",
        "financial_insights",
        ["user_id", "status", "created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_financial_insights_user_id"),
        "financial_insights",
        ["user_id"],
        unique=False,
    )

    op.create_table(
        "financial_reports",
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
        sa.Column("report_type", sa.String(length=24), nullable=False),
        sa.Column("export_format", sa.String(length=16), nullable=False),
        sa.Column("currency", sa.String(length=3), server_default="INR", nullable=False),
        sa.Column("period_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("period_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=24), server_default="pending", nullable=False),
        sa.Column("file_name", sa.String(length=255), nullable=True),
        sa.Column("file_path", sa.String(length=512), nullable=True),
        sa.Column("file_size_bytes", sa.Integer(), nullable=True),
        sa.Column("summary_json", sa.JSON(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "report_type IN ('weekly', 'monthly', 'quarterly', 'yearly')",
            name=op.f("ck_financial_reports_report_type_valid"),
        ),
        sa.CheckConstraint(
            "export_format IN ('pdf', 'csv', 'json')",
            name=op.f("ck_financial_reports_report_format_valid"),
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'processing', 'completed', 'failed')",
            name=op.f("ck_financial_reports_report_status_valid"),
        ),
        sa.CheckConstraint(
            "length(currency) = 3",
            name=op.f("ck_financial_reports_report_currency_iso_length"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_financial_reports_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_financial_reports")),
    )
    op.create_index(
        "ix_financial_reports_user_created",
        "financial_reports",
        ["user_id", "created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_financial_reports_user_id"),
        "financial_reports",
        ["user_id"],
        unique=False,
    )


def downgrade() -> None:
    """Drop Milestone 5 tables in reverse order."""
    op.drop_index(op.f("ix_financial_reports_user_id"), table_name="financial_reports")
    op.drop_index("ix_financial_reports_user_created", table_name="financial_reports")
    op.drop_table("financial_reports")

    op.drop_index(op.f("ix_financial_insights_user_id"), table_name="financial_insights")
    op.drop_index("ix_financial_insights_user_status_created", table_name="financial_insights")
    op.drop_table("financial_insights")

    op.drop_index(
        op.f("ix_financial_health_snapshots_user_id"),
        table_name="financial_health_snapshots",
    )
    op.drop_index("ix_health_snapshots_user_curr_month", table_name="financial_health_snapshots")
    op.drop_table("financial_health_snapshots")
