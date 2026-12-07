"""SQLAlchemy 2.x ORM models for SavingsGoal and GoalContribution."""

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import MONEY_NUMERIC, Base, TimestampMixin, UUIDPrimaryKeyMixin


class SavingsGoal(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """User-defined savings target with tracked commitment history."""

    __tablename__ = "savings_goals"
    __table_args__ = (
        Index("ix_savings_goals_user_status", "user_id", "status"),
        CheckConstraint("target_amount > 0", name="savings_target_positive"),
        CheckConstraint("current_amount >= 0", name="savings_current_non_negative"),
        CheckConstraint("length(currency) = 3", name="savings_currency_iso_length"),
        CheckConstraint(
            "status IN ('active', 'completed', 'paused', 'archived')",
            name="savings_status_valid",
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
    target_amount: Mapped[Decimal] = mapped_column(MONEY_NUMERIC, nullable=False)
    current_amount: Mapped[Decimal] = mapped_column(
        MONEY_NUMERIC, default=Decimal("0.00"), server_default="0.00", nullable=False
    )
    currency: Mapped[str] = mapped_column(
        String(3), default="INR", server_default="INR", nullable=False
    )
    target_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    category: Mapped[str] = mapped_column(
        String(64), default="General", server_default="General", nullable=False
    )
    icon_name: Mapped[str] = mapped_column(
        String(64), default="piggyBank", server_default="piggyBank", nullable=False
    )
    status: Mapped[str] = mapped_column(
        String(24), default="active", server_default="active", nullable=False
    )

    contributions: Mapped[list["GoalContribution"]] = relationship(
        "GoalContribution",
        back_populates="goal",
        cascade="all, delete-orphan",
        order_by="GoalContribution.contribution_date.desc()",
    )


class GoalContribution(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Deposit, withdrawal, or adjustment logged against a SavingsGoal."""

    __tablename__ = "savings_contributions"
    __table_args__ = (
        Index("ix_savings_contributions_goal_date", "goal_id", "contribution_date"),
        CheckConstraint("amount > 0", name="contribution_amount_positive"),
        CheckConstraint(
            "contribution_type IN ('deposit', 'withdrawal', 'adjustment')",
            name="contribution_type_valid",
        ),
    )

    goal_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("savings_goals.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    amount: Mapped[Decimal] = mapped_column(MONEY_NUMERIC, nullable=False)
    contribution_type: Mapped[str] = mapped_column(String(24), nullable=False)
    transaction_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("transactions.id", ondelete="SET NULL"),
        nullable=True,
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    contribution_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    goal: Mapped["SavingsGoal"] = relationship("SavingsGoal", back_populates="contributions")
