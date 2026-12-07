"""SQLAlchemy 2.x ORM models for Subscription and RecurringPayment."""

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import MONEY_NUMERIC, Base, TimestampMixin, UUIDPrimaryKeyMixin


class Subscription(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Recurring subscription schedule (never auto-debits financial accounts)."""

    __tablename__ = "subscriptions"
    __table_args__ = (
        Index("ix_subscriptions_user_status_next", "user_id", "status", "next_billing_date"),
        CheckConstraint("amount > 0", name="subscription_amount_positive"),
        CheckConstraint(
            "billing_cycle IN ('daily', 'weekly', 'monthly', 'quarterly', 'yearly', 'custom')",
            name="subscription_billing_cycle_valid",
        ),
        CheckConstraint("billing_interval >= 1", name="subscription_interval_positive"),
        CheckConstraint("length(currency) = 3", name="subscription_currency_iso_length"),
        CheckConstraint(
            "status IN ('active', 'paused', 'cancelled')",
            name="subscription_status_valid",
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    amount: Mapped[Decimal] = mapped_column(MONEY_NUMERIC, nullable=False)
    currency: Mapped[str] = mapped_column(
        String(3), default="INR", server_default="INR", nullable=False
    )
    billing_cycle: Mapped[str] = mapped_column(String(24), nullable=False)
    billing_interval: Mapped[int] = mapped_column(
        Integer, default=1, server_default="1", nullable=False
    )
    start_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    next_billing_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    category_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("transaction_categories.id", ondelete="SET NULL"),
        nullable=True,
    )
    account_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("financial_accounts.id", ondelete="SET NULL"),
        nullable=True,
    )
    status: Mapped[str] = mapped_column(
        String(24), default="active", server_default="active", nullable=False
    )
    reminder_enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")

    occurrences: Mapped[list["RecurringPayment"]] = relationship(
        "RecurringPayment",
        back_populates="subscription",
        cascade="all, delete-orphan",
        order_by="RecurringPayment.next_occurrence.desc()",
    )


class RecurringPayment(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Scheduled recurring occurrence/reminder record (never auto-debits accounts)."""

    __tablename__ = "recurring_payments"
    __table_args__ = (
        UniqueConstraint(
            "subscription_id",
            "next_occurrence",
            name="uq_recurring_payment_sub_occurrence",
        ),
        Index("ix_recurring_payments_user_next", "user_id", "next_occurrence"),
        CheckConstraint("amount > 0", name="recurring_amount_positive"),
        CheckConstraint("length(currency) = 3", name="recurring_currency_iso_length"),
        CheckConstraint(
            "status IN ('pending', 'reminded', 'completed', 'skipped')",
            name="recurring_status_valid",
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    subscription_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("subscriptions.id", ondelete="CASCADE"),
        index=True,
        nullable=True,
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    amount: Mapped[Decimal] = mapped_column(MONEY_NUMERIC, nullable=False)
    currency: Mapped[str] = mapped_column(
        String(3), default="INR", server_default="INR", nullable=False
    )
    recurrence_rule: Mapped[str] = mapped_column(String(64), nullable=False)
    next_occurrence: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_occurrence: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(
        String(24), default="pending", server_default="pending", nullable=False
    )
    transaction_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("transactions.id", ondelete="SET NULL"),
        nullable=True,
    )

    subscription: Mapped["Subscription | None"] = relationship(
        "Subscription", back_populates="occurrences"
    )
