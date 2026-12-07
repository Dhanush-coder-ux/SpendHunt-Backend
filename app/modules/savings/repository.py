"""Tenant-isolated repository for SavingsGoal and GoalContribution."""

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.savings.models import GoalContribution, SavingsGoal


class SavingsRepository:
    """Data access layer for user-owned savings goals and contribution history."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create_goal(self, goal: SavingsGoal) -> SavingsGoal:
        """Insert and flush a SavingsGoal."""
        self._session.add(goal)
        await self._session.flush()
        return goal

    async def get_goal_for_user(
        self,
        *,
        goal_id: UUID,
        user_id: UUID,
        for_update: bool = False,
    ) -> SavingsGoal | None:
        """Fetch SavingsGoal strictly owned by user_id."""
        stmt = select(SavingsGoal).where(
            SavingsGoal.id == goal_id,
            SavingsGoal.user_id == user_id,
        )
        if for_update:
            stmt = stmt.with_for_update()
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def list_goals_paginated(
        self,
        *,
        user_id: UUID,
        status: str | None = None,
        currency: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[SavingsGoal], int]:
        """List savings goals for user_id paginated."""
        base_stmt = select(SavingsGoal).where(SavingsGoal.user_id == user_id)
        if status is not None:
            base_stmt = base_stmt.where(SavingsGoal.status == status)
        if currency is not None:
            base_stmt = base_stmt.where(SavingsGoal.currency == currency)

        total = int(
            (
                await self._session.execute(select(func.count()).select_from(base_stmt.subquery()))
            ).scalar_one()
        )
        stmt = (
            base_stmt.order_by(SavingsGoal.target_date.asc(), SavingsGoal.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        items = list((await self._session.execute(stmt)).scalars().all())
        return items, total

    async def list_all_for_overview(self, *, user_id: UUID, currency: str) -> list[SavingsGoal]:
        """Return non-archived goals for overview calculations."""
        stmt = (
            select(SavingsGoal)
            .where(
                SavingsGoal.user_id == user_id,
                SavingsGoal.currency == currency,
                SavingsGoal.status != "archived",
            )
            .order_by(SavingsGoal.target_date.asc())
        )
        return list((await self._session.execute(stmt)).scalars().all())

    async def delete_goal(self, goal: SavingsGoal) -> None:
        """Delete a SavingsGoal and cascade its contributions."""
        await self._session.delete(goal)
        await self._session.flush()

    async def add_contribution(self, contrib: GoalContribution) -> GoalContribution:
        """Persist a new GoalContribution."""
        self._session.add(contrib)
        await self._session.flush()
        return contrib

    async def list_contributions(
        self,
        *,
        goal_id: UUID,
        user_id: UUID,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[GoalContribution], int]:
        """List contributions for a goal strictly scoped to user_id."""
        base_stmt = select(GoalContribution).where(
            GoalContribution.goal_id == goal_id,
            GoalContribution.user_id == user_id,
        )
        total = int(
            (
                await self._session.execute(select(func.count()).select_from(base_stmt.subquery()))
            ).scalar_one()
        )
        stmt = (
            base_stmt.order_by(GoalContribution.contribution_date.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        items = list((await self._session.execute(stmt)).scalars().all())
        return items, total
