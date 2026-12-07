"""Idempotent background monitoring tasks for Milestone 4 modules.

All async evaluators operate deterministically, commit atomically, emit deduplicated
Notification records via `(user_id, dedupe_key)`, and NEVER auto-debit financial
accounts or fabricate external market quotes.
"""

import asyncio
from collections.abc import Awaitable, Callable, Coroutine
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.logging import get_logger
from app.database.session import db_manager
from app.integrations.market_data.base import MarketDataProvider
from app.integrations.market_data.providers import get_market_data_provider
from app.modules.budgets.models import Budget
from app.modules.budgets.repository import BudgetRepository
from app.modules.investments.models import Investment
from app.modules.investments.repository import InvestmentRepository
from app.modules.investments.valuation_service import record_valuation_snapshot
from app.modules.loans.models import Loan, LoanInstallment
from app.modules.notifications.repository import NotificationRepository
from app.modules.savings.models import SavingsGoal
from app.modules.subscriptions.models import RecurringPayment, Subscription
from app.workers.celery_app import celery_app

logger = get_logger(__name__)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


async def evaluate_budget_alerts(
    session: AsyncSession,
    *,
    now: datetime | None = None,
) -> int:
    """Detect active budgets crossing alert_threshold or >= 100% and notify idempotently."""
    ref_now = _as_utc(now or datetime.now(UTC))
    budget_repo = BudgetRepository(session)
    notif_repo = NotificationRepository(session)

    stmt = (
        select(Budget)
        .where(
            Budget.status == "active",
            Budget.start_date <= ref_now,
            Budget.end_date >= ref_now,
        )
        .options(selectinload(Budget.category_allocations))
    )
    budgets = list((await session.execute(stmt)).scalars().all())
    created_count = 0

    for budget in budgets:
        cat_ids = [alloc.category_id for alloc in budget.category_allocations] or None
        spent, _ = await budget_repo.compute_spent_by_category(
            user_id=budget.user_id,
            currency=budget.currency,
            start_date=budget.start_date,
            end_date=budget.end_date,
            category_ids=cat_ids,
        )
        total = Decimal(budget.total_amount)
        if total <= Decimal("0.00"):
            continue
        ratio = spent / total
        end_tag = _as_utc(budget.end_date).date().isoformat()

        if ratio >= Decimal("1.0"):
            _, inserted = await notif_repo.create_idempotent(
                user_id=budget.user_id,
                title=f"Budget exceeded: {budget.name}",
                message=(
                    f"Spending of {spent} {budget.currency} has exceeded your "
                    f"'{budget.name}' limit of {total} {budget.currency}."
                ),
                category="budget",
                event_type="budget_exceeded",
                dedupe_key=f"budget:{budget.id}:exceeded:{end_tag}",
                entity_type="budget",
                entity_id=budget.id,
                action_route="/budgets",
            )
            if inserted:
                created_count += 1
        elif ratio >= Decimal(budget.alert_threshold):
            pct = int((ratio * Decimal("100")).quantize(Decimal("1")))
            _, inserted = await notif_repo.create_idempotent(
                user_id=budget.user_id,
                title=f"Budget threshold reached: {budget.name}",
                message=(
                    f"You have used {pct}% ({spent} of {total} {budget.currency}) "
                    f"of your '{budget.name}' budget."
                ),
                category="budget",
                event_type="budget_threshold_reached",
                dedupe_key=f"budget:{budget.id}:threshold:{end_tag}",
                entity_type="budget",
                entity_id=budget.id,
                action_route="/budgets",
            )
            if inserted:
                created_count += 1

    await session.commit()
    return created_count


async def evaluate_savings_milestones(session: AsyncSession) -> int:
    """Emit idempotent milestone notifications at 25%, 50%, 75%, and 100% completion."""
    notif_repo = NotificationRepository(session)
    stmt = select(SavingsGoal).where(SavingsGoal.status.in_(("active", "completed")))
    goals = list((await session.execute(stmt)).scalars().all())
    created_count = 0

    for goal in goals:
        target = Decimal(goal.target_amount)
        current = Decimal(goal.current_amount)
        if target <= Decimal("0.00") or current <= Decimal("0.00"):
            continue
        pct = (current / target) * Decimal("100")

        for milestone in (100, 75, 50, 25):
            if pct >= Decimal(milestone):
                _, inserted = await notif_repo.create_idempotent(
                    user_id=goal.user_id,
                    title=(
                        f"Savings goal achieved: {goal.name}"
                        if milestone == 100
                        else f"Savings milestone ({milestone}%): {goal.name}"
                    ),
                    message=(
                        f"Your savings goal '{goal.name}' has reached {current} of "
                        f"{target} {goal.currency} ({milestone}%+)."
                    ),
                    category="savings",
                    event_type="savings_milestone_reached",
                    dedupe_key=f"savings:{goal.id}:milestone:{milestone}",
                    entity_type="savings_goal",
                    entity_id=goal.id,
                    action_route="/savings",
                )
                if inserted:
                    created_count += 1
                break

    await session.commit()
    return created_count


