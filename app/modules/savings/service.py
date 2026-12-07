"""Application service for Savings Goals, contributions, and completion estimates."""

from datetime import UTC, datetime, timedelta
from decimal import ROUND_CEILING, Decimal
from typing import cast
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import MONEY_QUANTIZE
from app.modules.audit.service import AuditService
from app.modules.savings.exceptions import (
    ContributionLimitExceededError,
    SavingsGoalNotFoundError,
)
from app.modules.savings.models import GoalContribution, SavingsGoal
from app.modules.savings.repository import SavingsRepository
from app.modules.savings.schemas import (
    GoalContributionCreate,
    GoalContributionResponse,
    GoalProgressResponse,
    GoalStatusLiteral,
    SavingsGoalCreate,
    SavingsGoalResponse,
    SavingsGoalUpdate,
    SavingsOverviewResponse,
)
from app.modules.transactions.idempotency import IdempotencyService, compute_request_hash
from app.modules.transactions.schemas import TransferCreate
from app.modules.transactions.service import TransferService


def _q(val: Decimal) -> Decimal:
    return val.quantize(MONEY_QUANTIZE)


def _as_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def compute_goal_metrics(
    *,
    target_amount: Decimal,
    current_amount: Decimal,
    created_at: datetime,
    target_date: datetime,
    now: datetime | None = None,
) -> tuple[Decimal, Decimal, int, Decimal, Decimal, Decimal, datetime | None, bool]:
    """Compute exact Decimal progress, required monthly savings, and estimated completion date."""
    ref_now = now or datetime.now(UTC)
    target = _q(target_amount)
    current = _q(current_amount)
    remaining = _q(max(Decimal("0.00"), target - current))
    is_completed = current >= target

    if target > Decimal("0.00"):
        progress_pct = min(Decimal("100.00"), _q((current / target) * Decimal("100.00")))
    else:
        progress_pct = Decimal("0.00")

    days_remaining = max(0, (_as_utc(target_date) - ref_now).days)
    months_remaining = (
        Decimal(days_remaining) / Decimal("30.4375") if days_remaining > 0 else Decimal("0")
    ).quantize(Decimal("0.01"))

    if is_completed:
        required_monthly = Decimal("0.00")
    elif months_remaining >= Decimal("1.00"):
        required_monthly = _q(remaining / months_remaining)
    else:
        required_monthly = remaining

    elapsed_days = max(1, (ref_now - _as_utc(created_at)).days)
    elapsed_months = max(Decimal("1.00"), (Decimal(elapsed_days) / Decimal("30.4375")))
    average_monthly_pace = (
        _q(current / elapsed_months) if current > Decimal("0.00") else Decimal("0.00")
    )

    est_completion: datetime | None = None
    if is_completed:
        est_completion = ref_now
    elif average_monthly_pace > Decimal("0.00"):
        months_needed = (remaining / average_monthly_pace).to_integral_value(rounding=ROUND_CEILING)
        days_needed = int(months_needed * Decimal("30"))
        est_completion = ref_now + timedelta(days=days_needed)

    return (
        remaining,
        progress_pct,
        days_remaining,
        months_remaining,
        required_monthly,
        average_monthly_pace,
        est_completion,
        is_completed,
    )


