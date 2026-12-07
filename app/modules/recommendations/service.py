"""Application Service for M8 Recommendations, Feedback, Simulations & Action Plans."""

from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import MONEY_QUANTIZE
from app.modules.audit.service import AuditService
from app.modules.notifications.repository import NotificationRepository
from app.modules.recommendations.cache import IntelligenceCacheService
from app.modules.recommendations.engine import RecommendationEngine
from app.modules.recommendations.exceptions import (
    ActionItemNotFoundError,
    ActionPlanNotFoundError,
    RecommendationNotFoundError,
    ScenarioNotFoundError,
)
from app.modules.recommendations.feedback import apply_feedback_to_preferences
from app.modules.recommendations.intelligence_engine import DeterministicIntelligenceEngine
from app.modules.recommendations.models import (
    FinancialActionItem,
    FinancialActionPlan,
    FinancialRecommendation,
    FinancialScenario,
    RecommendationFeedback,
    RecommendationPreference,
)
from app.modules.recommendations.repository import RecommendationRepository
from app.modules.recommendations.schemas import (
    ActionItemCreateRequest,
    ActionItemUpdateRequest,
    ActionPlanCreateRequest,
    ActionPlanUpdateRequest,
    FinancialScenarioCreateRequest,
    RecommendationAcceptRequest,
    RecommendationDismissRequest,
    RecommendationFeedbackCreate,
    RecommendationGenerateRequest,
    RecommendationOverviewResponse,
    RecommendationPreferenceUpdate,
    RecommendationResponse,
)
from app.modules.recommendations.simulation import WhatIfSimulationEngine

_ZERO = Decimal("0.00")


def _compute_plan_progress(items: list[FinancialActionItem]) -> tuple[Decimal, str]:
    active_items = [i for i in items if i.status != "skipped"]
    if not active_items:
        return Decimal("0.00"), "active"
    done_count = sum(1 for i in active_items if i.status == "completed")
    pct = ((Decimal(done_count) / Decimal(len(active_items))) * Decimal("100.00")).quantize(
        MONEY_QUANTIZE
    )
    status_val = "completed" if done_count == len(active_items) else "active"
    return pct, status_val


