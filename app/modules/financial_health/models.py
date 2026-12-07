"""SQLAlchemy 2.x ORM model for FinancialHealthSnapshot."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class FinancialHealthSnapshot(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Monthly persisted snapshot of a user's transparent financial health score."""

    __tablename__ = "financial_health_snapshots"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "currency",
            "snapshot_month",
            name="uq_health_snapshot_user_curr_month",
        ),
        Index(
            "ix_health_snapshots_user_curr_month",
            "user_id",
            "currency",
            "snapshot_month",
        ),
        CheckConstraint(
            "overall_score IS NULL OR (overall_score >= 0 AND overall_score <= 100)",
            name="health_score_range_valid",
        ),
        CheckConstraint(
            "status IN ('computed', 'insufficient_data')",
            name="health_status_valid",
        ),
        CheckConstraint(
            "tier IN ('strong', 'good', 'fair', 'needs_attention', 'insufficient_data')",
            name="health_tier_valid",
        ),
        CheckConstraint("length(currency) = 3", name="health_currency_iso_length"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    currency: Mapped[str] = mapped_column(
        String(3), default="INR", server_default="INR", nullable=False
    )
    snapshot_month: Mapped[str] = mapped_column(String(7), nullable=False)
    overall_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    tier: Mapped[str] = mapped_column(String(32), nullable=False)
    components_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    metrics_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
