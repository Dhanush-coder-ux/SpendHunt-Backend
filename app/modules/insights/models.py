"""SQLAlchemy 2.x ORM model for persistent, deduplicated FinancialInsight records."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class FinancialInsight(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Rule-based deterministic financial insight backed by observed metrics."""

    __tablename__ = "financial_insights"
    __table_args__ = (
        UniqueConstraint("user_id", "dedupe_key", name="uq_financial_insights_user_dedupe"),
        Index(
            "ix_financial_insights_user_status_created",
            "user_id",
            "status",
            "created_at",
        ),
        CheckConstraint(
            "severity IN ('info', 'positive', 'warning', 'critical')",
            name="insight_severity_valid",
        ),
        CheckConstraint(
            "status IN ('unread', 'read', 'dismissed')",
            name="insight_status_valid",
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    insight_type: Mapped[str] = mapped_column(String(64), nullable=False)
    severity: Mapped[str] = mapped_column(String(24), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    supporting_metrics: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    period_label: Mapped[str] = mapped_column(String(40), nullable=False)
    period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    dedupe_key: Mapped[str] = mapped_column(String(160), nullable=False)
    status: Mapped[str] = mapped_column(
        String(24), default="unread", server_default="unread", nullable=False
    )
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
