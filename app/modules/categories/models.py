"""SQLAlchemy 2.x ORM model for TransactionCategory."""

import uuid

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Index, String, Uuid, text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class TransactionCategory(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """System-seeded or user-custom income/expense transaction category."""

    __tablename__ = "transaction_categories"
    __table_args__ = (
        CheckConstraint(
            "category_type IN ('income', 'expense')",
            name="category_type_valid",
        ),
        CheckConstraint(
            "(is_system = true AND user_id IS NULL) OR (is_system = false AND user_id IS NOT NULL)",
            name="category_system_ownership_consistent",
        ),
        Index(
            "ix_tx_categories_system_unique",
            "name",
            "category_type",
            unique=True,
            sqlite_where=text("user_id IS NULL"),
            postgresql_where=text("user_id IS NULL"),
        ),
        Index(
            "ix_tx_categories_user_unique",
            "user_id",
            "name",
            "category_type",
            unique=True,
            sqlite_where=text("user_id IS NOT NULL"),
            postgresql_where=text("user_id IS NOT NULL"),
        ),
    )

    user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=True,
    )
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    category_type: Mapped[str] = mapped_column(String(16), nullable=False)
    icon: Mapped[str] = mapped_column(String(64), default="tag", server_default="tag")
    color: Mapped[str] = mapped_column(String(16), default="#80775C", server_default="#80775C")
    is_system: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
