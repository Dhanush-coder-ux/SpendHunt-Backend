"""Spending Intelligence Engine: categories, merchants, trends, and statistical anomalies."""

from collections import defaultdict
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from math import sqrt
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import MONEY_QUANTIZE
from app.modules.analytics.schemas import (
    DateRangeWindow,
    GranularityLiteral,
    PeriodLiteral,
    SpendingAnomaliesResponse,
    SpendingAnomalyItem,
    SpendingCategoriesResponse,
    SpendingCategoryDeltaItem,
    SpendingMerchantItem,
    SpendingMerchantsResponse,
    SpendingOverviewResponse,
    SpendingTrendPoint,
    SpendingTrendsResponse,
    TrendDirectionLiteral,
)
from app.modules.categories.models import TransactionCategory
from app.modules.transactions.models import Transaction

_ZERO = Decimal("0.00")


def _q(val: Decimal) -> Decimal:
    return val.quantize(MONEY_QUANTIZE)


def _as_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _previous_window(window: DateRangeWindow) -> tuple[datetime, datetime]:
    span = window.end_date - window.start_date
    prev_end = window.start_date - timedelta(microseconds=1)
    prev_start = prev_end - span
    return prev_start, prev_end


class SpendingIntelligenceService:
    """Deterministic SQL + Decimal spending intelligence strictly excluding transfers."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def _fetch_posted_expenses(
        self,
        *,
        user_id: UUID,
        currency: str,
        start_date: datetime,
        end_date: datetime,
    ) -> list[tuple[Transaction, str]]:
        stmt = (
            select(Transaction, TransactionCategory.name)
            .outerjoin(TransactionCategory, Transaction.category_id == TransactionCategory.id)
            .where(
                Transaction.user_id == user_id,
                Transaction.status == "posted",
                Transaction.transaction_type == "expense",
                Transaction.currency == currency,
                Transaction.transaction_date >= start_date,
                Transaction.transaction_date <= end_date,
            )
            .order_by(Transaction.transaction_date.asc())
        )
        rows = (await self._session.execute(stmt)).all()
        return [(row[0], str(row[1] or "Uncategorized")) for row in rows]

    @staticmethod
    def _merchant_label(tx: Transaction) -> str:
        if tx.merchant and tx.merchant.strip():
            return tx.merchant.strip()
        return tx.description.strip()

    @staticmethod
    def _build_category_deltas(
        current_rows: list[tuple[Transaction, str]],
        prev_rows: list[tuple[Transaction, str]],
    ) -> tuple[Decimal, list[SpendingCategoryDeltaItem]]:
        curr_sums: dict[tuple[UUID | None, str], Decimal] = defaultdict(lambda: _ZERO)
        curr_counts: dict[tuple[UUID | None, str], int] = defaultdict(int)
        prev_sums: dict[tuple[UUID | None, str], Decimal] = defaultdict(lambda: _ZERO)

        grand_total = _ZERO
        for tx, cat_name in current_rows:
            key = (tx.category_id, cat_name)
            amt = _q(Decimal(str(tx.amount)))
            curr_sums[key] += amt
            curr_counts[key] += 1
            grand_total += amt

        for tx, cat_name in prev_rows:
            key = (tx.category_id, cat_name)
            prev_sums[key] += _q(Decimal(str(tx.amount)))

        grand_total = _q(grand_total)
        items: list[SpendingCategoryDeltaItem] = []
        for (cat_id, cat_name), tot in curr_sums.items():
            prev_amt = _q(prev_sums[(cat_id, cat_name)])
            delta = _q(tot - prev_amt)
            delta_pct = _q((delta / prev_amt) * Decimal("100.00")) if prev_amt > _ZERO else None
            share = _q((tot / grand_total) * Decimal("100.00")) if grand_total > _ZERO else _ZERO
            items.append(
                SpendingCategoryDeltaItem(
                    category_id=cat_id,
                    category_name=cat_name,
                    total_amount=_q(tot),
                    previous_period_amount=prev_amt,
                    delta_amount=delta,
                    delta_percent=delta_pct,
                    share_percent=share,
                    transaction_count=curr_counts[(cat_id, cat_name)],
                )
            )
        items.sort(key=lambda x: x.total_amount, reverse=True)
        return grand_total, items

    @classmethod
    def _build_merchants(
        cls, rows: list[tuple[Transaction, str]]
    ) -> tuple[Decimal, list[SpendingMerchantItem]]:
        sums: dict[str, Decimal] = defaultdict(lambda: _ZERO)
        counts: dict[str, int] = defaultdict(int)
        dates: dict[str, list[datetime]] = defaultdict(list)

        grand_total = _ZERO
        for tx, _ in rows:
            label = cls._merchant_label(tx)
            amt = _q(Decimal(str(tx.amount)))
            sums[label] += amt
            counts[label] += 1
            dates[label].append(_as_utc(tx.transaction_date))
            grand_total += amt

        grand_total = _q(grand_total)
        items: list[SpendingMerchantItem] = []
        for label, tot in sums.items():
            cnt = counts[label]
            avg = _q(tot / Decimal(cnt))
            share = _q((tot / grand_total) * Decimal("100.00")) if grand_total > _ZERO else _ZERO
            # Recurring merchant candidate: >= 2 occurrences across distinct days
            unique_days = {dt.date() for dt in dates[label]}
            is_recurring = cnt >= 2 and len(unique_days) >= 2
            items.append(
                SpendingMerchantItem(
                    merchant_name=label,
                    total_amount=_q(tot),
                    average_amount=avg,
                    transaction_count=cnt,
                    share_percent=share,
                    last_transaction_date=max(dates[label]),
                    is_recurring_candidate=is_recurring,
                )
            )
        items.sort(key=lambda x: x.total_amount, reverse=True)
        return grand_total, items

    async def get_spending_overview(
        self,
        *,
        user_id: UUID,
        currency: str,
        window: DateRangeWindow,
    ) -> SpendingOverviewResponse:
        prev_start, prev_end = _previous_window(window)
        current_rows = await self._fetch_posted_expenses(
            user_id=user_id,
            currency=currency,
            start_date=window.start_date,
            end_date=window.end_date,
        )
        prev_rows = await self._fetch_posted_expenses(
            user_id=user_id,
            currency=currency,
            start_date=prev_start,
            end_date=prev_end,
        )

        total_spent, categories = self._build_category_deltas(current_rows, prev_rows)
        _, merchants = self._build_merchants(current_rows)

        prev_spent = _q(sum((Decimal(str(tx.amount)) for tx, _ in prev_rows), _ZERO))
        delta = _q(total_spent - prev_spent)
        delta_pct = _q((delta / prev_spent) * Decimal("100.00")) if prev_spent > _ZERO else None
        trend: TrendDirectionLiteral = (
            "up" if delta > _ZERO else ("down" if delta < _ZERO else "flat")
        )

        cnt = len(current_rows)
        avg_tx = _q(total_spent / Decimal(cnt)) if cnt > 0 else _ZERO
        largest = _q(max(Decimal(str(tx.amount)) for tx, _ in current_rows)) if cnt > 0 else _ZERO
        window_days = max(1, (window.end_date.date() - window.start_date.date()).days + 1)
        daily_avg = _q(total_spent / Decimal(window_days))
        recurring_candidates = [m for m in merchants if m.is_recurring_candidate]

        return SpendingOverviewResponse(
            currency=currency,
            window=window,
            total_spent=total_spent,
            transaction_count=cnt,
            average_transaction=avg_tx,
            largest_expense=largest,
            daily_average=daily_avg,
            previous_period_spent=prev_spent,
            period_change_amount=delta,
            period_change_percent=delta_pct,
            trend_direction=trend,
            top_categories=categories[:5],
            recurring_identified=recurring_candidates,
        )

    async def get_spending_trends(
        self,
        *,
        user_id: UUID,
        currency: str,
        window: DateRangeWindow,
        granularity: GranularityLiteral = "daily",
    ) -> SpendingTrendsResponse:
        prev_start, prev_end = _previous_window(window)
        current_rows = await self._fetch_posted_expenses(
            user_id=user_id,
            currency=currency,
            start_date=window.start_date,
            end_date=window.end_date,
        )
        prev_rows = await self._fetch_posted_expenses(
            user_id=user_id,
            currency=currency,
            start_date=prev_start,
            end_date=prev_end,
        )

        buckets: dict[str, Decimal] = defaultdict(lambda: _ZERO)
        counts: dict[str, int] = defaultdict(int)

        for tx, _ in current_rows:
            dt = _as_utc(tx.transaction_date)
            if granularity == "daily":
                label = dt.strftime("%Y-%m-%d")
            elif granularity == "weekly":
                iso_year, iso_week, _ = dt.isocalendar()
                label = f"{iso_year}-W{iso_week:02d}"
            else:
                label = dt.strftime("%Y-%m")
            buckets[label] += _q(Decimal(str(tx.amount)))
            counts[label] += 1

        sorted_labels = sorted(buckets.keys())
        series: list[SpendingTrendPoint] = []
        rolling_window: list[Decimal] = []

        for label in sorted_labels:
            amt = _q(buckets[label])
            rolling_window.append(amt)
            if len(rolling_window) > 3:
                rolling_window.pop(0)
            moving_avg = _q(sum(rolling_window, _ZERO) / Decimal(len(rolling_window)))
            series.append(
                SpendingTrendPoint(
                    bucket_label=label,
                    amount=amt,
                    transaction_count=counts[label],
                    moving_average=moving_avg,
                )
            )

        total_spent = _q(sum((p.amount for p in series), _ZERO))
        prev_total = _q(sum((Decimal(str(tx.amount)) for tx, _ in prev_rows), _ZERO))
        pct_change = (
            _q(((total_spent - prev_total) / prev_total) * Decimal("100.00"))
            if prev_total > _ZERO
            else None
        )

        return SpendingTrendsResponse(
            currency=currency,
            granularity=granularity,
            window=window,
            total_spent=total_spent,
            previous_total_spent=prev_total,
            period_change_percent=pct_change,
            series=series,
        )

    async def get_spending_categories(
        self,
        *,
        user_id: UUID,
        currency: str,
        window: DateRangeWindow,
    ) -> SpendingCategoriesResponse:
        prev_start, prev_end = _previous_window(window)
        curr_rows = await self._fetch_posted_expenses(
            user_id=user_id,
            currency=currency,
            start_date=window.start_date,
            end_date=window.end_date,
        )
        prev_rows = await self._fetch_posted_expenses(
            user_id=user_id,
            currency=currency,
            start_date=prev_start,
            end_date=prev_end,
        )
        total, items = self._build_category_deltas(curr_rows, prev_rows)
        return SpendingCategoriesResponse(
            currency=currency,
            window=window,
            total_spent=total,
            items=items,
        )

    async def get_spending_merchants(
        self,
        *,
        user_id: UUID,
        currency: str,
        window: DateRangeWindow,
        limit: int = 25,
    ) -> SpendingMerchantsResponse:
        curr_rows = await self._fetch_posted_expenses(
            user_id=user_id,
            currency=currency,
            start_date=window.start_date,
            end_date=window.end_date,
        )
        total, items = self._build_merchants(curr_rows)
        return SpendingMerchantsResponse(
            currency=currency,
            window=window,
            total_spent=total,
            items=items[:limit],
        )

    async def detect_spending_anomalies(
        self,
        *,
        user_id: UUID,
        currency: str,
        window: DateRangeWindow,
    ) -> SpendingAnomaliesResponse:
        """Detect unusual expenses using trailing 90-day category & overall baselines."""
        baseline_start = window.start_date - timedelta(days=90)
        all_rows = await self._fetch_posted_expenses(
            user_id=user_id,
            currency=currency,
            start_date=baseline_start,
            end_date=window.end_date,
        )
        current_rows = [
            (tx, cat)
            for tx, cat in all_rows
            if _as_utc(tx.transaction_date) >= _as_utc(window.start_date)
        ]

        if len(all_rows) < 3 or not current_rows:
            return SpendingAnomaliesResponse(
                currency=currency,
                window=window,
                observations_count=len(all_rows),
                status="insufficient_data",
                anomalies=[],
            )

        by_cat: dict[str, list[tuple[Transaction, str]]] = defaultdict(list)
        for tx, cat in all_rows:
            by_cat[cat].append((tx, cat))

        anomalies: list[SpendingAnomalyItem] = []
        for tx, cat in current_rows:
            amt = Decimal(str(tx.amount))
            # Build leave-one-out peer sample (same category if >= 4 samples, else overall)
            cat_peers = [Decimal(str(p.amount)) for p, _ in by_cat[cat] if p.id != tx.id]
            use_cat = len(cat_peers) >= 3
            peers = (
                cat_peers
                if use_cat
                else [Decimal(str(p.amount)) for p, _ in all_rows if p.id != tx.id]
            )
            if len(peers) < 2:
                continue

            mean_val = sum(peers, Decimal("0.00")) / Decimal(len(peers))
            if mean_val <= Decimal("0.00"):
                continue

            variance = sum(float(p - mean_val) ** 2 for p in peers) / len(peers)
            stddev = Decimal(str(round(sqrt(variance), 4)))
            ratio = _q(amt / mean_val)
            z_score = _q((amt - mean_val) / stddev) if stddev > Decimal("0.00") else None

            threshold = max(mean_val + Decimal("2.0") * stddev, mean_val * Decimal("2.0"))
            if amt >= threshold:
                severity: str = "critical" if ratio >= Decimal("3.0") else "warning"
                scope_label = f"category '{cat}'" if use_cat else "overall spending"
                anomalies.append(
                    SpendingAnomalyItem(
                        transaction_id=tx.id,
                        merchant_or_description=self._merchant_label(tx),
                        category_name=cat,
                        amount=_q(amt),
                        transaction_date=tx.transaction_date,
                        baseline_average=_q(mean_val),
                        baseline_stddev=_q(stddev),
                        z_score=z_score,
                        ratio_to_baseline=ratio,
                        severity=severity,
                        method="category_zscore" if use_cat else "overall_zscore",
                        explanation=(
                            f"Amount {_q(amt)} {currency} is {ratio}x your baseline average "
                            f"({_q(mean_val)} {currency}) for {scope_label}."
                        ),
                    )
                )

        anomalies.sort(key=lambda a: a.ratio_to_baseline, reverse=True)
        return SpendingAnomaliesResponse(
            currency=currency,
            window=window,
            observations_count=len(all_rows),
            status="evaluated",
            anomalies=anomalies,
        )


_ = PeriodLiteral  # clarity
