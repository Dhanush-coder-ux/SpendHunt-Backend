"""Async SQLAlchemy repository for M8 recommendations, feedback, preferences, scenarios, plans."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.modules.recommendations.models import (
    FinancialActionItem,
    FinancialActionPlan,
    FinancialRecommendation,
    FinancialScenario,
    RecommendationFeedback,
    RecommendationPreference,
)

_ACTIVE_STATUSES = ("generated", "active", "viewed", "accepted")


class RecommendationRepository:
    """Strictly user_id-isolated persistence repository for Milestone 8."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # ------------------------------------------------------------------
    # Preferences
    # ------------------------------------------------------------------

    async def get_or_create_preferences(self, user_id: UUID) -> RecommendationPreference:
        stmt = select(RecommendationPreference).where(RecommendationPreference.user_id == user_id)
        pref = (await self.session.execute(stmt)).scalar_one_or_none()
        if pref is None:
            pref = RecommendationPreference(
                user_id=user_id,
                disabled_categories=[],
                category_weights={},
                preferred_explanation_style="concise",
                emergency_fund_target_months=6,
                target_savings_rate_percent=Decimal("20.00"),
                max_active_recommendations=8,
                generation_frequency="weekly",
                cooldown_days=7,
            )
            self.session.add(pref)
            await self.session.flush()
        return pref

    # ------------------------------------------------------------------
    # Recommendations & Dedupe / Expiry
    # ------------------------------------------------------------------

    async def expire_stale_recommendations(self, *, user_id: UUID | None = None) -> int:
        now = datetime.now(UTC)
        stmt = (
            update(FinancialRecommendation)
            .where(
                FinancialRecommendation.status.in_(("generated", "active", "viewed")),
                FinancialRecommendation.expires_at < now,
            )
            .values(status="expired")
        )
        if user_id is not None:
            stmt = stmt.where(FinancialRecommendation.user_id == user_id)
        res = await self.session.execute(stmt)
        return int(getattr(res, "rowcount", 0) or 0)

    async def get_active_and_cooldown_dedupe_keys(
        self, *, user_id: UUID, cooldown_days: int
    ) -> tuple[set[str], set[str]]:
        now = datetime.now(UTC)
        active_stmt = select(FinancialRecommendation.dedupe_key).where(
            FinancialRecommendation.user_id == user_id,
            FinancialRecommendation.status.in_(_ACTIVE_STATUSES),
            FinancialRecommendation.expires_at >= now,
        )
        active_keys = set((await self.session.execute(active_stmt)).scalars().all())

        cutoff = now - timedelta(days=max(0, cooldown_days))
        cooldown_stmt = select(FinancialRecommendation.dedupe_key).where(
            FinancialRecommendation.user_id == user_id,
            FinancialRecommendation.status.in_(("dismissed", "rejected", "completed")),
            FinancialRecommendation.generated_at >= cutoff,
        )
        cooldown_keys = set((await self.session.execute(cooldown_stmt)).scalars().all())
        return active_keys, cooldown_keys

    async def create_recommendations(
        self, rows: list[FinancialRecommendation]
    ) -> list[FinancialRecommendation]:
        for r in rows:
            self.session.add(r)
        await self.session.flush()
        return rows

    async def get_recommendation(
        self, *, user_id: UUID, recommendation_id: UUID
    ) -> FinancialRecommendation | None:
        stmt = select(FinancialRecommendation).where(
            FinancialRecommendation.id == recommendation_id,
            FinancialRecommendation.user_id == user_id,
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def list_active_recommendations(
        self, *, user_id: UUID, currency: str | None = None, limit: int = 20
    ) -> list[FinancialRecommendation]:
        now = datetime.now(UTC)
        stmt = select(FinancialRecommendation).where(
            FinancialRecommendation.user_id == user_id,
            FinancialRecommendation.status.in_(_ACTIVE_STATUSES),
            FinancialRecommendation.expires_at >= now,
        )
        if currency:
            stmt = stmt.where(FinancialRecommendation.currency == currency)
        stmt = stmt.order_by(
            FinancialRecommendation.priority_score.desc(),
            FinancialRecommendation.created_at.desc(),
        ).limit(limit)
        return list((await self.session.execute(stmt)).scalars().all())

    async def list_recommendations_history(
        self,
        *,
        user_id: UUID,
        status: str | None = None,
        category: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[FinancialRecommendation], int]:
        base = select(FinancialRecommendation).where(FinancialRecommendation.user_id == user_id)
        if status:
            base = base.where(FinancialRecommendation.status == status)
        if category:
            base = base.where(FinancialRecommendation.category == category)
        total = int(
            (
                await self.session.execute(select(func.count()).select_from(base.subquery()))
            ).scalar_one()
            or 0
        )
        stmt = (
            base.order_by(FinancialRecommendation.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        items = list((await self.session.execute(stmt)).scalars().all())
        return items, total

    async def create_feedback(self, fb: RecommendationFeedback) -> RecommendationFeedback:
        self.session.add(fb)
        await self.session.flush()
        return fb

    # ------------------------------------------------------------------
    # What-If Scenarios
    # ------------------------------------------------------------------

    async def create_scenario(self, scenario: FinancialScenario) -> FinancialScenario:
        self.session.add(scenario)
        await self.session.flush()
        return scenario

    async def get_scenario(self, *, user_id: UUID, scenario_id: UUID) -> FinancialScenario | None:
        stmt = select(FinancialScenario).where(
            FinancialScenario.id == scenario_id,
            FinancialScenario.user_id == user_id,
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def list_scenarios(
        self, *, user_id: UUID, page: int = 1, page_size: int = 20
    ) -> tuple[list[FinancialScenario], int]:
        base = select(FinancialScenario).where(FinancialScenario.user_id == user_id)
        total = int(
            (
                await self.session.execute(select(func.count()).select_from(base.subquery()))
            ).scalar_one()
            or 0
        )
        stmt = (
            base.order_by(FinancialScenario.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        items = list((await self.session.execute(stmt)).scalars().all())
        return items, total

    async def delete_scenario(self, *, user_id: UUID, scenario_id: UUID) -> bool:
        row = await self.get_scenario(user_id=user_id, scenario_id=scenario_id)
        if row is None:
            return False
        await self.session.delete(row)
        await self.session.flush()
        return True

    # ------------------------------------------------------------------
    # Financial Action Plans & Items
    # ------------------------------------------------------------------

    async def create_action_plan(self, plan: FinancialActionPlan) -> FinancialActionPlan:
        self.session.add(plan)
        await self.session.flush()
        return plan

    async def get_action_plan(self, *, user_id: UUID, plan_id: UUID) -> FinancialActionPlan | None:
        stmt = (
            select(FinancialActionPlan)
            .options(selectinload(FinancialActionPlan.items))
            .where(
                FinancialActionPlan.id == plan_id,
                FinancialActionPlan.user_id == user_id,
            )
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def list_action_plans(
        self,
        *,
        user_id: UUID,
        status: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[FinancialActionPlan], int]:
        base = select(FinancialActionPlan).where(FinancialActionPlan.user_id == user_id)
        if status:
            base = base.where(FinancialActionPlan.status == status)
        total = int(
            (
                await self.session.execute(select(func.count()).select_from(base.subquery()))
            ).scalar_one()
            or 0
        )
        stmt = (
            base.options(selectinload(FinancialActionPlan.items))
            .order_by(FinancialActionPlan.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        items = list((await self.session.execute(stmt)).scalars().all())
        return items, total

    async def get_action_item(
        self, *, user_id: UUID, plan_id: UUID, item_id: UUID
    ) -> FinancialActionItem | None:
        stmt = select(FinancialActionItem).where(
            FinancialActionItem.id == item_id,
            FinancialActionItem.action_plan_id == plan_id,
            FinancialActionItem.user_id == user_id,
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()