class RecommendationService:
    """User-scoped facade for M8 Recommendations, Simulations, Preferences & Action Plans."""

    def __init__(
        self,
        *,
        session: AsyncSession,
        redis_client: Redis | None = None,
    ) -> None:
        self._session = session
        self._repo = RecommendationRepository(session)
        self._intel = DeterministicIntelligenceEngine(session)
        self._engine = RecommendationEngine(session)
        self._sim_engine = WhatIfSimulationEngine(session)
        self._cache = IntelligenceCacheService(redis_client, ttl_seconds=300)
        self._audit = AuditService(session)
        self._notifications = NotificationRepository(session)

    # ------------------------------------------------------------------
    # Overview & Recommendations Lifecycle
    # ------------------------------------------------------------------

    async def get_overview(
        self, *, user_id: UUID, currency: str = "INR"
    ) -> RecommendationOverviewResponse:
        epoch = await self._cache.get_user_epoch(user_id)
        cache_key = self._cache.build_key(
            user_id=user_id, scope="overview", currency=currency, epoch=epoch
        )
        cached = await self._cache.get_json(cache_key)
        if cached is not None:
            return RecommendationOverviewResponse.model_validate(cached)

        prefs = await self._repo.get_or_create_preferences(user_id)
        await self._repo.expire_stale_recommendations(user_id=user_id)
        active = await self._repo.list_active_recommendations(
            user_id=user_id, currency=currency, limit=prefs.max_active_recommendations
        )
        bundle = await self._intel.build_bundle(
            user_id=user_id,
            currency=currency,
            emergency_fund_target_months=prefs.emergency_fund_target_months,
            target_savings_rate_percent=prefs.target_savings_rate_percent,
        )
        await self._session.commit()

        crit = sum(1 for r in active if r.priority == "critical")
        high = sum(1 for r in active if r.priority == "high")
        mo_imp = sum((r.estimated_monthly_impact for r in active), _ZERO).quantize(MONEY_QUANTIZE)
        yr_imp = sum((r.estimated_annual_impact for r in active), _ZERO).quantize(MONEY_QUANTIZE)

        resp = RecommendationOverviewResponse(
            currency=currency,
            active_count=len(active),
            critical_count=crit,
            high_count=high,
            total_estimated_monthly_impact=mo_imp,
            total_estimated_annual_impact=yr_imp,
            top_priority_recommendation=(
                RecommendationResponse.model_validate(active[0]) if active else None
            ),
            intelligence_summary=bundle,
        )
        await self._cache.set_json(cache_key, resp.model_dump(mode="json"))
        return resp

    async def generate_recommendations(
        self, *, user_id: UUID, payload: RecommendationGenerateRequest
    ) -> list[FinancialRecommendation]:
        _new_rows, _bundle = await self._engine.generate_for_user(
            user_id=user_id,
            currency=payload.currency,
            force_refresh=payload.force_refresh,
            max_results=payload.max_results,
        )
        await self._session.commit()
        await self._cache.bump_user_epoch(user_id)
        return await self._repo.list_active_recommendations(
            user_id=user_id, currency=payload.currency, limit=payload.max_results or 20
        )

    async def list_active(
        self, *, user_id: UUID, currency: str | None = None
    ) -> list[FinancialRecommendation]:
        await self._repo.expire_stale_recommendations(user_id=user_id)
        await self._session.commit()
        return await self._repo.list_active_recommendations(user_id=user_id, currency=currency)

    async def list_history(
        self,
        *,
        user_id: UUID,
        status: str | None = None,
        category: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[FinancialRecommendation], int]:
        return await self._repo.list_recommendations_history(
            user_id=user_id, status=status, category=category, page=page, page_size=page_size
        )

    async def get_recommendation_detail(
        self, *, user_id: UUID, recommendation_id: UUID
    ) -> FinancialRecommendation:
        rec = await self._repo.get_recommendation(
            user_id=user_id, recommendation_id=recommendation_id
        )
        if rec is None:
            raise RecommendationNotFoundError()
        if rec.viewed_at is None and rec.status in ("generated", "active"):
            rec.viewed_at = datetime.now(UTC)
            rec.status = "viewed"
            await self._session.commit()
            await self._session.refresh(rec)
        return rec

    async def submit_feedback(
        self,
        *,
        user_id: UUID,
        recommendation_id: UUID,
        payload: RecommendationFeedbackCreate,
    ) -> RecommendationFeedback:
        rec = await self._repo.get_recommendation(
            user_id=user_id, recommendation_id=recommendation_id
        )
        if rec is None:
            raise RecommendationNotFoundError()
        prefs = await self._repo.get_or_create_preferences(user_id)

        fb = await self._repo.create_feedback(
            RecommendationFeedback(
                user_id=user_id,
                recommendation_id=rec.id,
                feedback_type=payload.feedback_type,
                reason=payload.reason,
                feedback_metadata=payload.feedback_metadata,
            )
        )
        now = datetime.now(UTC)
        if payload.feedback_type == "accepted":
            rec.status = "accepted"
            rec.accepted_at = rec.accepted_at or now
        elif payload.feedback_type == "rejected":
            rec.status = "rejected"
            rec.dismissed_at = now
        elif payload.feedback_type == "dismissed":
            rec.status = "dismissed"
            rec.dismissed_at = now
        elif payload.feedback_type == "completed":
            rec.status = "completed"
            rec.completed_at = now

        apply_feedback_to_preferences(
            preference=prefs, category=rec.category, feedback_type=payload.feedback_type
        )
        await self._audit.record(
            user_id=user_id,
            action="recommendation.feedback",
            entity_type="financial_recommendation",
            entity_id=rec.id,
            metadata={"feedback_type": payload.feedback_type, "category": rec.category},
        )
        await self._session.commit()
        await self._session.refresh(fb)
        await self._cache.bump_user_epoch(user_id)
        return fb

    async def accept_recommendation(
        self,
        *,
        user_id: UUID,
        recommendation_id: UUID,
        payload: RecommendationAcceptRequest,
    ) -> tuple[FinancialRecommendation, FinancialActionPlan | None]:
        rec = await self._repo.get_recommendation(
            user_id=user_id, recommendation_id=recommendation_id
        )
        if rec is None:
            raise RecommendationNotFoundError()
        prefs = await self._repo.get_or_create_preferences(user_id)
        now = datetime.now(UTC)
        rec.status = "accepted"
        rec.accepted_at = rec.accepted_at or now

        await self._repo.create_feedback(
            RecommendationFeedback(
                user_id=user_id,
                recommendation_id=rec.id,
                feedback_type="accepted",
                reason=payload.reason,
                feedback_metadata={"create_action_plan": payload.create_action_plan},
            )
        )
        apply_feedback_to_preferences(
            preference=prefs, category=rec.category, feedback_type="accepted"
        )

        created_plan: FinancialActionPlan | None = None
        if payload.create_action_plan:
            steps = rec.recommendation_payload.get("default_action_steps") or [
                {"title": f"Review {rec.title}", "description": rec.description[:300]},
                {
                    "title": "Execute verified adjustment manually or via approval",
                    "description": "Review balances before committing any fund movement.",
                },
            ]
            created_plan = FinancialActionPlan(
                user_id=user_id,
                recommendation_id=rec.id,
                title=f"Action Plan: {rec.title[:160]}",
                description=rec.description,
                target_period=payload.target_period,
                status="active",
                progress_percentage=Decimal("0.00"),
                items=[
                    FinancialActionItem(
                        user_id=user_id,
                        recommendation_id=rec.id,
                        title=str(s.get("title", "Action Step"))[:200],
                        description=str(s.get("description", ""))[:1000],
                        sort_order=idx,
                        status="pending",
                    )
                    for idx, s in enumerate(steps)
                ],
            )
            await self._repo.create_action_plan(created_plan)

        await self._session.commit()
        await self._session.refresh(rec)
        if created_plan is not None:
            created_plan = await self._repo.get_action_plan(
                user_id=user_id, plan_id=created_plan.id
            )
        await self._cache.bump_user_epoch(user_id)
        return rec, created_plan

    async def dismiss_recommendation(
        self,
        *,
        user_id: UUID,
        recommendation_id: UUID,
        payload: RecommendationDismissRequest,
    ) -> FinancialRecommendation:
        await self.submit_feedback(
            user_id=user_id,
            recommendation_id=recommendation_id,
            payload=RecommendationFeedbackCreate(
                feedback_type=payload.status,
                reason=payload.reason,
            ),
        )
        rec = await self._repo.get_recommendation(
            user_id=user_id, recommendation_id=recommendation_id
        )
        assert rec is not None
        return rec

    async def get_preferences(self, *, user_id: UUID) -> RecommendationPreference:
        pref = await self._repo.get_or_create_preferences(user_id)
        await self._session.commit()
        return pref

    async def update_preferences(
        self, *, user_id: UUID, payload: RecommendationPreferenceUpdate
    ) -> RecommendationPreference:
        pref = await self._repo.get_or_create_preferences(user_id)
        if payload.disabled_categories is not None:
            pref.disabled_categories = list(dict.fromkeys(payload.disabled_categories))
        if payload.preferred_explanation_style is not None:
            pref.preferred_explanation_style = payload.preferred_explanation_style
        if payload.emergency_fund_target_months is not None:
            pref.emergency_fund_target_months = payload.emergency_fund_target_months
        if payload.target_savings_rate_percent is not None:
            pref.target_savings_rate_percent = payload.target_savings_rate_percent.quantize(
                MONEY_QUANTIZE
            )
        if payload.max_active_recommendations is not None:
            pref.max_active_recommendations = payload.max_active_recommendations
        if payload.generation_frequency is not None:
            pref.generation_frequency = payload.generation_frequency
        if payload.cooldown_days is not None:
            pref.cooldown_days = payload.cooldown_days

        await self._audit.record(
            user_id=user_id,
            action="recommendation_preferences.updated",
            entity_type="recommendation_preference",
            entity_id=pref.id,
        )
        await self._session.commit()
        await self._session.refresh(pref)
        await self._cache.bump_user_epoch(user_id)
        return pref

    # ------------------------------------------------------------------
    # What-If Simulations
    # ------------------------------------------------------------------

    async def create_and_run_simulation(
        self, *, user_id: UUID, payload: FinancialScenarioCreateRequest
    ) -> FinancialScenario:
        calc_results, snap_id = await self._sim_engine.run_simulation(
            user_id=user_id, payload=payload
        )
        scenario = FinancialScenario(
            user_id=user_id,
            scenario_name=payload.scenario_name.strip(),
            scenario_type=payload.scenario_type,
            currency=payload.currency,
            months_ahead=payload.months_ahead,
            input_parameters=payload.model_dump(mode="json"),
            calculated_results=calc_results,
            baseline_snapshot_id=snap_id,
        )
        await self._repo.create_scenario(scenario)
        await self._audit.record(
            user_id=user_id,
            action="financial_scenario.simulated",
            entity_type="financial_scenario",
            entity_id=scenario.id,
            metadata={"scenario_type": payload.scenario_type, "months_ahead": payload.months_ahead},
        )
        await self._session.commit()
        await self._session.refresh(scenario)
        return scenario

    async def get_scenario(self, *, user_id: UUID, scenario_id: UUID) -> FinancialScenario:
        row = await self._repo.get_scenario(user_id=user_id, scenario_id=scenario_id)
        if row is None:
            raise ScenarioNotFoundError()
        return row

    async def list_scenarios(
        self, *, user_id: UUID, page: int = 1, page_size: int = 20
    ) -> tuple[list[FinancialScenario], int]:
        return await self._repo.list_scenarios(user_id=user_id, page=page, page_size=page_size)

    async def delete_scenario(self, *, user_id: UUID, scenario_id: UUID) -> None:
        deleted = await self._repo.delete_scenario(user_id=user_id, scenario_id=scenario_id)
        if not deleted:
            raise ScenarioNotFoundError()
        await self._session.commit()

    # ------------------------------------------------------------------
    # Financial Action Plans
    # ------------------------------------------------------------------

    async def create_action_plan(
        self, *, user_id: UUID, payload: ActionPlanCreateRequest
    ) -> FinancialActionPlan:
        if payload.recommendation_id is not None:
            rec = await self._repo.get_recommendation(
                user_id=user_id, recommendation_id=payload.recommendation_id
            )
            if rec is None:
                raise RecommendationNotFoundError()

        plan = FinancialActionPlan(
            user_id=user_id,
            recommendation_id=payload.recommendation_id,
            title=payload.title.strip(),
            description=payload.description.strip(),
            target_period=payload.target_period,
            status="active",
            progress_percentage=_ZERO,
            items=[
                FinancialActionItem(
                    user_id=user_id,
                    recommendation_id=item.recommendation_id or payload.recommendation_id,
                    title=item.title.strip(),
                    description=item.description.strip(),
                    target_date=item.target_date,
                    sort_order=item.sort_order if item.sort_order else idx,
                    status="pending",
                )
                for idx, item in enumerate(payload.items)
            ],
        )
        await self._repo.create_action_plan(plan)
        await self._session.commit()
        loaded = await self._repo.get_action_plan(user_id=user_id, plan_id=plan.id)
        assert loaded is not None
        return loaded

    async def get_action_plan(self, *, user_id: UUID, plan_id: UUID) -> FinancialActionPlan:
        plan = await self._repo.get_action_plan(user_id=user_id, plan_id=plan_id)
        if plan is None:
            raise ActionPlanNotFoundError()
        return plan

    async def list_action_plans(
        self,
        *,
        user_id: UUID,
        status: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[FinancialActionPlan], int]:
        return await self._repo.list_action_plans(
            user_id=user_id, status=status, page=page, page_size=page_size
        )

    async def update_action_plan(
        self, *, user_id: UUID, plan_id: UUID, payload: ActionPlanUpdateRequest
    ) -> FinancialActionPlan:
        plan = await self._repo.get_action_plan(user_id=user_id, plan_id=plan_id)
        if plan is None:
            raise ActionPlanNotFoundError()
        if payload.title is not None:
            plan.title = payload.title.strip()
        if payload.description is not None:
            plan.description = payload.description.strip()
        if payload.target_period is not None:
            plan.target_period = payload.target_period
        if payload.status is not None:
            plan.status = payload.status
        await self._session.commit()
        loaded = await self._repo.get_action_plan(user_id=user_id, plan_id=plan.id)
        assert loaded is not None
        return loaded

    async def add_action_item(
        self, *, user_id: UUID, plan_id: UUID, payload: ActionItemCreateRequest
    ) -> FinancialActionPlan:
        plan = await self._repo.get_action_plan(user_id=user_id, plan_id=plan_id)
        if plan is None:
            raise ActionPlanNotFoundError()
        item = FinancialActionItem(
            user_id=user_id,
            action_plan_id=plan.id,
            recommendation_id=payload.recommendation_id or plan.recommendation_id,
            title=payload.title.strip(),
            description=payload.description.strip(),
            target_date=payload.target_date,
            sort_order=payload.sort_order if payload.sort_order else len(plan.items),
            status="pending",
        )
        self._session.add(item)
        await self._session.flush()
        plan.items.append(item)
        pct, new_status = _compute_plan_progress(plan.items)
        plan.progress_percentage = pct
        if plan.status != "archived":
            plan.status = new_status
        await self._session.commit()
        loaded = await self._repo.get_action_plan(user_id=user_id, plan_id=plan.id)
        assert loaded is not None
        return loaded

    async def update_action_item(
        self,
        *,
        user_id: UUID,
        plan_id: UUID,
        item_id: UUID,
        payload: ActionItemUpdateRequest,
    ) -> FinancialActionPlan:
        plan = await self._repo.get_action_plan(user_id=user_id, plan_id=plan_id)
        if plan is None:
            raise ActionPlanNotFoundError()
        item = next((i for i in plan.items if i.id == item_id), None)
        if item is None:
            raise ActionItemNotFoundError()

        if payload.title is not None:
            item.title = payload.title.strip()
        if payload.description is not None:
            item.description = payload.description.strip()
        if payload.target_date is not None:
            item.target_date = payload.target_date
        if payload.completion_metadata is not None:
            item.completion_metadata = {**item.completion_metadata, **payload.completion_metadata}
        if payload.status is not None:
            item.status = payload.status
            if payload.status == "completed":
                item.completed_at = item.completed_at or datetime.now(UTC)
            else:
                item.completed_at = None

        pct, new_status = _compute_plan_progress(plan.items)
        plan.progress_percentage = pct
        if plan.status != "archived":
            plan.status = new_status
        if new_status == "completed":
            await self._notifications.create_idempotent(
                user_id=user_id,
                title=f"Action plan completed: {plan.title}",
                message="All active steps in your financial action plan are complete.",
                category="action_plans",
                event_type="action_plan_milestone",
                dedupe_key=f"action_plan_done:{plan.id}",
                entity_type="financial_action_plan",
                entity_id=plan.id,
                action_route=f"/action-plans/{plan.id}",
            )
        await self._session.commit()
        loaded = await self._repo.get_action_plan(user_id=user_id, plan_id=plan.id)
        assert loaded is not None
        return loaded

    async def delete_action_item(
        self, *, user_id: UUID, plan_id: UUID, item_id: UUID
    ) -> FinancialActionPlan:
        plan = await self._repo.get_action_plan(user_id=user_id, plan_id=plan_id)
        if plan is None:
            raise ActionPlanNotFoundError()
        item = next((i for i in plan.items if i.id == item_id), None)
        if item is None:
            raise ActionItemNotFoundError()
        await self._session.delete(item)
        remaining = [i for i in plan.items if i.id != item_id]
        pct, new_status = _compute_plan_progress(remaining)
        plan.progress_percentage = pct
        if plan.status != "archived":
            plan.status = new_status
        await self._session.commit()
        loaded = await self._repo.get_action_plan(user_id=user_id, plan_id=plan.id)
        assert loaded is not None
        return loaded