async def evaluate_loan_installments(
    session: AsyncSession,
    *,
    now: datetime | None = None,
    lookahead_days: int = 3,
) -> dict[str, int]:
    """Flag overdue installments and notify users of upcoming or overdue loan EMIs."""
    ref_now = _as_utc(now or datetime.now(UTC))
    horizon = ref_now + timedelta(days=lookahead_days)
    notif_repo = NotificationRepository(session)

    stmt = (
        select(LoanInstallment, Loan)
        .join(Loan, Loan.id == LoanInstallment.loan_id)
        .where(
            Loan.status == "active",
            LoanInstallment.status.in_(("pending", "partial", "overdue")),
        )
    )
    rows = (await session.execute(stmt)).all()
    marked_overdue = 0
    notifications_created = 0

    for inst, loan in rows:
        due_dt = _as_utc(inst.due_date)
        remaining = max(Decimal("0.00"), Decimal(inst.total_amount) - Decimal(inst.paid_amount))
        if remaining <= Decimal("0.00"):
            continue

        if due_dt < ref_now:
            if inst.status != "overdue":
                inst.status = "overdue"
                marked_overdue += 1
            _, inserted = await notif_repo.create_idempotent(
                user_id=loan.user_id,
                title=f"Loan EMI overdue: {loan.name}",
                message=(
                    f"Installment #{inst.installment_number} ({remaining} {loan.currency}) "
                    f"for '{loan.name}' was due on {due_dt.date().isoformat()}."
                ),
                category="loan",
                event_type="loan_payment_overdue",
                dedupe_key=f"loan:{loan.id}:inst:{inst.id}:overdue",
                entity_type="loan",
                entity_id=loan.id,
                action_route="/loans",
            )
            if inserted:
                notifications_created += 1
        elif ref_now <= due_dt <= horizon:
            _, inserted = await notif_repo.create_idempotent(
                user_id=loan.user_id,
                title=f"Upcoming EMI due: {loan.name}",
                message=(
                    f"Installment #{inst.installment_number} ({remaining} {loan.currency}) "
                    f"is due on {due_dt.date().isoformat()}."
                ),
                category="loan",
                event_type="loan_payment_upcoming",
                dedupe_key=f"loan:{loan.id}:inst:{inst.id}:upcoming",
                entity_type="loan",
                entity_id=loan.id,
                action_route="/loans",
            )
            if inserted:
                notifications_created += 1

    await session.commit()
    return {
        "marked_overdue": marked_overdue,
        "notifications_created": notifications_created,
    }


async def evaluate_subscription_renewals(
    session: AsyncSession,
    *,
    now: datetime | None = None,
    lookahead_days: int = 3,
) -> dict[str, int]:
    """Emit upcoming renewal reminders without auto-debiting any account."""
    ref_now = _as_utc(now or datetime.now(UTC))
    horizon = ref_now + timedelta(days=lookahead_days)
    notif_repo = NotificationRepository(session)

    stmt = select(Subscription).where(
        Subscription.status == "active",
        Subscription.next_billing_date <= horizon,
    )
    subs = list((await session.execute(stmt)).scalars().all())
    reminders_created = 0
    notifications_created = 0

    for sub in subs:
        due_dt = _as_utc(sub.next_billing_date)
        due_tag = due_dt.date().isoformat()

        occ_stmt = select(RecurringPayment).where(
            RecurringPayment.subscription_id == sub.id,
            RecurringPayment.next_occurrence == due_dt,
        )
        existing_occ = (await session.execute(occ_stmt)).scalar_one_or_none()
        if existing_occ is None:
            session.add(
                RecurringPayment(
                    user_id=sub.user_id,
                    subscription_id=sub.id,
                    name=sub.name,
                    amount=sub.amount,
                    currency=sub.currency,
                    recurrence_rule=f"{sub.billing_cycle}:{sub.billing_interval}",
                    next_occurrence=due_dt,
                    last_occurrence=None,
                    status="reminded" if sub.reminder_enabled else "pending",
                )
            )
            reminders_created += 1
        elif existing_occ.status == "pending" and sub.reminder_enabled:
            existing_occ.status = "reminded"

        if sub.reminder_enabled:
            _, inserted = await notif_repo.create_idempotent(
                user_id=sub.user_id,
                title=f"Subscription renewal due: {sub.name}",
                message=(
                    f"'{sub.name}' ({sub.amount} {sub.currency}) is scheduled "
                    f"for renewal on {due_tag}."
                ),
                category="subscription",
                event_type="subscription_renewal_upcoming",
                dedupe_key=f"sub:{sub.id}:renewal:{due_tag}",
                entity_type="subscription",
                entity_id=sub.id,
                action_route="/subscriptions",
            )
            if inserted:
                notifications_created += 1

    await session.commit()
    return {
        "reminders_created": reminders_created,
        "notifications_created": notifications_created,
    }


