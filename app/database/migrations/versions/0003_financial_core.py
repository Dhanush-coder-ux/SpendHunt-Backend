"""Add financial core engine tables, double-entry ledger, idempotency, and audit logs.

Revision ID: 0003_financial_core
Revises: 0002_auth_and_users
Create Date: 2026-12-05
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from app.modules.categories.defaults import DEFAULT_SYSTEM_CATEGORIES

# revision identifiers, used by Alembic.
revision: str = "0003_financial_core"
down_revision: str | Sequence[str] | None = "0002_auth_and_users"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create financial accounts, categories, transactions, transfers, ledger, and audit tables."""
    op.create_table(
        "financial_accounts",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("account_type", sa.String(length=32), nullable=False),
        sa.Column("currency", sa.String(length=3), server_default="INR", nullable=False),
        sa.Column(
            "opening_balance", sa.Numeric(precision=18, scale=2), server_default="0.00", nullable=False
        ),
        sa.Column(
            "current_balance", sa.Numeric(precision=18, scale=2), server_default="0.00", nullable=False
        ),
        sa.Column("status", sa.String(length=24), server_default="active", nullable=False),
        sa.Column("account_number_last_four", sa.String(length=10), nullable=True),
        sa.Column("institution", sa.String(length=120), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "account_type IN ('cash', 'savings', 'current', 'credit_card', 'digital_wallet')",
            name=op.f("ck_financial_accounts_account_type_valid"),
        ),
        sa.CheckConstraint(
            "status IN ('active', 'archived', 'closed')",
            name=op.f("ck_financial_accounts_account_status_valid"),
        ),
        sa.CheckConstraint(
            "length(currency) = 3",
            name=op.f("ck_financial_accounts_account_currency_iso_length"),
        ),
        sa.CheckConstraint(
            "opening_balance >= 0",
            name=op.f("ck_financial_accounts_opening_balance_non_negative"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_financial_accounts_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_financial_accounts")),
    )
    op.create_index(
        op.f("ix_financial_accounts_user_id"), "financial_accounts", ["user_id"], unique=False
    )
    op.create_index(
        "ix_financial_accounts_user_status",
        "financial_accounts",
        ["user_id", "status"],
        unique=False,
    )

    op.create_table(
        "transaction_categories",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("category_type", sa.String(length=16), nullable=False),
        sa.Column("icon", sa.String(length=64), server_default="tag", nullable=False),
        sa.Column("color", sa.String(length=16), server_default="#80775C", nullable=False),
        sa.Column("is_system", sa.Boolean(), server_default="false", nullable=False),
        sa.CheckConstraint(
            "category_type IN ('income', 'expense')",
            name=op.f("ck_transaction_categories_category_type_valid"),
        ),
        sa.CheckConstraint(
            "(is_system = true AND user_id IS NULL) OR (is_system = false AND user_id IS NOT NULL)",
            name=op.f("ck_transaction_categories_category_system_ownership_consistent"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_transaction_categories_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_transaction_categories")),
    )
    op.create_index(
        op.f("ix_transaction_categories_user_id"),
        "transaction_categories",
        ["user_id"],
        unique=False,
    )
    op.create_index(
        "ix_tx_categories_system_unique",
        "transaction_categories",
        ["name", "category_type"],
        unique=True,
        sqlite_where=sa.text("user_id IS NULL"),
        postgresql_where=sa.text("user_id IS NULL"),
    )
    op.create_index(
        "ix_tx_categories_user_unique",
        "transaction_categories",
        ["user_id", "name", "category_type"],
        unique=True,
        sqlite_where=sa.text("user_id IS NOT NULL"),
        postgresql_where=sa.text("user_id IS NOT NULL"),
    )

    op.create_table(
        "ledger_accounts",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("financial_account_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column("ledger_type", sa.String(length=24), nullable=False),
        sa.Column("currency", sa.String(length=3), server_default="INR", nullable=False),
        sa.Column("is_system", sa.Boolean(), server_default="false", nullable=False),
        sa.CheckConstraint(
            "ledger_type IN ('asset', 'liability', 'equity', 'income', 'expense')",
            name=op.f("ck_ledger_accounts_ledger_type_valid"),
        ),
        sa.CheckConstraint(
            "length(currency) = 3",
            name=op.f("ck_ledger_accounts_ledger_currency_iso_length"),
        ),
        sa.ForeignKeyConstraint(
            ["financial_account_id"],
            ["financial_accounts.id"],
            name=op.f("fk_ledger_accounts_financial_account_id_financial_accounts"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_ledger_accounts_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ledger_accounts")),
        sa.UniqueConstraint("financial_account_id", name=op.f("uq_ledger_accounts_financial_account_id")),
        sa.UniqueConstraint(
            "user_id", "code", "currency", name="uq_ledger_accounts_user_code_curr"
        ),
    )
    op.create_index(op.f("ix_ledger_accounts_user_id"), "ledger_accounts", ["user_id"], unique=False)

    op.create_table(
        "journal_entries",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("reference_type", sa.String(length=32), nullable=False),
        sa.Column("reference_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("reverses_entry_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("description", sa.String(length=255), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="posted", nullable=False),
        sa.Column("posted_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "reference_type IN "
            "('opening_balance', 'transaction', 'transfer', 'reversal', 'account_closure')",
            name=op.f("ck_journal_entries_journal_reference_type_valid"),
        ),
        sa.CheckConstraint(
            "status = 'posted'",
            name=op.f("ck_journal_entries_journal_status_immutable_posted"),
        ),
        sa.ForeignKeyConstraint(
            ["reverses_entry_id"],
            ["journal_entries.id"],
            name=op.f("fk_journal_entries_reverses_entry_id_journal_entries"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_journal_entries_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_journal_entries")),
    )
    op.create_index(
        "ix_journal_entries_ref",
        "journal_entries",
        ["reference_type", "reference_id"],
        unique=False,
    )
    op.create_index(op.f("ix_journal_entries_user_id"), "journal_entries", ["user_id"], unique=False)
    op.create_index(
        "ix_journal_entries_user_posted",
        "journal_entries",
        ["user_id", "posted_at"],
        unique=False,
    )

    op.create_table(
        "journal_entry_lines",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("journal_entry_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("ledger_account_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "debit_amount", sa.Numeric(precision=18, scale=2), server_default="0.00", nullable=False
        ),
        sa.Column(
            "credit_amount", sa.Numeric(precision=18, scale=2), server_default="0.00", nullable=False
        ),
        sa.Column("currency", sa.String(length=3), server_default="INR", nullable=False),
        sa.CheckConstraint(
            "debit_amount >= 0",
            name=op.f("ck_journal_entry_lines_debit_non_negative"),
        ),
        sa.CheckConstraint(
            "credit_amount >= 0",
            name=op.f("ck_journal_entry_lines_credit_non_negative"),
        ),
        sa.CheckConstraint(
            "(debit_amount > 0 AND credit_amount = 0) OR (credit_amount > 0 AND debit_amount = 0)",
            name=op.f("ck_journal_entry_lines_single_sided_line"),
        ),
        sa.CheckConstraint(
            "length(currency) = 3",
            name=op.f("ck_journal_entry_lines_line_currency_iso_length"),
        ),
        sa.ForeignKeyConstraint(
            ["journal_entry_id"],
            ["journal_entries.id"],
            name=op.f("fk_journal_entry_lines_journal_entry_id_journal_entries"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["ledger_account_id"],
            ["ledger_accounts.id"],
            name=op.f("fk_journal_entry_lines_ledger_account_id_ledger_accounts"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_journal_entry_lines")),
    )
    op.create_index(
        op.f("ix_journal_entry_lines_journal_entry_id"),
        "journal_entry_lines",
        ["journal_entry_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_journal_entry_lines_ledger_account_id"),
        "journal_entry_lines",
        ["ledger_account_id"],
        unique=False,
    )
    op.create_index(
        "ix_journal_lines_ledger_entry",
        "journal_entry_lines",
        ["ledger_account_id", "journal_entry_id"],
        unique=False,
    )

    op.create_table(
        "transaction_transfers",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("source_account_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("destination_account_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("currency", sa.String(length=3), server_default="INR", nullable=False),
        sa.Column("description", sa.String(length=255), nullable=False),
        sa.Column("status", sa.String(length=24), server_default="completed", nullable=False),
        sa.CheckConstraint(
            "source_account_id <> destination_account_id",
            name=op.f("ck_transaction_transfers_distinct_accounts"),
        ),
        sa.CheckConstraint(
            "amount > 0",
            name=op.f("ck_transaction_transfers_transfer_amount_positive"),
        ),
        sa.CheckConstraint(
            "length(currency) = 3",
            name=op.f("ck_transaction_transfers_transfer_currency_iso_length"),
        ),
        sa.CheckConstraint(
            "status IN ('completed', 'reversed')",
            name=op.f("ck_transaction_transfers_transfer_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["destination_account_id"],
            ["financial_accounts.id"],
            name=op.f("fk_transaction_transfers_destination_account_id_financial_accounts"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["source_account_id"],
            ["financial_accounts.id"],
            name=op.f("fk_transaction_transfers_source_account_id_financial_accounts"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_transaction_transfers_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_transaction_transfers")),
    )
    op.create_index(
        op.f("ix_transaction_transfers_destination_account_id"),
        "transaction_transfers",
        ["destination_account_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_transaction_transfers_source_account_id"),
        "transaction_transfers",
        ["source_account_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_transaction_transfers_user_id"),
        "transaction_transfers",
        ["user_id"],
        unique=False,
    )
    op.create_index(
        "ix_transfers_user_created",
        "transaction_transfers",
        ["user_id", "created_at"],
        unique=False,
    )

    op.create_table(
        "transactions",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("account_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("destination_account_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("transfer_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("category_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("transaction_type", sa.String(length=16), nullable=False),
        sa.Column("amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("currency", sa.String(length=3), server_default="INR", nullable=False),
        sa.Column("description", sa.String(length=255), nullable=False),
        sa.Column("merchant", sa.String(length=150), nullable=True),
        sa.Column("transaction_date", sa.DateTime(timezone=True), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("reference_number", sa.String(length=100), nullable=True),
        sa.Column("status", sa.String(length=24), server_default="posted", nullable=False),
        sa.Column("journal_entry_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.CheckConstraint(
            "transaction_type IN ('income', 'expense', 'transfer')",
            name=op.f("ck_transactions_transaction_type_valid"),
        ),
        sa.CheckConstraint(
            "amount > 0",
            name=op.f("ck_transactions_transaction_amount_positive"),
        ),
        sa.CheckConstraint(
            "length(currency) = 3",
            name=op.f("ck_transactions_transaction_currency_iso_length"),
        ),
        sa.CheckConstraint(
            "status IN ('posted', 'reversed')",
            name=op.f("ck_transactions_transaction_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["financial_accounts.id"],
            name=op.f("fk_transactions_account_id_financial_accounts"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["category_id"],
            ["transaction_categories.id"],
            name=op.f("fk_transactions_category_id_transaction_categories"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["destination_account_id"],
            ["financial_accounts.id"],
            name=op.f("fk_transactions_destination_account_id_financial_accounts"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["journal_entry_id"],
            ["journal_entries.id"],
            name=op.f("fk_transactions_journal_entry_id_journal_entries"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["transfer_id"],
            ["transaction_transfers.id"],
            name=op.f("fk_transactions_transfer_id_transaction_transfers"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_transactions_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_transactions")),
    )
    op.create_index(op.f("ix_transactions_account_id"), "transactions", ["account_id"], unique=False)
    op.create_index(
        op.f("ix_transactions_category_id"), "transactions", ["category_id"], unique=False
    )
    op.create_index(op.f("ix_transactions_user_id"), "transactions", ["user_id"], unique=False)
    op.create_index(
        "ix_transactions_user_account_date",
        "transactions",
        ["user_id", "account_id", "transaction_date"],
        unique=False,
    )
    op.create_index(
        "ix_transactions_user_category",
        "transactions",
        ["user_id", "category_id"],
        unique=False,
    )
    op.create_index(
        "ix_transactions_user_date",
        "transactions",
        ["user_id", "transaction_date"],
        unique=False,
    )
    op.create_index(
        "ix_transactions_user_type_date",
        "transactions",
        ["user_id", "transaction_type", "transaction_date"],
        unique=False,
    )

    op.create_table(
        "idempotency_records",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("operation", sa.String(length=64), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("response_status_code", sa.Integer(), nullable=False),
        sa.Column("response_body", sa.JSON(), nullable=False),
        sa.Column("resource_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_idempotency_records_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_idempotency_records")),
        sa.UniqueConstraint(
            "user_id",
            "operation",
            "idempotency_key",
            name="uq_idempotency_user_op_key",
        ),
    )
    op.create_index(
        "ix_idempotency_expires_at", "idempotency_records", ["expires_at"], unique=False
    )
    op.create_index(
        op.f("ix_idempotency_records_user_id"),
        "idempotency_records",
        ["user_id"],
        unique=False,
    )

    op.create_table(
        "audit_logs",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("action", sa.String(length=100), nullable=False),
        sa.Column("entity_type", sa.String(length=64), nullable=False),
        sa.Column("entity_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("request_id", sa.String(length=64), nullable=True),
        sa.Column("ip_address", sa.String(length=64), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_audit_logs_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_audit_logs")),
    )
    op.create_index(op.f("ix_audit_logs_action"), "audit_logs", ["action"], unique=False)
    op.create_index(
        "ix_audit_logs_entity", "audit_logs", ["entity_type", "entity_id"], unique=False
    )
    op.create_index(
        "ix_audit_logs_user_created", "audit_logs", ["user_id", "created_at"], unique=False
    )
    op.create_index(op.f("ix_audit_logs_user_id"), "audit_logs", ["user_id"], unique=False)

    # Seed global Indian personal finance system categories
    categories_table = sa.table(
        "transaction_categories",
        sa.column("id", sa.Uuid(as_uuid=True)),
        sa.column("user_id", sa.Uuid(as_uuid=True)),
        sa.column("name", sa.String(length=80)),
        sa.column("category_type", sa.String(length=16)),
        sa.column("icon", sa.String(length=64)),
        sa.column("color", sa.String(length=16)),
        sa.column("is_system", sa.Boolean()),
    )
    op.bulk_insert(
        categories_table,
        [
            {
                "id": cat.id,
                "user_id": None,
                "name": cat.name,
                "category_type": cat.category_type,
                "icon": cat.icon,
                "color": cat.color,
                "is_system": True,
            }
            for cat in DEFAULT_SYSTEM_CATEGORIES
        ],
    )


def downgrade() -> None:
    """Drop financial core tables in reverse dependency order."""
    op.drop_index(op.f("ix_audit_logs_user_id"), table_name="audit_logs")
    op.drop_index("ix_audit_logs_user_created", table_name="audit_logs")
    op.drop_index("ix_audit_logs_entity", table_name="audit_logs")
    op.drop_index(op.f("ix_audit_logs_action"), table_name="audit_logs")
    op.drop_table("audit_logs")

    op.drop_index(op.f("ix_idempotency_records_user_id"), table_name="idempotency_records")
    op.drop_index("ix_idempotency_expires_at", table_name="idempotency_records")
    op.drop_table("idempotency_records")

    op.drop_index("ix_transactions_user_type_date", table_name="transactions")
    op.drop_index("ix_transactions_user_date", table_name="transactions")
    op.drop_index("ix_transactions_user_category", table_name="transactions")
    op.drop_index("ix_transactions_user_account_date", table_name="transactions")
    op.drop_index(op.f("ix_transactions_user_id"), table_name="transactions")
    op.drop_index(op.f("ix_transactions_category_id"), table_name="transactions")
    op.drop_index(op.f("ix_transactions_account_id"), table_name="transactions")
    op.drop_table("transactions")

    op.drop_index("ix_transfers_user_created", table_name="transaction_transfers")
    op.drop_index(op.f("ix_transaction_transfers_user_id"), table_name="transaction_transfers")
    op.drop_index(
        op.f("ix_transaction_transfers_source_account_id"), table_name="transaction_transfers"
    )
    op.drop_index(
        op.f("ix_transaction_transfers_destination_account_id"), table_name="transaction_transfers"
    )
    op.drop_table("transaction_transfers")

    op.drop_index("ix_journal_lines_ledger_entry", table_name="journal_entry_lines")
    op.drop_index(
        op.f("ix_journal_entry_lines_ledger_account_id"), table_name="journal_entry_lines"
    )
    op.drop_index(
        op.f("ix_journal_entry_lines_journal_entry_id"), table_name="journal_entry_lines"
    )
    op.drop_table("journal_entry_lines")

    op.drop_index("ix_journal_entries_user_posted", table_name="journal_entries")
    op.drop_index(op.f("ix_journal_entries_user_id"), table_name="journal_entries")
    op.drop_index("ix_journal_entries_ref", table_name="journal_entries")
    op.drop_table("journal_entries")

    op.drop_index(op.f("ix_ledger_accounts_user_id"), table_name="ledger_accounts")
    op.drop_table("ledger_accounts")

    op.drop_index("ix_tx_categories_user_unique", table_name="transaction_categories")
    op.drop_index("ix_tx_categories_system_unique", table_name="transaction_categories")
    op.drop_index(op.f("ix_transaction_categories_user_id"), table_name="transaction_categories")
    op.drop_table("transaction_categories")

    op.drop_index("ix_financial_accounts_user_status", table_name="financial_accounts")
    op.drop_index(op.f("ix_financial_accounts_user_id"), table_name="financial_accounts")
    op.drop_table("financial_accounts")
