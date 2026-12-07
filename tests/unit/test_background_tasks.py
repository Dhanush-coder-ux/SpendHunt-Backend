"""Unit & persistence tests for idempotent Celery financial monitoring evaluators."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.integrations.market_data.base import MarketDataProvider, MarketQuote
from app.modules.budgets.models import Budget
from app.modules.investments.models import Investment
from app.modules.loans.emi_calculator import generate_amortization_schedule
from app.modules.loans.models import Loan, LoanInstallment
from app.modules.notifications.models import Notification
from app.modules.savings.models import SavingsGoal
from app.modules.subscriptions.models import RecurringPayment, Subscription
from app.modules.transactions.models import Transaction
from app.modules.users.models import User
from app.workers.tasks.financial_monitoring import (
    evaluate_budget_alerts,
    evaluate_loan_installments,
    evaluate_savings_milestones,
    evaluate_subscription_renewals,
    sync_market_valuations,
)


class _StubMarketProvider(MarketDataProvider):
    provider_name = "stub_nse"

    @property
    def is_configured(self) -> bool:
        return True

    async def fetch_quote(
        self, *, symbol: str, asset_type: str, currency: str
    ) -> MarketQuote | None:
        return MarketQuote(
            symbol=symbol,
            price=Decimal("265.00"),
            currency=currency,
            as_of=datetime.now(UTC),
            source="stub_nse",
        )

    async def fetch_quotes_batch(
        self, *, items: list[tuple[str, str, str]]
    ) -> dict[str, MarketQuote]:
        now = datetime.now(UTC)
        return {
            symbol: MarketQuote(
                symbol=symbol,
                price=Decimal("265.00"),
                currency=curr,
                as_of=now,
                source="stub_nse",
            )
            for symbol, _, curr in items
        }


async def test_monitoring_evaluators_are_idempotent_and_safe(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    now = datetime.now(UTC)
    async with db_session_factory() as session:
        user = User(
            email="worker@finpilot.ai",
            password_hash="argon2hash",
        )
        session.add(user)
        await session.flush()

        # 1. Budget breached threshold -> wait until Budget + expense tx exist
        budget = Budget(
            user_id=user.id,
            name="Groceries",
            total_amount=Decimal("5000.00"),
            currency="INR",
            budget_type="monthly",
            start_date=now - timedelta(days=5),
            end_date=now + timedelta(days=25),
            alert_threshold=Decimal("0.8000"),
            status="active",
        )
        session.add(budget)

        # Need a FinancialAccount for FK on Transaction
        from app.modules.accounts.models import FinancialAccount

        acct = FinancialAccount(
            user_id=user.id,
            name="Wallet",
            account_type="cash",
            currency="INR",
            opening_balance=Decimal("20000.00"),
            current_balance=Decimal("20000.00"),
            status="active",
        )
        session.add(acct)
        await session.flush()

        session.add(
            Transaction(
                user_id=user.id,
                account_id=acct.id,
                transaction_type="expense",
                amount=Decimal("4200.00"),
                currency="INR",
                description="Supermarket",
                transaction_date=now,
                status="posted",
            )
        )

        # 2. Savings Goal at 50% milestone
        goal = SavingsGoal(
            user_id=user.id,
            name="Emergency Fund",
            target_amount=Decimal("100000.00"),
            current_amount=Decimal("52000.00"),
            currency="INR",
            target_date=now + timedelta(days=180),
            status="active",
        )
        session.add(goal)

        # 3. Loan with 1 overdue installment
        emi, schedule = generate_amortization_schedule(
            principal_amount=Decimal("12000.00"),
            annual_interest_rate=Decimal("12.00"),
            tenure_months=12,
            start_date=now - timedelta(days=40),
        )
        loan = Loan(
            user_id=user.id,
            name="Bike Loan",
            loan_type="vehicle",
            lender="HDFC",
            principal_amount=Decimal("12000.00"),
            outstanding_principal=Decimal("12000.00"),
            annual_interest_rate=Decimal("12.00"),
            interest_type="reducing_balance",
            tenure_months=12,
            emi_amount=emi,
            start_date=now - timedelta(days=40),
            end_date=schedule[-1].due_date,
            next_payment_date=schedule[0].due_date,
            currency="INR",
            status="active",
        )
        session.add(loan)
        await session.flush()
        for entry in schedule:
            session.add(
                LoanInstallment(
                    loan_id=loan.id,
                    installment_number=entry.installment_number,
                    due_date=entry.due_date,
                    principal_component=entry.principal_component,
                    interest_component=entry.interest_component,
                    total_amount=entry.total_amount,
                    paid_amount=Decimal("0.00"),
                    remaining_principal=entry.remaining_principal,
                    status="pending",
                )
            )

        # 4. Subscription renewing within 2 days
        sub = Subscription(
            user_id=user.id,
            name="Cloud Pro",
            amount=Decimal("999.00"),
            currency="INR",
            billing_cycle="monthly",
            billing_interval=1,
            start_date=now - timedelta(days=28),
            next_billing_date=now + timedelta(days=1),
            status="active",
            reminder_enabled=True,
        )
        session.add(sub)

        # 5. Investment holding
        inv = Investment(
            user_id=user.id,
            name="Nifty ETF",
            asset_type="stocks",
            symbol="NIFTYBEES",
            quantity=Decimal("10.000000"),
            average_purchase_price=Decimal("220.0000"),
            invested_amount=Decimal("2200.00"),
            current_value=Decimal("2200.00"),
            currency="INR",
            purchase_date=now - timedelta(days=10),
            status="active",
        )
        session.add(inv)
        await session.commit()

        # First pass executes and emits notifications
        assert await evaluate_budget_alerts(session, now=now) == 1
        assert await evaluate_savings_milestones(session) == 1
        loan_res = await evaluate_loan_installments(session, now=now)
        assert loan_res["marked_overdue"] == 1
        assert loan_res["notifications_created"] == 1
        sub_res = await evaluate_subscription_renewals(session, now=now)
        assert sub_res["notifications_created"] == 1

        # Second pass produces 0 duplicate notifications and NO subscription auto-debit Transaction
        assert await evaluate_budget_alerts(session, now=now) == 0
        assert await evaluate_savings_milestones(session) == 0
        loan_res2 = await evaluate_loan_installments(session, now=now)
        assert loan_res2["notifications_created"] == 0
        sub_res2 = await evaluate_subscription_renewals(session, now=now)
        assert sub_res2["notifications_created"] == 0

        # Market sync skipped when unconfigured, executes cleanly when configured
        assert await sync_market_valuations(session) == 0
        assert await sync_market_valuations(session, provider=_StubMarketProvider()) == 1
        assert await sync_market_valuations(session, provider=_StubMarketProvider()) == 1

        tx_count = (await session.execute(select(func.count(Transaction.id)))).scalar_one()
        assert (
            tx_count == 1
        )  # Still only initial supermarket expense, never subscription auto-debit

        occ_count = (await session.execute(select(func.count(RecurringPayment.id)))).scalar_one()
        assert occ_count == 1

        notif_count = (await session.execute(select(func.count(Notification.id)))).scalar_one()
        assert notif_count == 5
