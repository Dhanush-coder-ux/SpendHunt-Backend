"""SQLAlchemy 2.x ORM models for Investment, InvestmentTransaction, and InvestmentValuation."""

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
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import MONEY_NUMERIC, Base, TimestampMixin, UUIDPrimaryKeyMixin

_QTY_NUMERIC = Numeric(precision=18, scale=6, asdecimal=True)
_PRICE_NUMERIC = Numeric(precision=18, scale=4, asdecimal=True)


class Investment(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Tracked investment holding separate from cash bank accounts."""

    __tablename__ = "investments"
    __table_args__ = (
        Index("ix_investments_user_status", "user_id", "status"),
        CheckConstraint(
            "asset_type IN ('stocks', 'mutual_funds', 'sip', 'gold', "
            "'fixed_deposit', 'bonds', 'other')",
            name="investment_asset_type_valid",
        ),
        CheckConstraint("quantity >= 0", name="investment_quantity_non_negative"),
        CheckConstraint("average_purchase_price >= 0", name="investment_avg_price_non_negative"),
        CheckConstraint("invested_amount >= 0", name="investment_invested_non_negative"),
        CheckConstraint("current_value >= 0", name="investment_current_val_non_negative"),
        CheckConstraint("length(currency) = 3", name="investment_currency_iso_length"),
        CheckConstraint("status IN ('active', 'archived')", name="investment_status_valid"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    asset_type: Mapped[str] = mapped_column(String(32), nullable=False)
    symbol: Mapped[str | None] = mapped_column(String(32), nullable=True)
    quantity: Mapped[Decimal] = mapped_column(_QTY_NUMERIC, nullable=False)
    average_purchase_price: Mapped[Decimal] = mapped_column(_PRICE_NUMERIC, nullable=False)
    invested_amount: Mapped[Decimal] = mapped_column(MONEY_NUMERIC, nullable=False)
    current_value: Mapped[Decimal] = mapped_column(MONEY_NUMERIC, nullable=False)
    realized_pnl: Mapped[Decimal] = mapped_column(
        MONEY_NUMERIC, default=Decimal("0.00"), server_default="0.00", nullable=False
    )
    currency: Mapped[str] = mapped_column(
        String(3), default="INR", server_default="INR", nullable=False
    )
    purchase_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        String(24), default="active", server_default="active", nullable=False
    )

    transactions: Mapped[list["InvestmentTransaction"]] = relationship(
        "InvestmentTransaction",
        back_populates="investment",
        cascade="all, delete-orphan",
        order_by="InvestmentTransaction.transaction_date.desc()",
    )
    valuations: Mapped[list["InvestmentValuation"]] = relationship(
        "InvestmentValuation",
        back_populates="investment",
        cascade="all, delete-orphan",
        order_by="InvestmentValuation.valuation_date.desc()",
    )


class InvestmentTransaction(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Investment buy, sell, SIP, or dividend event without modifying cash accounts."""

    __tablename__ = "investment_transactions"
    __table_args__ = (
        Index("ix_inv_tx_inv_date", "investment_id", "transaction_date"),
        CheckConstraint(
            "transaction_type IN ('buy', 'sell', 'sip', 'dividend', 'split', 'adjustment')",
            name="inv_tx_type_valid",
        ),
        CheckConstraint("quantity >= 0", name="inv_tx_qty_non_negative"),
        CheckConstraint("unit_price >= 0", name="inv_tx_price_non_negative"),
        CheckConstraint("amount >= 0", name="inv_tx_amount_non_negative"),
    )

    investment_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("investments.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    transaction_type: Mapped[str] = mapped_column(String(24), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(_QTY_NUMERIC, nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(_PRICE_NUMERIC, nullable=False)
    amount: Mapped[Decimal] = mapped_column(MONEY_NUMERIC, nullable=False)
    realized_pnl: Mapped[Decimal | None] = mapped_column(MONEY_NUMERIC, nullable=True)
    transaction_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    investment: Mapped["Investment"] = relationship("Investment", back_populates="transactions")


class InvestmentValuation(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Append-only historical valuation snapshot for an Investment."""

    __tablename__ = "investment_valuations"
    __table_args__ = (
        Index("ix_inv_valuations_inv_date", "investment_id", "valuation_date"),
        CheckConstraint("quantity >= 0", name="inv_val_qty_non_negative"),
        CheckConstraint("unit_price >= 0", name="inv_val_price_non_negative"),
        CheckConstraint("total_value >= 0", name="inv_val_total_non_negative"),
        CheckConstraint(
            "source IN ('user_provided', 'market_provider', 'initial')",
            name="inv_val_source_valid",
        ),
    )

    investment_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("investments.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    valuation_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(_QTY_NUMERIC, nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(_PRICE_NUMERIC, nullable=False)
    total_value: Mapped[Decimal] = mapped_column(MONEY_NUMERIC, nullable=False)
    source: Mapped[str] = mapped_column(
        String(32), default="user_provided", server_default="user_provided", nullable=False
    )

    investment: Mapped["Investment"] = relationship("Investment", back_populates="valuations")