class SavingsService:
    """Manages savings goals, contributions, projections, and optional core transfers."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._repo = SavingsRepository(session)
        self._audit = AuditService(session)
        self._idempotency = IdempotencyService(session)
        self._transfer_service = TransferService(session)

    def _to_goal_dto(self, goal: SavingsGoal) -> SavingsGoalResponse:
        (
            remaining,
            progress_pct,
            _,
            _,
            req_monthly,
            _,
            est_completion,
            is_completed,
        ) = compute_goal_metrics(
            target_amount=goal.target_amount,
            current_amount=goal.current_amount,
            created_at=goal.created_at,
            target_date=goal.target_date,
        )
        return SavingsGoalResponse(
            id=goal.id,
            user_id=goal.user_id,
            name=goal.name,
            description=goal.description,
            target_amount=_q(goal.target_amount),
            current_amount=_q(goal.current_amount),
            remaining_amount=remaining,
            progress_percentage=progress_pct,
            estimated_monthly_contribution=req_monthly,
            estimated_completion_date=est_completion,
            is_completed=is_completed,
            currency=goal.currency,
            target_date=goal.target_date,
            category=goal.category,
            icon_name=goal.icon_name,
            status=cast(GoalStatusLiteral, goal.status),
            created_at=goal.created_at,
            updated_at=goal.updated_at,
        )

    async def create_goal(
        self, *, user_id: UUID, payload: SavingsGoalCreate
    ) -> SavingsGoalResponse:
        """Create a savings goal, recording initial contribution if current_amount > 0."""
        status = "completed" if payload.current_amount >= payload.target_amount else "active"
        goal = SavingsGoal(
            user_id=user_id,
            name=payload.name,
            description=payload.description,
            target_amount=payload.target_amount,
            current_amount=payload.current_amount,
            currency=payload.currency,
            target_date=payload.target_date,
            category=payload.category,
            icon_name=payload.icon_name,
            status=status,
        )
        await self._repo.create_goal(goal)
        if payload.current_amount > Decimal("0.00"):
            await self._repo.add_contribution(
                GoalContribution(
                    goal_id=goal.id,
                    user_id=user_id,
                    amount=payload.current_amount,
                    contribution_type="deposit",
                    notes="Initial goal balance",
                    contribution_date=datetime.now(UTC),
                )
            )
        await self._audit.record(
            user_id=user_id,
            action="savings_goal.created",
            entity_type="savings_goal",
            entity_id=goal.id,
            metadata={"target_amount": str(goal.target_amount), "currency": goal.currency},
        )
        await self._session.commit()
        from app.modules.analytics.cache import invalidate_analytics_for_user

        await invalidate_analytics_for_user(user_id)
        await self._session.refresh(goal)
        return self._to_goal_dto(goal)

    async def list_goals(
        self,
        *,
        user_id: UUID,
        status: str | None = None,
        currency: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[SavingsGoalResponse], int]:
        """List user-owned savings goals paginated."""
        rows, total = await self._repo.list_goals_paginated(
            user_id=user_id,
            status=status,
            currency=currency,
            page=page,
            page_size=page_size,
        )
        return [self._to_goal_dto(g) for g in rows], total

    async def get_goal(self, *, user_id: UUID, goal_id: UUID) -> SavingsGoalResponse:
        """Fetch a single savings goal owned by user_id."""
        goal = await self._repo.get_goal_for_user(goal_id=goal_id, user_id=user_id)
        if goal is None:
            raise SavingsGoalNotFoundError()
        return self._to_goal_dto(goal)

    async def update_goal(
        self,
        *,
        user_id: UUID,
        goal_id: UUID,
        payload: SavingsGoalUpdate,
    ) -> SavingsGoalResponse:
        """Update goal details and recalculate completion status."""
        goal = await self._repo.get_goal_for_user(goal_id=goal_id, user_id=user_id, for_update=True)
        if goal is None:
            raise SavingsGoalNotFoundError()

        updates = payload.model_dump(exclude_unset=True)
        for field, value in updates.items():
            setattr(goal, field, value)

        if "status" not in updates and goal.status != "archived":
            goal.status = "completed" if goal.current_amount >= goal.target_amount else "active"

        if updates:
            await self._audit.record(
                user_id=user_id,
                action="savings_goal.updated",
                entity_type="savings_goal",
                entity_id=goal.id,
                metadata=updates,
            )
            await self._session.commit()
            from app.modules.analytics.cache import invalidate_analytics_for_user

            await invalidate_analytics_for_user(user_id)
            await self._session.refresh(goal)
        return self._to_goal_dto(goal)

    async def delete_goal(self, *, user_id: UUID, goal_id: UUID) -> None:
        """Delete a user-owned savings goal."""
        goal = await self._repo.get_goal_for_user(goal_id=goal_id, user_id=user_id)
        if goal is None:
            raise SavingsGoalNotFoundError()

        await self._repo.delete_goal(goal)
        await self._audit.record(
            user_id=user_id,
            action="savings_goal.deleted",
            entity_type="savings_goal",
            entity_id=goal_id,
            metadata={"name": goal.name},
        )
        await self._session.commit()
        from app.modules.analytics.cache import invalidate_analytics_for_user

        await invalidate_analytics_for_user(user_id)

    async def record_contribution(
        self,
        *,
        user_id: UUID,
        goal_id: UUID,
        payload: GoalContributionCreate,
        idempotency_key: str | None = None,
    ) -> tuple[GoalContributionResponse, bool]:
        """Log deposit/withdrawal against goal with optional real core transfer."""
        request_hash = ""
        if idempotency_key:
            request_hash = compute_request_hash(
                {"goal_id": str(goal_id), **payload.model_dump(mode="json", exclude_unset=True)}
            )
            replay = await self._idempotency.get_replay_record(
                user_id=user_id,
                operation="savings_contribution",
                idempotency_key=idempotency_key,
                request_hash=request_hash,
            )
            if replay is not None:
                return GoalContributionResponse.model_validate(replay.response_body["data"]), True

        goal = await self._repo.get_goal_for_user(goal_id=goal_id, user_id=user_id, for_update=True)
        if goal is None:
            raise SavingsGoalNotFoundError()
        if goal.status == "archived":
            raise ContributionLimitExceededError("Cannot contribute to an archived savings goal.")

        amount = _q(payload.amount)
        if payload.contribution_type == "withdrawal":
            if _q(goal.current_amount) < amount:
                raise ContributionLimitExceededError(
                    "Withdrawal amount cannot exceed current saved goal amount."
                )
            goal.current_amount = _q(goal.current_amount - amount)
        elif payload.contribution_type == "deposit":
            goal.current_amount = _q(goal.current_amount + amount)
        else:  # adjustment
            goal.current_amount = amount

        linked_tx_id: UUID | None = None
        if payload.execute_account_transfer:
            assert payload.source_account_id is not None
            assert payload.destination_account_id is not None
            transfer_res, _ = await self._transfer_service.execute_transfer(
                user_id=user_id,
                payload=TransferCreate(
                    source_account_id=payload.source_account_id,
                    destination_account_id=payload.destination_account_id,
                    amount=amount,
                    description=f"Savings goal ({payload.contribution_type}): {goal.name}",
                    transaction_date=payload.contribution_date,
                    notes=payload.notes,
                ),
                auto_commit=False,
            )
            linked_tx_id = transfer_res.transaction_id

        goal.status = "completed" if goal.current_amount >= goal.target_amount else "active"

        contrib = GoalContribution(
            goal_id=goal.id,
            user_id=user_id,
            amount=amount,
            contribution_type=payload.contribution_type,
            transaction_id=linked_tx_id,
            notes=payload.notes,
            contribution_date=payload.contribution_date,
        )
        await self._repo.add_contribution(contrib)
        await self._audit.record(
            user_id=user_id,
            action="savings_goal.contribution_recorded",
            entity_type="savings_goal",
            entity_id=goal.id,
            metadata={
                "contribution_id": str(contrib.id),
                "type": payload.contribution_type,
                "amount": str(amount),
                "executed_transfer": payload.execute_account_transfer,
            },
        )

        dto = GoalContributionResponse.model_validate(contrib)
        if idempotency_key:
            await self._idempotency.save_record(
                user_id=user_id,
                operation="savings_contribution",
                idempotency_key=idempotency_key,
                request_hash=request_hash,
                status_code=201,
                response_body={"data": dto.model_dump(mode="json")},
                resource_id=contrib.id,
            )

        await self._session.commit()
        from app.modules.analytics.cache import invalidate_analytics_for_user

        await invalidate_analytics_for_user(user_id)
        await self._session.refresh(contrib)
        return GoalContributionResponse.model_validate(contrib), False

    async def list_contributions(
        self,
        *,
        user_id: UUID,
        goal_id: UUID,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[GoalContributionResponse], int]:
        """List contribution history for a user-owned goal."""
        goal = await self._repo.get_goal_for_user(goal_id=goal_id, user_id=user_id)
        if goal is None:
            raise SavingsGoalNotFoundError()
        rows, total = await self._repo.list_contributions(
            goal_id=goal.id,
            user_id=user_id,
            page=page,
            page_size=page_size,
        )
        return [GoalContributionResponse.model_validate(r) for r in rows], total

    async def get_progress(self, *, user_id: UUID, goal_id: UUID) -> GoalProgressResponse:
        """Compute detailed completion and monthly contribution projections."""
        goal = await self._repo.get_goal_for_user(goal_id=goal_id, user_id=user_id)
        if goal is None:
            raise SavingsGoalNotFoundError()
        (
            remaining,
            progress_pct,
            days_rem,
            months_rem,
            req_monthly,
            avg_pace,
            est_completion,
            is_completed,
        ) = compute_goal_metrics(
            target_amount=goal.target_amount,
            current_amount=goal.current_amount,
            created_at=goal.created_at,
            target_date=goal.target_date,
        )
        return GoalProgressResponse(
            goal_id=goal.id,
            name=goal.name,
            currency=goal.currency,
            target_amount=_q(goal.target_amount),
            current_amount=_q(goal.current_amount),
            remaining_amount=remaining,
            progress_percentage=progress_pct,
            days_remaining=days_rem,
            months_remaining=months_rem,
            required_monthly_contribution=req_monthly,
            average_monthly_pace=avg_pace,
            estimated_completion_date=est_completion,
            is_completed=is_completed,
        )

    async def get_overview(
        self, *, user_id: UUID, currency: str = "INR"
    ) -> SavingsOverviewResponse:
        """Aggregate portfolio savings goal progress for user_id."""
        goals = await self._repo.list_all_for_overview(user_id=user_id, currency=currency)
        dtos = [self._to_goal_dto(g) for g in goals]
        total_target = _q(sum((g.target_amount for g in dtos), Decimal("0.00")))
        total_saved = _q(sum((g.current_amount for g in dtos), Decimal("0.00")))
        total_rem = _q(max(Decimal("0.00"), total_target - total_saved))
        overall_pct = (
            min(Decimal("100.00"), _q((total_saved / total_target) * Decimal("100.00")))
            if total_target > Decimal("0.00")
            else Decimal("0.00")
        )
        return SavingsOverviewResponse(
            currency=currency,
            total_goals=len(dtos),
            active_goals=sum(1 for g in dtos if g.status == "active"),
            completed_goals=sum(1 for g in dtos if g.is_completed),
            total_target_amount=total_target,
            total_saved_amount=total_saved,
            total_remaining_amount=total_rem,
            overall_progress_percentage=overall_pct,
            goals=dtos,
        )