async def sync_market_valuations(
    session: AsyncSession,
    *,
    provider: MarketDataProvider | None = None,
) -> int:
    """Refresh investment prices ONLY when an external provider is configured."""
    active_provider = provider or get_market_data_provider()
    if not active_provider.is_configured:
        logger.info("market_valuation_sync_skipped", extra={"reason": "provider_unconfigured"})
        return 0

    inv_repo = InvestmentRepository(session)
    notif_repo = NotificationRepository(session)

    stmt = select(Investment).where(
        Investment.status == "active",
        Investment.symbol.is_not(None),
    )
    investments = list((await session.execute(stmt)).scalars().all())
    if not investments:
        return 0

    items = [
        (inv.symbol, inv.asset_type, inv.currency) for inv in investments if inv.symbol is not None
    ]
    quotes = await active_provider.fetch_quotes_batch(items=items)
    updated_count = 0

    for inv in investments:
        if inv.symbol is None or inv.symbol not in quotes:
            continue
        quote = quotes[inv.symbol]
        as_of = _as_utc(quote.as_of)
        await record_valuation_snapshot(
            repo=inv_repo,
            investment=inv,
            unit_price=quote.price,
            total_value=None,
            valuation_date=as_of,
            source="market_provider",
        )
        updated_count += 1
        await notif_repo.create_idempotent(
            user_id=inv.user_id,
            title=f"Investment valuation updated: {inv.name}",
            message=f"{inv.name} ({inv.symbol}) updated to {quote.price} {quote.currency}.",
            category="investment",
            event_type="investment_valuation_updated",
            dedupe_key=f"inv:{inv.id}:valuation:{as_of.date().isoformat()}",
            entity_type="investment",
            entity_id=inv.id,
            action_route="/investments",
        )

    await session.commit()
    return updated_count


def _run_async[T](coro: Coroutine[object, object, T]) -> T:
    return asyncio.run(coro)


async def _with_db[T](handler: Callable[[AsyncSession], Awaitable[T]]) -> T:
    async with db_manager.session_factory() as session:
        return await handler(session)


@celery_app.task(name="finpilot.check_budget_thresholds")  # type: ignore[untyped-decorator]
def check_budget_thresholds_task() -> int:
    """Celery task checking budget threshold & breach notifications."""
    return _run_async(_with_db(evaluate_budget_alerts))


@celery_app.task(name="finpilot.check_savings_milestones")  # type: ignore[untyped-decorator]
def check_savings_milestones_task() -> int:
    """Celery task emitting savings goal milestone notifications."""
    return _run_async(_with_db(evaluate_savings_milestones))


@celery_app.task(name="finpilot.process_loan_installments")  # type: ignore[untyped-decorator]
def process_loan_installments_task() -> dict[str, int]:
    """Celery task marking overdue EMIs and sending due reminders."""
    return _run_async(_with_db(evaluate_loan_installments))


@celery_app.task(name="finpilot.process_subscription_renewals")  # type: ignore[untyped-decorator]
def process_subscription_renewals_task() -> dict[str, int]:
    """Celery task creating upcoming subscription renewal reminders (no auto-debit)."""
    return _run_async(_with_db(evaluate_subscription_renewals))


@celery_app.task(name="finpilot.sync_investment_valuations")  # type: ignore[untyped-decorator]
def sync_investment_valuations_task() -> int:
    """Celery task refreshing valuations from a configured market data provider."""
    return _run_async(_with_db(sync_market_valuations))


async def evaluate_all_user_insights(session: AsyncSession) -> int:
    """Generate idempotent financial insights across active users."""
    from app.modules.insights.service import FinancialInsightsService
    from app.modules.users.models import User

    users = list(
        (await session.execute(select(User).where(User.is_active.is_(True)))).scalars().all()
    )
    created = 0
    svc = FinancialInsightsService(session)
    for user in users:
        curr = "INR"
        created += await svc.generate_insights_for_user(user_id=user.id, currency=curr)
    return created


async def _process_report_by_id(report_id_str: str) -> None:
    from uuid import UUID

    from app.modules.reports.service import FinancialReportService

    report_id = UUID(report_id_str)
    async with db_manager.session_factory() as session:
        await FinancialReportService(session=session).process_report(report_id=report_id)


@celery_app.task(name="finpilot.generate_financial_insights")  # type: ignore[untyped-decorator]
def generate_financial_insights_task() -> int:
    """Celery task computing rule-based financial insights idempotently."""
    return _run_async(_with_db(evaluate_all_user_insights))


@celery_app.task(name="finpilot.generate_financial_report")  # type: ignore[untyped-decorator]
def generate_financial_report_task(report_id: str) -> None:
    """Celery task generating PDF/CSV report artifact asynchronously."""
    _run_async(_process_report_by_id(report_id))
