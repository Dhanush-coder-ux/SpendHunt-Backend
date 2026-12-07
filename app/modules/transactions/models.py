"""SQLAlchemy 2.x models for Transactions, Transfers, Double-Entry Ledger & Idempotency."""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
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


class LedgerAccount(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Internal double-entry accounting ledger node (asset, liability, equity, income, expense)."""

    __tablename__ = "ledger_accounts"
    __table_args__ = (
        UniqueConstraint("user_id", "code", "currency", name="uq_ledger_accounts_user_code_curr"),
        CheckConstraint(
            "ledger_type IN ('asset', 'liability', 'equity', 'income', 'expense')",
            name="ledger_type_valid",
        ),
        CheckConstraint("length(currency) = 3", name="ledger_currency_iso_length"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    financial_account_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("financial_accounts.id", ondelete="RESTRICT"),
        unique=True,
        nullable=True,
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    ledger_type: Mapped[str] = mapped_column(String(24), nullable=False)
    currency: Mapped[str] = mapped_column(
        String(3), default="INR", server_default="INR", nullable=False
    )
    is_system: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")


class JournalEntry(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Immutable double-entry accounting journal header."""

    __tablename__ = "journal_entries"
    __table_args__ = (
        Index("ix_journal_entries_user_posted", "user_id", "posted_at"),
        Index("ix_journal_entries_ref", "reference_type", "reference_id"),
        CheckConstraint(
            "reference_type IN "
            "('opening_balance', 'transaction', 'transfer', 'reversal', 'account_closure')",
            name="journal_reference_type_valid",
        ),
        CheckConstraint("status = 'posted'", name="journal_status_immutable_posted"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    reference_type: Mapped[str] = mapped_column(String(32), nullable=False)
    reference_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    reverses_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("journal_entries.id", ondelete="RESTRICT"),
        nullable=True,
    )
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), default="posted", server_default="posted", nullable=False
    )
    posted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    lines: Mapped[list["JournalEntryLine"]] = relationship(
        "JournalEntryLine",
        back_populates="journal_entry",
        cascade="all, delete-orphan",
    )


class JournalEntryLine(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Single debit or credit line inside an immutable JournalEntry."""

    __tablename__ = "journal_entry_lines"
    __table_args__ = (
        Index("ix_journal_lines_ledger_entry", "ledger_account_id", "journal_entry_id"),
        CheckConstraint("debit_amount >= 0", name="debit_non_negative"),
        CheckConstraint("credit_amount >= 0", name="credit_non_negative"),
        CheckConstraint(
            "(debit_amount > 0 AND credit_amount = 0) OR (credit_amount > 0 AND debit_amount = 0)",
            name="single_sided_line",
        ),
        CheckConstraint("length(currency) = 3", name="line_currency_iso_length"),
    )

    journal_entry_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("journal_entries.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    ledger_account_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("ledger_accounts.id", ondelete="RESTRICT"),
        index=True,
        nullable=False,
    )
    debit_amount: Mapped[Decimal] = mapped_column(
        MONEY_NUMERIC, default=Decimal("0.00"), server_default="0.00", nullable=False
    )
    credit_amount: Mapped[Decimal] = mapped_column(
        MONEY_NUMERIC, default=Decimal("0.00"), server_default="0.00", nullable=False
    )
    currency: Mapped[str] = mapped_column(
        String(3), default="INR", server_default="INR", nullable=False
    )

    journal_entry: Mapped["JournalEntry"] = relationship("JournalEntry", back_populates="lines")


class Transfer(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Atomic transfer record between two financial accounts owned by the same user."""

    __tablename__ = "transaction_transfers"
    __table_args__ = (
        Index("ix_transfers_user_created", "user_id", "created_at"),
        CheckConstraint("source_account_id <> destination_account_id", name="distinct_accounts"),
        CheckConstraint("amount > 0", name="transfer_amount_positive"),
        CheckConstraint("length(currency) = 3", name="transfer_currency_iso_length"),
        CheckConstraint("status IN ('completed', 'reversed')", name="transfer_status_valid"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    source_account_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("financial_accounts.id", ondelete="RESTRICT"),
        index=True,
        nullable=False,
    )
    destination_account_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("financial_accounts.id", ondelete="RESTRICT"),
        index=True,
        nullable=False,
    )
    amount: Mapped[Decimal] = mapped_column(MONEY_NUMERIC, nullable=False)
    currency: Mapped[str] = mapped_column(
        String(3), default="INR", server_default="INR", nullable=False
    )
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(
        String(24), default="completed", server_default="completed", nullable=False
    )


class Transaction(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Financial transaction record (income, expense, or transfer)."""

    __tablename__ = "transactions"
    __table_args__ = (
        Index("ix_transactions_user_date", "user_id", "transaction_date"),
        Index("ix_transactions_user_account_date", "user_id", "account_id", "transaction_date"),
        Index("ix_transactions_user_type_date", "user_id", "transaction_type", "transaction_date"),
        Index("ix_transactions_user_category", "user_id", "category_id"),
        CheckConstraint(
            "transaction_type IN ('income', 'expense', 'transfer')",
            name="transaction_type_valid",
        ),
        CheckConstraint("amount > 0", name="transaction_amount_positive"),
        CheckConstraint("length(currency) = 3", name="transaction_currency_iso_length"),
        CheckConstraint("status IN ('posted', 'reversed')", name="transaction_status_valid"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    account_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("financial_accounts.id", ondelete="RESTRICT"),
        index=True,
        nullable=False,
    )
    destination_account_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("financial_accounts.id", ondelete="RESTRICT"),
        nullable=True,
    )
    transfer_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("transaction_transfers.id", ondelete="RESTRICT"),
        nullable=True,
    )
    category_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("transaction_categories.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    transaction_type: Mapped[str] = mapped_column(String(16), nullable=False)
    amount: Mapped[Decimal] = mapped_column(MONEY_NUMERIC, nullable=False)
    currency: Mapped[str] = mapped_column(
        String(3), default="INR", server_default="INR", nullable=False
    )
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    merchant: Mapped[str | None] = mapped_column(String(150), nullable=True)
    transaction_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    reference_number: Mapped[str | None] = mapped_column(String(100), nullable=True)
    status: Mapped[str] = mapped_column(
        String(24), default="posted", server_default="posted", nullable=False
    )
    journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("journal_entries.id", ondelete="RESTRICT"),
        nullable=True,
    )


class IdempotencyRecord(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Stores idempotent financial mutation responses to prevent duplicate execution."""

    __tablename__ = "idempotency_records"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "operation",
            "idempotency_key",
            name="uq_idempotency_user_op_key",
        ),
        Index("ix_idempotency_expires_at", "expires_at"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    operation: Mapped[str] = mapped_column(String(64), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    response_status_code: Mapped[int] = mapped_column(Integer, nullable=False)
    response_body: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    resource_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
