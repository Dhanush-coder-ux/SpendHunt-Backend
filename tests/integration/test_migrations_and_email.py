"""Integration tests for Alembic upgrade/downgrade and Email provider contracts."""

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from app.config import Settings
from app.core.exceptions import ExternalServiceError
from app.integrations.email import EmailMessage, UnconfiguredEmailProvider, get_email_provider


async def test_production_unconfigured_email_provider_fails_closed() -> None:
    """Production environment without SMTP host must not fake email delivery."""
    prod_settings = Settings(
        APP_ENV="production",
        DEBUG=False,
        JWT_SECRET_KEY="a-very-strong-random-production-secret-key-value-here",
        EMAIL_HOST="",
    )
    provider = get_email_provider(prod_settings)
    assert isinstance(provider, UnconfiguredEmailProvider)

    with pytest.raises(ExternalServiceError, match="not configured"):
        await provider.send(
            EmailMessage(
                to_email="user@example.com",
                subject="Test",
                text_body="Body",
            )
        )


def test_alembic_upgrade_and_downgrade_cycle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify 0001 -> 0002 -> 0003 upgrade, seeded categories, and clean downgrade."""
    db_path = tmp_path / "alembic_cycle.db"
    sync_url = f"sqlite:///{db_path.as_posix()}"
    async_url = f"sqlite+aiosqlite:///{db_path.as_posix()}"

    monkeypatch.setenv("DATABASE_URL", async_url)
    from app.config import get_settings

    get_settings.cache_clear()
    try:
        alembic_cfg = Config("alembic.ini")
        command.upgrade(alembic_cfg, "head")

        engine = create_engine(sync_url)
        tables_after_upgrade = set(inspect(engine).get_table_names())
        expected_tables = {
            "alembic_version",
            "users",
            "user_profiles",
            "user_preferences",
            "user_sessions",
            "refresh_tokens",
            "password_reset_tokens",
            "email_verification_tokens",
            "financial_accounts",
            "transaction_categories",
            "ledger_accounts",
            "journal_entries",
            "journal_entry_lines",
            "transaction_transfers",
            "transactions",
            "idempotency_records",
            "audit_logs",
            "notifications",
            "budgets",
            "budget_categories",
            "savings_goals",
            "savings_contributions",
            "investments",
            "investment_transactions",
            "investment_valuations",
            "loans",
            "loan_installments",
            "loan_payments",
            "subscriptions",
            "recurring_payments",
            "financial_health_snapshots",
            "financial_insights",
            "financial_reports",
            "ai_conversations",
            "ai_messages",
            "ai_proposed_actions",
            "ai_usage_logs",
        }
        assert expected_tables.issubset(tables_after_upgrade)

        with engine.connect() as conn:
            cat_count = conn.execute(
                text("SELECT count(*) FROM transaction_categories WHERE is_system = true")
            ).scalar_one()
            assert cat_count == 18

        command.downgrade(alembic_cfg, "0005_financial_intelligence")
        tables_at_m5 = set(inspect(engine).get_table_names())
        assert "ai_conversations" not in tables_at_m5
        assert "financial_reports" in tables_at_m5

        command.downgrade(alembic_cfg, "0004_financial_management")
        tables_at_m4 = set(inspect(engine).get_table_names())
        assert "financial_reports" not in tables_at_m4
        assert "budgets" in tables_at_m4

        command.downgrade(alembic_cfg, "0003_financial_core")
        tables_at_m3 = set(inspect(engine).get_table_names())
        assert "budgets" not in tables_at_m3
        assert "financial_accounts" in tables_at_m3

        command.downgrade(alembic_cfg, "0002_auth_and_users")
        tables_at_m2 = set(inspect(engine).get_table_names())
        assert "financial_accounts" not in tables_at_m2
        assert "users" in tables_at_m2

        command.downgrade(alembic_cfg, "0001_baseline")
        tables_after_downgrade = set(inspect(engine).get_table_names())
        assert tables_after_downgrade == {"alembic_version"}

        command.upgrade(alembic_cfg, "head")
        tables_after_reupgrade = set(inspect(engine).get_table_names())
        assert expected_tables.issubset(tables_after_reupgrade)
        engine.dispose()
    finally:
        get_settings.cache_clear()
