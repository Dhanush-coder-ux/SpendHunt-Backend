"""Recommendation generation orchestrator running M8 rules, scoring, and persistence."""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.audit.service import AuditService
from app.modules.notifications.repository import NotificationRepository
from app.modules.recommendations.evaluators.recommendation_evaluator import (
    filter_safe_recommendations,
)
from app.modules.recommendations.explanation import format_recommendation_description
from app.modules.recommendations.intelligence_engine import DeterministicIntelligenceEngine
from app.modules.recommendations.models import FinancialRecommendation
from app.modules.recommendations.prioritization import (
    compute_expiry_timestamp,
    select_prioritized_recommendations,
)
from app.modules.recommendations.repository import RecommendationRepository
from app.modules.recommendations.rules import (
    RecommendationCandidate,
    evaluate_budget_rules,
    evaluate_debt_rules,
    evaluate_emergency_fund_rules,
    evaluate_goal_rules,
    evaluate_savings_rules,
    evaluate_spending_rules,
    evaluate_subscription_rules,
)
from app.modules.recommendations.schemas import (
    ExplanationStyleLiteral,
    FinancialIntelligenceBundle,
)
from app.modules.recommendations.scoring import score_candidate


class RecommendationEngine:
    """Orchestrates deterministic rules, scoring, deduplication, and persistence."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._repo = RecommendationRepository(session)
        self._intel = DeterministicIntelligenceEngine(session)
        self._audit = AuditService(session)
        self._notifications = NotificationRepository(session)

    async def generate_for_user(
        self,
        *,
        user_id: UUID,
        currency: str = "INR",
        force_refresh: bool = False,
        max_results: int | None = None,
    ) -> tuple[list[FinancialRecommendation], FinancialIntelligenceBundle]:
        """Compute intelligence, evaluate rules, deduplicate, score, persist & return."""
        now = datetime.now(UTC)
        await self._repo.expire_stale_recommendations(user_id=user_id)
        prefs = await self._repo.get_or_create_preferences(user_id)

        bundle = await self._intel.build_bundle(
            user_id=user_id,
            currency=currency,
            emergency_fund_target_months=prefs.emergency_fund_target_months,
            target_savings_rate_percent=prefs.target_savings_rate_percent,
        )

        raw_candidates: list[RecommendationCandidate] = []
        raw_candidates.extend(evaluate_spending_rules(bundle))
        raw_candidates.extend(evaluate_savings_rules(bundle))
        raw_candidates.extend(evaluate_emergency_fund_rules(bundle))
        raw_candidates.extend(evaluate_debt_rules(bundle))
        raw_candidates.extend(evaluate_goal_rules(bundle))
        raw_candidates.extend(
            await evaluate_budget_rules(session=self._session, user_id=user_id, currency=currency)
        )
        raw_candidates.extend(
            await evaluate_subscription_rules(
                session=self._session,
                user_id=user_id,
                currency=currency,
                monthly_income=bundle.spending.monthly_income,
            )
        )

        safe_candidates = filter_safe_recommendations(candidates=raw_candidates, bundle=bundle)

        cat_weights = prefs.category_weights or {}
        scored = [
            score_candidate(
                candidate=c,
                monthly_income=bundle.spending.monthly_income,
                data_quality_score=bundle.data_quality_score,
                category_weight=float(cat_weights.get(c.category, 1.0)),
            )
            for c in safe_candidates
        ]

        active_keys, cooldown_keys = await self._repo.get_active_and_cooldown_dedupe_keys(
            user_id=user_id, cooldown_days=prefs.cooldown_days
        )
        cap = max_results if max_results is not None else prefs.max_active_recommendations
        selected = select_prioritized_recommendations(
            scored=scored,
            disabled_categories=set(prefs.disabled_categories or []),
            active_dedupe_keys=active_keys,
            cooldown_dedupe_keys=cooldown_keys,
            max_recommendations=cap,
            force_refresh=force_refresh,
        )

        style: ExplanationStyleLiteral = prefs.preferred_explanation_style  # type: ignore[assignment]
        new_rows: list[FinancialRecommendation] = []
        for item in selected:
            c = item.candidate
            desc = format_recommendation_description(candidate=c, style=style)
            new_rows.append(
                FinancialRecommendation(
                    user_id=user_id,
                    category=c.category,
                    dedupe_key=c.dedupe_key,
                    currency=c.currency,
                    title=c.title[:200],
                    description=desc,
                    recommendation_payload={
                        **c.recommendation_payload,
                        "default_action_steps": c.default_action_steps,
                    },
                    priority=item.priority,
                    priority_score=item.priority_score,
                    priority_explanation=item.priority_explanation,
                    confidence_score=item.confidence_score,
                    estimated_monthly_impact=c.estimated_monthly_impact,
                    estimated_annual_impact=c.estimated_annual_impact,
                    evidence_metadata=c.evidence_metadata,
                    source_snapshot_id=bundle.snapshot_id,
                    status="active",
                    generated_at=now,
                    expires_at=compute_expiry_timestamp(c.category, now=now),
                )
            )

        if new_rows:
            await self._repo.create_recommendations(new_rows)
            top = new_rows[0]
            await self._notifications.create_idempotent(
                user_id=user_id,
                title=f"New {top.priority.upper()} financial recommendation",
                message=top.title,
                category="recommendations",
                event_type="recommendation_generated",
                dedupe_key=f"rec_gen:{now.strftime('%Y-%m-%d')}:{top.dedupe_key}",
                entity_type="financial_recommendation",
                entity_id=top.id,
                action_route=f"/recommendations/{top.id}",
            )
            await self._audit.record(
                user_id=user_id,
                action="recommendations.generated",
                entity_type="financial_recommendation",
                entity_id=top.id,
                metadata={"generated_count": len(new_rows), "currency": currency},
            )

        return new_rows, bundle
