"""Application service for Budgets, category allocations, and SQL utilization analytics."""

from datetime import datetime, timedelta
from decimal import Decimal
from typing import cast
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import MONEY_QUANTIZE
from app.modules.analytics.cache import invalidate_analytics_for_user
from app.modules.audit.service import AuditService
from app.modules.budgets.exceptions import (
    BudgetAllocationExceedsTotalError,
    BudgetAllocationNotFoundError,
    BudgetNotFoundError,
    DuplicateBudgetCategoryError,
)
from app.modules.budgets.models import Budget, BudgetCategory
from app.modules.budgets.repository import BudgetRepository
from app.modules.budgets.schemas import (
    BudgetAllocationCreate,
    BudgetAllocationResponse,
    BudgetAllocationUpdate,
    BudgetAnalyticsResponse,
    BudgetCreate,
    BudgetResponse,
    BudgetsOverviewResponse,
    BudgetStatusLiteral,
    BudgetTypeLiteral,
    BudgetUpdate,
)
from app.modules.categories.exceptions import CategoryNotFoundError
from app.modules.categories.repository import CategoryRepository
from app.modules.transactions.exceptions import CategoryTypeMismatchError
from app.modules.transactions.models import Transaction


def _q(val: Decimal) -> Decimal:
    return val.quantize(MONEY_QUANTIZE)


def compute_utilization(
    *,
    limit_amount: Decimal,
    spent_amount: Decimal,
    alert_threshold: Decimal,
) -> tuple[Decimal, Decimal, bool, bool]:
    """Compute remaining amount, utilization percentage, threshold breach, and overrun."""
    total_amt = _q(limit_amount)
    spent = _q(spent_amount)
    remaining_total = _q(total_amt - spent)
    utilization_ratio = spent / total_amt if total_amt > Decimal("0.00") else Decimal("0.00")
    spending_pct = _q(utilization_ratio * Decimal("100.00"))
    threshold = Decimal(str(alert_threshold))
    return (
        remaining_total,
        spending_pct,
        utilization_ratio >= threshold,
        spent > total_amt,
    )


