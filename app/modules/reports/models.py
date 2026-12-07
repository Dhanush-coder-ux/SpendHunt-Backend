"""SQLAlchemy 2.x ORM model for generated FinancialReport artifacts."""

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
    Text,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class FinancialReport(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Metadata and storage location for an exported financial report."""

    __tablename__ = "financial_reports"
    __table_args__ = (
        Index("ix_financial_reports_user_created", "user_id", "created_at"),
        CheckConstraint(
            "report_type IN ('weekly', 'monthly', 'quarterly', 'yearly')",
            name="report_type_valid",
        ),
        CheckConstraint(
            "export_format IN ('pdf', 'csv', 'json')",
            name="report_format_valid",
        ),
        CheckConstraint(
            "status IN ('pending', 'processing', 'completed', 'failed')",
            name="report_status_valid",
        ),
        CheckConstraint("length(currency) = 3", name="report_currency_iso_length"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    report_type: Mapped[str] = mapped_column(String(24), nullable=False)
    export_format: Mapped[str] = mapped_column(String(16), nullable=False)
    currency: Mapped[str] = mapped_column(
        String(3), default="INR", server_default="INR", nullable=False
    )
    period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(
        String(24), default="pending", server_default="pending", nullable=False
    )
    file_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    file_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    file_size_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    summary_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
