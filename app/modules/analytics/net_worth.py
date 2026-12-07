"""Net Worth Engine: balance sheet, historical ledger/valuation series, and breakdowns."""

import calendar
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import MONEY_QUANTIZE
from app.modules.accounts.models import FinancialAccount
from app.modules.analytics.schemas import (
    NetWorthAssetItem,
    NetWorthBreakdownResponse,
    NetWorthHistoryPoint,
    NetWorthHistoryResponse,
    NetWorthLiabilityItem,
    NetWorthResponse,
)
from app.modules.investments.models import Investment, InvestmentValuation
from app.modules.loans.models import Loan, LoanPayment
from app.modules.transactions.models import JournalEntry, JournalEntryLine, LedgerAccount

_ZERO = Decimal("0.00")


def _q(val: Decimal) -> Decimal:
    return val.quantize(MONEY_QUANTIZE)


def _as_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _month_end_utc(year: int, month: int) -> datetime:
    last_day = calendar.monthrange(year, month)[1]
    return datetime(year, month, last_day, 23, 59, 59, 999999, tzinfo=UTC)


def _shift_months(year: int, month: int, delta: int) -> tuple[int, int]:
    total = (year * 12 + (month - 1)) + delta
    return total // 12, (total % 12) + 1


class NetWorthService:
    """Computes current and historical net worth strictly without double-counting."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def _current_accounts_and_investments_and_loans(
        self, *, user_id: UUID, currency: str
    ) -> tuple[list[FinancialAccount], list[Investment], list[Loan], dict[UUID, int]]:
        acct_stmt = select(FinancialAccount).where(
            FinancialAccount.user_id == user_id,
            FinancialAccount.currency == currency,
            FinancialAccount.status != "closed",
        )
        accounts = list((await self._session.execute(acct_stmt)).scalars().all())

        inv_stmt = select(Investment).where(
            Investment.user_id == user_id,
            Investment.currency == currency,
            Investment.status == "active",
        )
        investments = list((await self._session.execute(inv_stmt)).scalars().all())

        loan_stmt = select(Loan).where(
            Loan.user_id == user_id,
            Loan.currency == currency,
            Loan.status == "active",
        )
        loans = list((await self._session.execute(loan_stmt)).scalars().all())

        # Count non-initial valuations per active holding
        val_counts: dict[UUID, int] = {}
        if investments:
            inv_ids = [inv.id for inv in investments]
            val_stmt = (
                select(InvestmentValuation.investment_id, func.count(InvestmentValuation.id))
                .where(
                    InvestmentValuation.investment_id.in_(inv_ids),
                    InvestmentValuation.source != "initial",
                )
                .group_by(InvestmentValuation.investment_id)
            )
            for inv_id, cnt in (await self._session.execute(val_stmt)).all():
                val_counts[inv_id] = int(cnt)

        return accounts, investments, loans, val_counts

    async def _ledger_cash_and_cc_as_of(
        self, *, user_id: UUID, currency: str, as_of: datetime
    ) -> tuple[Decimal, Decimal]:
        """Reconstruct cash/bank and credit card liabilities strictly from posted journal lines."""
        stmt = (
            select(
                FinancialAccount.account_type,
                func.coalesce(
                    func.sum(JournalEntryLine.debit_amount - JournalEntryLine.credit_amount),
                    _ZERO,
                ),
            )
            .join(LedgerAccount, LedgerAccount.financial_account_id == FinancialAccount.id)
            .join(JournalEntryLine, JournalEntryLine.ledger_account_id == LedgerAccount.id)
            .join(JournalEntry, JournalEntry.id == JournalEntryLine.journal_entry_id)
            .where(
                FinancialAccount.user_id == user_id,
                FinancialAccount.currency == currency,
                FinancialAccount.status != "closed",
                JournalEntry.posted_at <= as_of,
            )
            .group_by(FinancialAccount.id, FinancialAccount.account_type)
        )
        rows = (await self._session.execute(stmt)).all()
        cash_bank = _ZERO
        cc_liab = _ZERO
        for acct_type, raw_bal in rows:
            bal = _q(Decimal(str(raw_bal)))
            if acct_type == "credit_card":
                cc_liab += max(_ZERO, -bal)
            else:
                cash_bank += bal
        return _q(cash_bank), _q(cc_liab)

    async def _historical_point(
        self,
        *,
        user_id: UUID,
        currency: str,
        as_of: datetime,
        investments: list[Investment],
        loans: list[Loan],
    ) -> tuple[Decimal, Decimal, Decimal, Decimal, int]:
        cash_bank, cc_liab = await self._ledger_cash_and_cc_as_of(
            user_id=user_id, currency=currency, as_of=as_of
        )

        # Investments: ONLY include latest recorded valuation <= as_of (never fabricate values)
        inv_value = _ZERO
        missing_count = 0
        for inv in investments:
            if _as_utc(inv.purchase_date) > as_of:
                continue
            val_stmt = (
                select(InvestmentValuation)
                .where(
                    InvestmentValuation.investment_id == inv.id,
                    InvestmentValuation.valuation_date <= as_of,
                )
                .order_by(
                    InvestmentValuation.valuation_date.desc(),
                    InvestmentValuation.created_at.desc(),
                )
                .limit(1)
            )
            snap = (await self._session.execute(val_stmt)).scalar_one_or_none()
            if snap is None:
                missing_count += 1
            else:
                inv_value += _q(Decimal(str(snap.total_value)))

        # Loans: active before as_of -> principal minus cumulative principal payments <= as_of
        loan_outstanding = _ZERO
        for loan in loans:
            if _as_utc(loan.start_date) > as_of:
                continue
            paid_stmt = select(func.coalesce(func.sum(LoanPayment.principal_paid), _ZERO)).where(
                LoanPayment.loan_id == loan.id,
                LoanPayment.payment_date <= as_of,
            )
            paid_principal = _q(Decimal(str((await self._session.execute(paid_stmt)).scalar_one())))
            rem = max(_ZERO, _q(Decimal(str(loan.principal_amount)) - paid_principal))
            loan_outstanding += rem

        return _q(cash_bank), _q(inv_value), _q(cc_liab), _q(loan_outstanding), missing_count

    async def get_net_worth(self, *, user_id: UUID, currency: str) -> NetWorthResponse:
        """Compute current Net Worth across cash/bank, investments, cards, and loans."""
        now = datetime.now(UTC)
        (
            accounts,
            investments,
            loans,
            val_counts,
        ) = await self._current_accounts_and_investments_and_loans(
            user_id=user_id, currency=currency
        )

        cash_bank = _ZERO
        cc_liab = _ZERO
        for acct in accounts:
            bal = _q(Decimal(str(acct.current_balance)))
            if acct.account_type == "credit_card":
                cc_liab += max(_ZERO, -bal)
            else:
                cash_bank += bal

        inv_value = sum((_q(Decimal(str(inv.current_value))) for inv in investments), _ZERO)
        loan_out = sum((_q(Decimal(str(loan.outstanding_principal))) for loan in loans), _ZERO)

        cash_bank = _q(cash_bank)
        inv_value = _q(inv_value)
        total_assets = _q(cash_bank + inv_value)
        cc_liab = _q(cc_liab)
        loan_out = _q(loan_out)
        total_liabilities = _q(cc_liab + loan_out)
        net_worth = _q(total_assets - total_liabilities)

        warnings: list[str] = []
        missing_count = 0
        for inv in investments:
            if val_counts.get(inv.id, 0) == 0:
                missing_count += 1
                warnings.append(f"Holding '{inv.name}' relies on initial purchase valuation only.")

        # Previous month-end comparison from ledger + snapshots
        prev_year, prev_month = _shift_months(now.year, now.month, -1)
        prev_end = _month_end_utc(prev_year, prev_month)
        p_cash, p_inv, p_cc, p_loan, _ = await self._historical_point(
            user_id=user_id,
            currency=currency,
            as_of=prev_end,
            investments=investments,
            loans=loans,
        )
        prev_nw = _q((p_cash + p_inv) - (p_cc + p_loan))
        has_prior_data = p_cash != _ZERO or p_inv != _ZERO or p_cc != _ZERO or p_loan != _ZERO
        monthly_change = _q(net_worth - prev_nw) if has_prior_data else None
        monthly_change_pct = (
            _q((monthly_change / abs(prev_nw)) * Decimal("100.00"))
            if monthly_change is not None and prev_nw != _ZERO
            else None
        )

        notes = [
            "Cash & bank balances include savings, current, cash, and wallet accounts.",
            "Savings goals are excluded from assets to prevent double-counting cash accounts.",
            "Credit card outstanding debt is computed from negative credit card ledger balances.",
            "Investments and loans use recorded valuations and remaining principal separately.",
        ]

        return NetWorthResponse(
            currency=currency,
            as_of=now,
            cash_and_bank_balance=cash_bank,
            investment_value=inv_value,
            total_assets=total_assets,
            credit_card_liabilities=cc_liab,
            loan_outstanding=loan_out,
            total_liabilities=total_liabilities,
            net_worth=net_worth,
            monthly_change_amount=monthly_change,
            monthly_change_percent=monthly_change_pct,
            missing_valuation_count=missing_count,
            valuation_warnings=warnings,
            accounting_notes=notes,
        )

    async def get_net_worth_history(
        self, *, user_id: UUID, currency: str, months: int = 6
    ) -> NetWorthHistoryResponse:
        """Build month-end net worth history using recorded ledger & valuation records."""
        now = datetime.now(UTC)
        _, investments, loans, _ = await self._current_accounts_and_investments_and_loans(
            user_id=user_id, currency=currency
        )

        # Also check closed loans started during lookback window so history stays accurate
        closed_loan_stmt = select(Loan).where(
            Loan.user_id == user_id,
            Loan.currency == currency,
            Loan.status == "closed",
        )
        all_loans = loans + list((await self._session.execute(closed_loan_stmt)).scalars().all())

        pre_opening_detected = False
        opening_stmt = select(JournalEntry.reference_id, JournalEntry.posted_at).where(
            JournalEntry.user_id == user_id,
            JournalEntry.reference_type == "opening_balance",
        )
        opening_rows = (await self._session.execute(opening_stmt)).all()
        if opening_rows:
            tx_min_stmt = select(func.min(JournalEntry.posted_at)).where(
                JournalEntry.user_id == user_id,
                JournalEntry.reference_type.in_(("transaction", "transfer", "reversal")),
            )
            earliest_tx = (await self._session.execute(tx_min_stmt)).scalar_one_or_none()
            if earliest_tx is not None:
                earliest_utc = _as_utc(earliest_tx)
                for _ref_id, op_dt in opening_rows:
                    if earliest_utc < _as_utc(op_dt):
                        pre_opening_detected = True
                        break

        points: list[NetWorthHistoryPoint] = []
        prior_nw: Decimal | None = None

        for offset in range(-(months - 1), 1):
            yr, mo = _shift_months(now.year, now.month, offset)
            as_of = now if offset == 0 else _month_end_utc(yr, mo)
            label = f"{yr:04d}-{mo:02d}"

            cash_b, inv_v, cc_l, loan_l, missing = await self._historical_point(
                user_id=user_id,
                currency=currency,
                as_of=as_of,
                investments=investments,
                loans=all_loans,
            )
            tot_assets = _q(cash_b + inv_v)
            tot_liab = _q(cc_l + loan_l)
            nw = _q(tot_assets - tot_liab)
            change = _q(nw - prior_nw) if prior_nw is not None else None
            prior_nw = nw

            points.append(
                NetWorthHistoryPoint(
                    period_label=label,
                    as_of=as_of,
                    cash_and_bank_balance=cash_b,
                    investment_value=inv_v,
                    total_assets=tot_assets,
                    credit_card_liabilities=cc_l,
                    loan_outstanding=loan_l,
                    total_liabilities=tot_liab,
                    net_worth=nw,
                    period_change_amount=change,
                    missing_valuation_count=missing,
                    data_status="partial_missing_valuations" if missing > 0 else "complete",
                )
            )

        notes = [
            "Historical series reconstructs ledger cash balances and valuation snapshots.",
            "Missing investment valuations are flagged rather than interpolated or invented.",
        ]
        if pre_opening_detected:
            notes.append(
                "Pre-opening historical entries exist prior to an account opening-balance date; "
                "opening balances are anchored strictly at creation time and not back-propagated."
            )
        return NetWorthHistoryResponse(
            currency=currency,
            months=months,
            points=points,
            pre_opening_entries_detected=pre_opening_detected,
            accounting_notes=notes,
        )

    async def get_net_worth_breakdown(
        self, *, user_id: UUID, currency: str
    ) -> NetWorthBreakdownResponse:
        """Return per-account, per-investment, and per-loan balance sheet contributions."""
        (
            accounts,
            investments,
            loans,
            val_counts,
        ) = await self._current_accounts_and_investments_and_loans(
            user_id=user_id, currency=currency
        )

        raw_assets: list[tuple[Literal_Category_Asset, str, Decimal, str]] = []
        raw_liabs: list[tuple[Literal_Category_Liab, str, Decimal]] = []

        for acct in accounts:
            bal = _q(Decimal(str(acct.current_balance)))
            if acct.account_type == "credit_card":
                liab = max(_ZERO, -bal)
                if liab > _ZERO:
                    raw_liabs.append(("credit_card", acct.name, liab))
            else:
                if bal > _ZERO:
                    raw_assets.append(("cash_and_bank", acct.name, bal, "verified_ledger"))

        inv_total = _ZERO
        for inv in investments:
            val = _q(Decimal(str(inv.current_value)))
            inv_total += val
            v_status = "valued" if val_counts.get(inv.id, 0) > 0 else "initial_only"
            raw_assets.append(("investment", inv.name, val, v_status))

        loan_total = _ZERO
        for loan in loans:
            rem = _q(Decimal(str(loan.outstanding_principal)))
            loan_total += rem
            if rem > _ZERO:
                raw_liabs.append(("loan", loan.name, rem))

        total_assets = _q(sum((x[2] for x in raw_assets), _ZERO))
        total_liabs = _q(sum((x[2] for x in raw_liabs), _ZERO))
        net_worth = _q(total_assets - total_liabs)

        assets_out = [
            NetWorthAssetItem(
                category=cat,
                name=name,
                amount=amt,
                share_percent=_q((amt / total_assets) * Decimal("100.00"))
                if total_assets > _ZERO
                else _ZERO,
                valuation_status=v_stat,
            )
            for cat, name, amt, v_stat in sorted(raw_assets, key=lambda x: x[2], reverse=True)
        ]
        liabs_out = [
            NetWorthLiabilityItem(
                category=cat,
                name=name,
                amount=amt,
                share_percent=_q((amt / total_liabs) * Decimal("100.00"))
                if total_liabs > _ZERO
                else _ZERO,
            )
            for cat, name, amt in sorted(raw_liabs, key=lambda x: x[2], reverse=True)
        ]

        inv_contrib = (
            _q((inv_total / total_assets) * Decimal("100.00")) if total_assets > _ZERO else _ZERO
        )
        loan_share = (
            _q((loan_total / total_liabs) * Decimal("100.00")) if total_liabs > _ZERO else _ZERO
        )

        return NetWorthBreakdownResponse(
            currency=currency,
            total_assets=total_assets,
            total_liabilities=total_liabs,
            net_worth=net_worth,
            investment_contribution_percent=inv_contrib,
            loan_liability_share_percent=loan_share,
            assets=assets_out,
            liabilities=liabs_out,
        )


Literal_Category_Asset = str
Literal_Category_Liab = str
_ = timedelta  # preserve unused-check clarity if extended
