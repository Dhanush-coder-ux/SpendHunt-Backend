"""SQLAlchemy 2.x ORM models for Budget and BudgetCategory."""

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import MONEY_NUMERIC, Base, TimestampMixin, UUIDPrimaryKeyMixin


class Budget(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Spending budget over an explicit UTC date window and currency."""

    __tablename__ = "budgets"
    __table_args__ = (
        Index("ix_budgets_user_status_dates", "user_id", "status", "start_date", "end_date"),
        CheckConstraint("total_amount > 0", name="budget_total_positive"),
        CheckConstraint(
            "budget_type IN ('monthly', 'weekly', 'custom')",
            name="budget_type_valid",
        ),
        CheckConstraint(
            "status IN ('active', 'paused', 'archived')",
            name="budget_status_valid",
        ),
        CheckConstraint(
            "alert_threshold > 0 AND alert_threshold <= 1",
            name="budget_alert_threshold_valid",
        ),
        CheckConstraint("length(currency) = 3", name="budget_currency_iso_length"),
        CheckConstraint("end_date >= start_date", name="budget_date_range_valid"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    total_amount: Mapped[Decimal] = mapped_column(MONEY_NUMERIC, nullable=False)
    currency: Mapped[str] = mapped_column(
        String(3), default="INR", server_default="INR", nullable=False
    )
    budget_type: Mapped[str] = mapped_column(
        String(24), default="monthly", server_default="monthly", nullable=False
    )
    start_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    alert_threshold: Mapped[Decimal] = mapped_column(
        Numeric(precision=5, scale=4, asdecimal=True),
        default=Decimal("0.8000"),
        server_default="0.8000",
        nullable=False,
    )
    status: Mapped[str] = mapped_column(
        String(24), default="active", server_default="active", nullable=False
    )

    category_allocations: Mapped[list["BudgetCategory"]] = relationship(
        "BudgetCategory",
        back_populates="budget",
        cascade="all, delete-orphan",
    )


class BudgetCategory(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Per-category spending allocation inside a Budget."""

    __tablename__ = "budget_categories"
    __table_args__ = (
        UniqueConstraint("budget_id", "category_id", name="uq_budget_categories_budget_cat"),
        CheckConstraint("allocated_amount > 0", name="allocated_amount_positive"),
    )

    budget_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("budgets.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    category_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("transaction_categories.id", ondelete="RESTRICT"),
        index=True,
        nullable=False,
    )
    allocated_amount: Mapped[Decimal] = mapped_column(MONEY_NUMERIC, nullable=False)

    budget: Mapped["Budget"] = relationship("Budget", back_populates="category_allocations")
