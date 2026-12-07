"""SQLAlchemy 2.x ORM model for FinancialAccount."""

import uuid
from decimal import Decimal

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import MONEY_NUMERIC, Base, TimestampMixin, UUIDPrimaryKeyMixin


class FinancialAccount(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """User-owned financial account (cash, bank, wallet, or credit card liability)."""

    __tablename__ = "financial_accounts"
    __table_args__ = (
        Index("ix_financial_accounts_user_status", "user_id", "status"),
        CheckConstraint(
            "account_type IN ('cash', 'savings', 'current', 'credit_card', 'digital_wallet')",
            name="account_type_valid",
        ),
        CheckConstraint(
            "status IN ('active', 'archived', 'closed')",
            name="account_status_valid",
        ),
        CheckConstraint(
            "length(currency) = 3",
            name="account_currency_iso_length",
        ),
        CheckConstraint(
            "opening_balance >= 0",
            name="opening_balance_non_negative",
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    account_type: Mapped[str] = mapped_column(String(32), nullable=False)
    currency: Mapped[str] = mapped_column(
        String(3), default="INR", server_default="INR", nullable=False
    )
    opening_balance: Mapped[Decimal] = mapped_column(
        MONEY_NUMERIC, default=Decimal("0.00"), server_default="0.00", nullable=False
    )
    # Transactional projection maintained atomically with double-entry ledger postings.
    # For asset accounts: >= 0. For credit_card liabilities: <= 0 when debt is owed.
    current_balance: Mapped[Decimal] = mapped_column(
        MONEY_NUMERIC, default=Decimal("0.00"), server_default="0.00", nullable=False
    )
    status: Mapped[str] = mapped_column(
        String(24), default="active", server_default="active", nullable=False
    )
    account_number_last_four: Mapped[str | None] = mapped_column(String(10), nullable=True)
    institution: Mapped[str | None] = mapped_column(String(120), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
