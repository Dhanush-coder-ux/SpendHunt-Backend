"""SQLAlchemy 2.x ORM models for Loan, LoanInstallment, and LoanPayment."""

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import MONEY_NUMERIC, Base, TimestampMixin, UUIDPrimaryKeyMixin


class Loan(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Loan liability with amortization schedule and Decimal EMI."""

    __tablename__ = "loans"
    __table_args__ = (
        Index("ix_loans_user_status", "user_id", "status"),
        CheckConstraint(
            "loan_type IN ('personal', 'home', 'vehicle', 'education', 'credit_card', 'other')",
            name="loan_type_valid",
        ),
        CheckConstraint(
            "interest_type IN ('reducing_balance', 'flat_rate')",
            name="loan_interest_type_valid",
        ),
        CheckConstraint("principal_amount > 0", name="loan_principal_positive"),
        CheckConstraint("outstanding_principal >= 0", name="loan_outstanding_non_negative"),
        CheckConstraint("annual_interest_rate >= 0", name="loan_rate_non_negative"),
        CheckConstraint("tenure_months > 0", name="loan_tenure_positive"),
        CheckConstraint("emi_amount > 0", name="loan_emi_positive"),
        CheckConstraint("length(currency) = 3", name="loan_currency_iso_length"),
        CheckConstraint("status IN ('active', 'closed', 'defaulted')", name="loan_status_valid"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    loan_type: Mapped[str] = mapped_column(String(32), nullable=False)
    lender: Mapped[str] = mapped_column(
        String(120), default="Bank", server_default="Bank", nullable=False
    )
    principal_amount: Mapped[Decimal] = mapped_column(MONEY_NUMERIC, nullable=False)
    outstanding_principal: Mapped[Decimal] = mapped_column(MONEY_NUMERIC, nullable=False)
    annual_interest_rate: Mapped[Decimal] = mapped_column(
        Numeric(precision=8, scale=4, asdecimal=True), nullable=False
    )
    interest_type: Mapped[str] = mapped_column(
        String(24), default="reducing_balance", server_default="reducing_balance", nullable=False
    )
    tenure_months: Mapped[int] = mapped_column(Integer, nullable=False)
    emi_amount: Mapped[Decimal] = mapped_column(MONEY_NUMERIC, nullable=False)
    start_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    next_payment_date: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    currency: Mapped[str] = mapped_column(
        String(3), default="INR", server_default="INR", nullable=False
    )
    status: Mapped[str] = mapped_column(
        String(24), default="active", server_default="active", nullable=False
    )

    installments: Mapped[list["LoanInstallment"]] = relationship(
        "LoanInstallment",
        back_populates="loan",
        cascade="all, delete-orphan",
        order_by="LoanInstallment.installment_number.asc()",
    )
    payments: Mapped[list["LoanPayment"]] = relationship(
        "LoanPayment",
        back_populates="loan",
        cascade="all, delete-orphan",
        order_by="LoanPayment.payment_date.desc()",
    )


class LoanInstallment(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Scheduled monthly amortization installment for a Loan."""

    __tablename__ = "loan_installments"
    __table_args__ = (
        UniqueConstraint("loan_id", "installment_number", name="uq_loan_installment_number"),
        Index("ix_loan_installments_due_status", "loan_id", "status", "due_date"),
        CheckConstraint("installment_number >= 1", name="installment_num_positive"),
        CheckConstraint("principal_component >= 0", name="installment_principal_non_negative"),
        CheckConstraint("interest_component >= 0", name="installment_interest_non_negative"),
        CheckConstraint("total_amount > 0", name="installment_total_positive"),
        CheckConstraint("paid_amount >= 0", name="installment_paid_non_negative"),
        CheckConstraint("remaining_principal >= 0", name="installment_remaining_non_negative"),
        CheckConstraint(
            "status IN ('pending', 'partial', 'paid', 'overdue')",
            name="installment_status_valid",
        ),
    )

    loan_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("loans.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    installment_number: Mapped[int] = mapped_column(Integer, nullable=False)
    due_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    principal_component: Mapped[Decimal] = mapped_column(MONEY_NUMERIC, nullable=False)
    interest_component: Mapped[Decimal] = mapped_column(MONEY_NUMERIC, nullable=False)
    total_amount: Mapped[Decimal] = mapped_column(MONEY_NUMERIC, nullable=False)
    paid_amount: Mapped[Decimal] = mapped_column(
        MONEY_NUMERIC, default=Decimal("0.00"), server_default="0.00", nullable=False
    )
    remaining_principal: Mapped[Decimal] = mapped_column(MONEY_NUMERIC, nullable=False)
    status: Mapped[str] = mapped_column(
        String(24), default="pending", server_default="pending", nullable=False
    )

    loan: Mapped["Loan"] = relationship("Loan", back_populates="installments")


class LoanPayment(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Recorded loan repayment linked to real transaction outflow when paid from an account."""

    __tablename__ = "loan_payments"
    __table_args__ = (
        Index("ix_loan_payments_loan_date", "loan_id", "payment_date"),
        CheckConstraint("amount > 0", name="loan_payment_amount_positive"),
        CheckConstraint("principal_paid >= 0", name="loan_payment_principal_non_negative"),
        CheckConstraint("interest_paid >= 0", name="loan_payment_interest_non_negative"),
        CheckConstraint(
            "payment_status IN ('completed', 'partial')",
            name="loan_payment_status_valid",
        ),
    )

    loan_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("loans.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    installment_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("loan_installments.id", ondelete="SET NULL"),
        nullable=True,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    amount: Mapped[Decimal] = mapped_column(MONEY_NUMERIC, nullable=False)
    principal_paid: Mapped[Decimal] = mapped_column(MONEY_NUMERIC, nullable=False)
    interest_paid: Mapped[Decimal] = mapped_column(MONEY_NUMERIC, nullable=False)
    payment_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    payment_status: Mapped[str] = mapped_column(
        String(24), default="completed", server_default="completed", nullable=False
    )
    transaction_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("transactions.id", ondelete="SET NULL"),
        nullable=True,
    )

    loan: Mapped["Loan"] = relationship("Loan", back_populates="payments")