class BudgetService:
    """Manages budgets, allocations, threshold detection, and period comparisons."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._repo = BudgetRepository(session)
        self._category_repo = CategoryRepository(session)
        self._audit = AuditService(session)

    async def _validate_expense_categories(
        self, *, user_id: UUID, category_ids: list[UUID]
    ) -> None:
        if not category_ids:
            return
        await self._category_repo.ensure_system_categories_seeded()
        for cat_id in category_ids:
            cat = await self._category_repo.get_accessible_by_id(
                category_id=cat_id,
                user_id=user_id,
            )
            if cat is None:
                raise CategoryNotFoundError()
            if cat.category_type != "expense":
                raise CategoryTypeMismatchError(
                    f"Category '{cat.name}' must be an expense category for budget allocations."
                )

    async def _build_budget_response(self, *, user_id: UUID, budget: Budget) -> BudgetResponse:
        cat_ids = [a.category_id for a in budget.category_allocations]
        cat_names = await self._repo.get_category_names(cat_ids)

        spent_total, spent_by_cat = await self._repo.compute_spent_by_category(
            user_id=user_id,
            currency=budget.currency,
            start_date=budget.start_date,
            end_date=budget.end_date,
            category_ids=cat_ids or None,
        )

        alloc_responses: list[BudgetAllocationResponse] = []
        for alloc in budget.category_allocations:
            cat_spent = _q(spent_by_cat.get(alloc.category_id, Decimal("0.00")))
            allocated = _q(alloc.allocated_amount)
            remaining = _q(allocated - cat_spent)
            pct = (
                _q((cat_spent / allocated) * Decimal("100.00"))
                if allocated > Decimal("0.00")
                else Decimal("0.00")
            )
            alloc_responses.append(
                BudgetAllocationResponse(
                    id=alloc.id,
                    budget_id=budget.id,
                    category_id=alloc.category_id,
                    category_name=cat_names.get(alloc.category_id, "Unknown"),
                    allocated_amount=allocated,
                    spent_amount=cat_spent,
                    remaining_amount=remaining,
                    spending_percentage=pct,
                    is_exceeded=(cat_spent > allocated),
                )
            )

        total_amt = _q(budget.total_amount)
        remaining_total, spending_pct, threshold_breached, is_exceeded = compute_utilization(
            limit_amount=total_amt,
            spent_amount=spent_total,
            alert_threshold=Decimal(str(budget.alert_threshold)),
        )
        threshold = Decimal(str(budget.alert_threshold))

        return BudgetResponse(
            id=budget.id,
            user_id=budget.user_id,
            name=budget.name,
            description=budget.description,
            total_amount=total_amt,
            currency=budget.currency,
            budget_type=cast(BudgetTypeLiteral, budget.budget_type),
            start_date=budget.start_date,
            end_date=budget.end_date,
            alert_threshold=threshold,
            status=cast(BudgetStatusLiteral, budget.status),
            spent_amount=spent_total,
            remaining_amount=remaining_total,
            spending_percentage=spending_pct,
            is_threshold_breached=threshold_breached,
            is_exceeded=is_exceeded,
            category_allocations=alloc_responses,
            created_at=budget.created_at,
            updated_at=budget.updated_at,
        )

    async def create_budget(self, *, user_id: UUID, payload: BudgetCreate) -> BudgetResponse:
        """Create a budget and validate optional initial category allocations."""
        seen_cats: set[UUID] = set()
        alloc_sum = Decimal("0.00")
        for item in payload.categories:
            if item.category_id in seen_cats:
                raise DuplicateBudgetCategoryError()
            seen_cats.add(item.category_id)
            alloc_sum += item.allocated_amount

        if alloc_sum > payload.total_amount:
            raise BudgetAllocationExceedsTotalError()

        await self._validate_expense_categories(user_id=user_id, category_ids=list(seen_cats))

        budget = Budget(
            user_id=user_id,
            name=payload.name,
            description=payload.description,
            total_amount=payload.total_amount,
            currency=payload.currency,
            budget_type=payload.budget_type,
            start_date=payload.start_date,
            end_date=payload.end_date,
            alert_threshold=payload.alert_threshold,
            status="active",
            category_allocations=[
                BudgetCategory(
                    category_id=item.category_id,
                    allocated_amount=item.allocated_amount,
                )
                for item in payload.categories
            ],
        )
        await self._repo.create(budget)
        await self._audit.record(
            user_id=user_id,
            action="budget.created",
            entity_type="budget",
            entity_id=budget.id,
            metadata={"name": budget.name, "total_amount": str(budget.total_amount)},
        )
        await self._session.commit()
        await invalidate_analytics_for_user(user_id)
        loaded = await self._repo.get_by_id_for_user(budget_id=budget.id, user_id=user_id)
        assert loaded is not None
        return await self._build_budget_response(user_id=user_id, budget=loaded)

    async def list_budgets(
        self,
        *,
        user_id: UUID,
        status: str | None = None,
        currency: str | None = None,
        active_on: datetime | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[BudgetResponse], int]:
        """List paginated budgets with live transaction utilization."""
        rows, total = await self._repo.list_paginated(
            user_id=user_id,
            status=status,
            currency=currency,
            active_on=active_on,
            page=page,
            page_size=page_size,
        )
        responses = [await self._build_budget_response(user_id=user_id, budget=b) for b in rows]
        return responses, total

    async def get_budget(self, *, user_id: UUID, budget_id: UUID) -> BudgetResponse:
        """Fetch a single budget strictly owned by user_id."""
        budget = await self._repo.get_by_id_for_user(budget_id=budget_id, user_id=user_id)
        if budget is None:
            raise BudgetNotFoundError()
        return await self._build_budget_response(user_id=user_id, budget=budget)

    async def update_budget(
        self,
        *,
        user_id: UUID,
        budget_id: UUID,
        payload: BudgetUpdate,
    ) -> BudgetResponse:
        """Update budget settings and re-validate date/allocation invariants."""
        budget = await self._repo.get_by_id_for_user(budget_id=budget_id, user_id=user_id)
        if budget is None:
            raise BudgetNotFoundError()

        updates = payload.model_dump(exclude_unset=True)
        new_start = updates.get("start_date", budget.start_date)
        new_end = updates.get("end_date", budget.end_date)
        if new_end < new_start:
            raise BudgetAllocationExceedsTotalError("end_date must be on or after start_date.")

        new_total = updates.get("total_amount", budget.total_amount)
        alloc_sum = sum(
            (Decimal(str(a.allocated_amount)) for a in budget.category_allocations),
            Decimal("0.00"),
        )
        if alloc_sum > new_total:
            raise BudgetAllocationExceedsTotalError()

        for field, value in updates.items():
            setattr(budget, field, value)

        if updates:
            await self._audit.record(
                user_id=user_id,
                action="budget.updated",
                entity_type="budget",
                entity_id=budget.id,
                metadata=updates,
            )
            await self._session.commit()
            await invalidate_analytics_for_user(user_id)
            loaded = await self._repo.get_by_id_for_user(budget_id=budget.id, user_id=user_id)
            assert loaded is not None
            budget = loaded

        return await self._build_budget_response(user_id=user_id, budget=budget)

    async def delete_budget(self, *, user_id: UUID, budget_id: UUID) -> None:
        """Delete a user-owned budget."""
        budget = await self._repo.get_by_id_for_user(budget_id=budget_id, user_id=user_id)
        if budget is None:
            raise BudgetNotFoundError()

        await self._repo.delete(budget)
        await self._audit.record(
            user_id=user_id,
            action="budget.deleted",
            entity_type="budget",
            entity_id=budget_id,
            metadata={"name": budget.name},
        )
        await self._session.commit()
        await invalidate_analytics_for_user(user_id)

    async def add_category_allocation(
        self,
        *,
        user_id: UUID,
        budget_id: UUID,
        payload: BudgetAllocationCreate,
    ) -> BudgetResponse:
        """Add a category allocation to an existing budget."""
        budget = await self._repo.get_by_id_for_user(budget_id=budget_id, user_id=user_id)
        if budget is None:
            raise BudgetNotFoundError()

        if any(a.category_id == payload.category_id for a in budget.category_allocations):
            raise DuplicateBudgetCategoryError()

        current_alloc_sum = sum(
            (Decimal(str(a.allocated_amount)) for a in budget.category_allocations),
            Decimal("0.00"),
        )
        if current_alloc_sum + payload.allocated_amount > budget.total_amount:
            raise BudgetAllocationExceedsTotalError()

        await self._validate_expense_categories(user_id=user_id, category_ids=[payload.category_id])

        budget.category_allocations.append(
            BudgetCategory(
                category_id=payload.category_id,
                allocated_amount=payload.allocated_amount,
            )
        )
        await self._audit.record(
            user_id=user_id,
            action="budget.allocation_added",
            entity_type="budget",
            entity_id=budget.id,
            metadata={"category_id": str(payload.category_id)},
        )
        await self._session.commit()
        await invalidate_analytics_for_user(user_id)
        loaded = await self._repo.get_by_id_for_user(budget_id=budget.id, user_id=user_id)
        assert loaded is not None
        return await self._build_budget_response(user_id=user_id, budget=loaded)

    async def update_category_allocation(
        self,
        *,
        user_id: UUID,
        budget_id: UUID,
        allocation_id: UUID,
        payload: BudgetAllocationUpdate,
    ) -> BudgetResponse:
        """Update allocated amount for a category inside a budget."""
        budget = await self._repo.get_by_id_for_user(budget_id=budget_id, user_id=user_id)
        if budget is None:
            raise BudgetNotFoundError()

        alloc = await self._repo.get_allocation(budget_id=budget.id, allocation_id=allocation_id)
        if alloc is None:
            raise BudgetAllocationNotFoundError()

        other_sum = sum(
            (
                Decimal(str(a.allocated_amount))
                for a in budget.category_allocations
                if a.id != allocation_id
            ),
            Decimal("0.00"),
        )
        if other_sum + payload.allocated_amount > budget.total_amount:
            raise BudgetAllocationExceedsTotalError()

        alloc.allocated_amount = payload.allocated_amount
        await self._audit.record(
            user_id=user_id,
            action="budget.allocation_updated",
            entity_type="budget",
            entity_id=budget.id,
            metadata={"allocation_id": str(allocation_id)},
        )
        await self._session.commit()
        await invalidate_analytics_for_user(user_id)
        loaded = await self._repo.get_by_id_for_user(budget_id=budget.id, user_id=user_id)
        assert loaded is not None
        return await self._build_budget_response(user_id=user_id, budget=loaded)

    async def delete_category_allocation(
        self,
        *,
        user_id: UUID,
        budget_id: UUID,
        allocation_id: UUID,
    ) -> BudgetResponse:
        """Remove a category allocation from a budget."""
        budget = await self._repo.get_by_id_for_user(budget_id=budget_id, user_id=user_id)
        if budget is None:
            raise BudgetNotFoundError()

        alloc = await self._repo.get_allocation(budget_id=budget.id, allocation_id=allocation_id)
        if alloc is None:
            raise BudgetAllocationNotFoundError()

        await self._session.delete(alloc)
        await self._session.commit()
        await invalidate_analytics_for_user(user_id)
        loaded = await self._repo.get_by_id_for_user(budget_id=budget.id, user_id=user_id)
        assert loaded is not None
        return await self._build_budget_response(user_id=user_id, budget=loaded)

    async def get_budget_analytics(
        self, *, user_id: UUID, budget_id: UUID
    ) -> BudgetAnalyticsResponse:
        """Compare budget utilization against the immediate prior equal-length period."""
        budget = await self._repo.get_by_id_for_user(budget_id=budget_id, user_id=user_id)
        if budget is None:
            raise BudgetNotFoundError()

        current = await self._build_budget_response(user_id=user_id, budget=budget)
        span = budget.end_date - budget.start_date
        prev_end = budget.start_date - timedelta(microseconds=1)
        prev_start = prev_end - span

        cat_ids = [a.category_id for a in budget.category_allocations]
        prev_spent, _ = await self._repo.compute_spent_by_category(
            user_id=user_id,
            currency=budget.currency,
            start_date=prev_start,
            end_date=prev_end,
            category_ids=cat_ids or None,
        )
        change_amt = _q(current.spent_amount - prev_spent)
        change_pct = (
            _q((change_amt / prev_spent) * Decimal("100.00"))
            if prev_spent > Decimal("0.00")
            else Decimal("0.00")
        )

        return BudgetAnalyticsResponse(
            budget=current,
            previous_period_start=prev_start,
            previous_period_end=prev_end,
            previous_period_spent=prev_spent,
            period_change_amount=change_amt,
            period_change_percent=change_pct,
        )

    async def list_budget_transactions(
        self,
        *,
        user_id: UUID,
        budget_id: UUID,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[Transaction], int]:
        """List eligible transactions counted toward a budget."""
        budget = await self._repo.get_by_id_for_user(budget_id=budget_id, user_id=user_id)
        if budget is None:
            raise BudgetNotFoundError()
        return await self._repo.list_budget_transactions(
            user_id=user_id,
            budget=budget,
            page=page,
            page_size=page_size,
        )

    async def get_overview(
        self, *, user_id: UUID, currency: str = "INR"
    ) -> BudgetsOverviewResponse:
        """Compute deduplicated global budget performance across active budgets."""
        active_budgets = await self._repo.list_active_by_currency(
            user_id=user_id,
            currency=currency,
        )
        budget_responses = [
            await self._build_budget_response(user_id=user_id, budget=b) for b in active_budgets
        ]
        total_budgeted = _q(sum((b.total_amount for b in budget_responses), Decimal("0.00")))
        dedup_spent = await self._repo.compute_deduplicated_spent(
            user_id=user_id,
            currency=currency,
            budgets=active_budgets,
        )
        remaining = _q(total_budgeted - dedup_spent)
        overall_pct = (
            _q((dedup_spent / total_budgeted) * Decimal("100.00"))
            if total_budgeted > Decimal("0.00")
            else Decimal("0.00")
        )

        return BudgetsOverviewResponse(
            currency=currency,
            active_budgets_count=len(budget_responses),
            total_budgeted_amount=total_budgeted,
            deduplicated_total_spent=dedup_spent,
            total_remaining_amount=remaining,
            overall_utilization_percent=overall_pct,
            threshold_breached_count=sum(1 for b in budget_responses if b.is_threshold_breached),
            exceeded_count=sum(1 for b in budget_responses if b.is_exceeded),
            budgets=budget_responses,
        )
