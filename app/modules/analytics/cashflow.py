"""Cash Flow Intelligence Engine: historical flows vs estimated upcoming obligations."""

import calendar
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import MONEY_QUANTIZE
from app.modules.analytics.schemas import (
    CashFlowHistoryItem,
    CashFlowHistoryResponse,
    CashFlowUpcomingResponse,
    TrendDirectionLiteral,
    UpcomingObligationItem,
)
from app.modules.loans.models import Loan, LoanInstallment
from app.modules.subscriptions.recurrence import generate_upcoming_dates
from app.modules.subscriptions.repository import SubscriptionRepository
from app.modules.transactions.models import Transaction

_ZERO = Decimal("0.00")


def _q(val: Decimal) -> Decimal:
    return val.quantize(MONEY_QUANTIZE)


def _as_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _shift_months(year: int, month: int, delta: int) -> tuple[int, int]:
    total = (year * 12 + (month - 1)) + delta
    return total // 12, (total % 12) + 1


class CashFlowIntelligenceService:
    """Computes actual historical cash flow and estimated future obligation impacts."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_cashflow_history(
        self,
        *,
        user_id: UUID,
        currency: str,
        months: int = 6,
    ) -> CashFlowHistoryResponse:
        """Aggregate monthly actual income, expenses, and net savings excluding transfers."""
        now = datetime.now(UTC)
        start_y, start_m = _shift_months(now.year, now.month, -(months - 1))
        range_start = datetime(start_y, start_m, 1, 0, 0, 0, tzinfo=UTC)
        last_day = calendar.monthrange(now.year, now.month)[1]
        range_end = datetime(now.year, now.month, last_day, 23, 59, 59, 999999, tzinfo=UTC)

        stmt = select(
            Transaction.transaction_date,
            Transaction.transaction_type,
            Transaction.amount,
        ).where(
            Transaction.user_id == user_id,
            Transaction.status == "posted",
            Transaction.currency == currency,
            Transaction.transaction_type.in_(["income", "expense"]),
            Transaction.transaction_date >= range_start,
            Transaction.transaction_date <= range_end,
        )
        rows = (await self._session.execute(stmt)).all()

        monthly: dict[str, dict[str, Decimal]] = defaultdict(
            lambda: {"income": _ZERO, "expense": _ZERO}
        )
        for tx_dt, tx_type, amt in rows:
            label = _as_utc(tx_dt).strftime("%Y-%m")
            monthly[label][str(tx_type)] += _q(Decimal(str(amt)))

        series: list[CashFlowHistoryItem] = []
        prev_net: Decimal | None = None

        for offset in range(-(months - 1), 1):
            yr, mo = _shift_months(now.year, now.month, offset)
            label = f"{yr:04d}-{mo:02d}"
            inc = _q(monthly[label]["income"])
            exp = _q(monthly[label]["expense"])
            net = _q(inc - exp)
            rate = _q((net / inc) * Decimal("100.00")) if inc > _ZERO else _ZERO
            mom_change = _q(net - prev_net) if prev_net is not None else None
            prev_net = net
            series.append(
                CashFlowHistoryItem(
                    month=label,
                    income=inc,
                    expenses=exp,
                    net_cash_flow=net,
                    net_savings=net,
                    savings_rate_percent=rate,
                    mom_net_change=mom_change,
                    data_type="actual",
                )
            )

        m_count = Decimal(max(1, len(series)))
        avg_inc = _q(sum((p.income for p in series), _ZERO) / m_count)
        avg_exp = _q(sum((p.expenses for p in series), _ZERO) / m_count)
        avg_net = _q(sum((p.net_cash_flow for p in series), _ZERO) / m_count)

        trend: TrendDirectionLiteral = "flat"
        if len(series) >= 2:
            if series[-1].net_cash_flow > series[-2].net_cash_flow:
                trend = "up"
            elif series[-1].net_cash_flow < series[-2].net_cash_flow:
                trend = "down"

        return CashFlowHistoryResponse(
            currency=currency,
            months=months,
            average_monthly_income=avg_inc,
            average_monthly_expenses=avg_exp,
            average_monthly_net_savings=avg_net,
            trend_direction=trend,
            series=series,
        )

    async def get_upcoming_obligations(
        self,
        *,
        user_id: UUID,
        currency: str,
        days_ahead: int = 30,
    ) -> CashFlowUpcomingResponse:
        """Project upcoming loan EMIs and recurring subscription charges cleanly."""
        now = datetime.now(UTC)
        horizon = now + timedelta(days=days_ahead)

        # 1. Upcoming unpaid loan installments within window
        loan_stmt = (
            select(LoanInstallment, Loan)
            .join(Loan, Loan.id == LoanInstallment.loan_id)
            .where(
                Loan.user_id == user_id,
                Loan.currency == currency,
                Loan.status == "active",
                LoanInstallment.status.in_(("pending", "partial", "overdue")),
                LoanInstallment.due_date <= horizon,
            )
            .order_by(LoanInstallment.due_date.asc())
        )
        loan_rows = (await self._session.execute(loan_stmt)).all()

        obligations: list[UpcomingObligationItem] = []
        loan_total = _ZERO
        for inst, loan in loan_rows:
            rem = _q(max(_ZERO, Decimal(str(inst.total_amount)) - Decimal(str(inst.paid_amount))))
            if rem <= _ZERO:
                continue
            due_dt = _as_utc(inst.due_date)
            loan_total += rem
            obligations.append(
                UpcomingObligationItem(
                    source_type="loan_emi",
                    source_id=loan.id,
                    name=f"{loan.name} (EMI #{inst.installment_number})",
                    amount=rem,
                    currency=currency,
                    due_date=due_dt,
                    days_until_due=(due_dt.date() - now.date()).days,
                    data_type="estimated",
                )
            )

        # 2. Upcoming active subscription renewals within window
        sub_repo = SubscriptionRepository(self._session)
        subs = await sub_repo.list_all_for_user(user_id=user_id, currency=currency, status="active")
        sub_total = _ZERO
        for sub in subs:
            dates = generate_upcoming_dates(
                next_billing_date=sub.next_billing_date,
                billing_cycle=sub.billing_cycle,  # type: ignore[arg-type]
                billing_interval=sub.billing_interval,
                horizon_end=horizon,
                start_anchor_day=_as_utc(sub.start_date).day,
                end_date=sub.end_date,
            )
            amt = _q(Decimal(str(sub.amount)))
            for due_dt in dates:
                if due_dt >= now - timedelta(days=1):
                    sub_total += amt
                    obligations.append(
                        UpcomingObligationItem(
                            source_type="subscription",
                            source_id=sub.id,
                            name=sub.name,
                            amount=amt,
                            currency=currency,
                            due_date=due_dt,
                            days_until_due=max(0, (due_dt.date() - now.date()).days),
                            data_type="estimated",
                        )
                    )

        obligations.sort(key=lambda o: o.due_date)
        total_obligations = _q(loan_total + sub_total)

        # 3. Trailing 30-day actual posted income as denominator for obligation burden ratio
        trailing_start = now - timedelta(days=30)
        inc_stmt = select(func.coalesce(func.sum(Transaction.amount), _ZERO)).where(
            Transaction.user_id == user_id,
            Transaction.status == "posted",
            Transaction.transaction_type == "income",
            Transaction.currency == currency,
            Transaction.transaction_date >= trailing_start,
            Transaction.transaction_date <= now,
        )
        trailing_income = _q(Decimal(str((await self._session.execute(inc_stmt)).scalar_one())))
        ratio = (
            _q((total_obligations / trailing_income) * Decimal("100.00"))
            if trailing_income > _ZERO
            else _ZERO
        )

        return CashFlowUpcomingResponse(
            currency=currency,
            days_ahead=days_ahead,
            total_upcoming_obligations=total_obligations,
            loan_emi_total=_q(loan_total),
            subscription_total=_q(sub_total),
            trailing_monthly_income=trailing_income,
            obligation_to_income_ratio_percent=ratio,
            data_type="estimated",
            obligations=obligations,
        )
