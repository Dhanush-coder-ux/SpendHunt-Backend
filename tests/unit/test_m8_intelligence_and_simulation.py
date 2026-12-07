"""Unit tests for M8 deterministic intelligence, scoring, simulation, feedback & Celery."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.security import hash_password
from app.modules.accounts.schemas import AccountCreate
from app.modules.accounts.service import AccountService
from app.modules.investments.schemas import InvestmentCreate
from app.modules.investments.service import InvestmentService
from app.modules.loans.schemas import LoanCreate
from app.modules.loans.service import LoanService
from app.modules.recommendations.engine import RecommendationEngine
from app.modules.recommendations.feedback import apply_feedback_to_preferences
from app.modules.recommendations.intelligence_engine import DeterministicIntelligenceEngine
from app.modules.recommendations.models import RecommendationPreference
from app.modules.recommendations.prioritization import select_prioritized_recommendations
from app.modules.recommendations.rules.candidate import RecommendationCandidate
from app.modules.recommendations.schemas import FinancialScenarioCreateRequest
from app.modules.recommendations.scoring import score_candidate
from app.modules.recommendations.simulation import WhatIfSimulationEngine
from app.modules.savings.schemas import SavingsGoalCreate
from app.modules.savings.service import SavingsService
from app.modules.transactions.schemas import TransactionCreate
from app.modules.transactions.service import TransactionService
from app.modules.users.models import User
from app.workers.tasks.recommendation_tasks import (
    run_recommendation_cycle_for_user,
    run_recommendation_expiration_sweep,
    run_weekly_spending_review_for_user,
)


async def _seed_rich_user(session: AsyncSession) -> User:
    user = User(
        email=f"m8_unit_{uuid4().hex[:8]}@finpilot.ai",
        password_hash=hash_password("StrongPass!2026"),
        is_active=True,
        is_verified=True,
    )
    session.add(user)
    await session.flush()

    acct, _ = await AccountService(session).create_account(
        user_id=user.id,
        payload=AccountCreate(
            name="Primary Savings",
            account_type="savings",
            currency="INR",
            opening_balance=Decimal("40000.00"),
        ),
    )
    now = datetime.now(UTC)
    tx_svc = TransactionService(session)
    await tx_svc.create_transaction(
        user_id=user.id,
        payload=TransactionCreate(
            account_id=acct.id,
            transaction_type="income",
            amount=Decimal("100000.00"),
            description="Monthly Salary",
            transaction_date=now - timedelta(days=5),
        ),
    )
    for idx, amt in enumerate((12000, 15000, 8000, 9000, 6000)):
        await tx_svc.create_transaction(
            user_id=user.id,
            payload=TransactionCreate(
                account_id=acct.id,
                transaction_type="expense",
                amount=Decimal(f"{amt}.00"),
                description=f"Living Expense {idx}",
                merchant=f"Merchant {idx}",
                transaction_date=now - timedelta(days=idx + 1),
            ),
        )

    await InvestmentService(session).create_investment(
        user_id=user.id,
        payload=InvestmentCreate(
            name="Nifty 50 Index Fund",
            asset_type="mutual_funds",
            symbol="NIFTY50",
            quantity=Decimal("100"),
            average_purchase_price=Decimal("2000.00"),
            current_unit_price=Decimal("2200.00"),
            currency="INR",
            purchase_date=now - timedelta(days=90),
        ),
    )
    await LoanService(session).create_loan(
        user_id=user.id,
        payload=LoanCreate(
            name="Personal Loan",
            loan_type="personal",
            lender="HDFC",
            principal_amount=Decimal("300000.00"),
            annual_interest_rate=Decimal("14.00"),
            interest_type="reducing_balance",
            tenure_months=36,
            start_date=now - timedelta(days=35),
        ),
    )
    await SavingsService(session).create_goal(
        user_id=user.id,
        payload=SavingsGoalCreate(
            name="Emergency Top-Up",
            target_amount=Decimal("300000.00"),
            current_amount=Decimal("50000.00"),
            target_date=now + timedelta(days=365),
            currency="INR",
        ),
    )
    await session.commit()
    return user


@pytest.mark.asyncio
async def test_intelligence_engine_excludes_volatile_investments_from_emergency_fund(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with db_session_factory() as session:
        user = await _seed_rich_user(session)
        bundle = await DeterministicIntelligenceEngine(session).build_bundle(
            user_id=user.id, currency="INR", emergency_fund_target_months=6
        )

        # Liquid cash = 40,000 + 100,000 - 50,000 = 90,000 (must NOT include 220,000 mutual fund!)
        assert bundle.emergency_fund.liquid_emergency_balance == Decimal("90000.00")
        assert bundle.emergency_fund.investment_holdings_excluded == Decimal("220000.00")
        assert bundle.spending.monthly_income == Decimal("100000.00")
        assert bundle.spending.monthly_total_spend == Decimal("50000.00")
        assert bundle.debt.active_loans_count == 1
        assert bundle.debt.avalanche_comparison["strategy"] == "debt_avalanche"
        assert len(bundle.goals) == 1
        assert bundle.goals[0].optimistic_months is not None


@pytest.mark.asyncio
async def test_all_nine_what_if_simulation_scenarios_and_disclaimers(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with db_session_factory() as session:
        user = await _seed_rich_user(session)
        sim = WhatIfSimulationEngine(session)

        scenarios = [
            FinancialScenarioCreateRequest(
                scenario_name="Raise",
                scenario_type="income_increase",
                amount_delta=Decimal("15000.00"),
            ),
            FinancialScenarioCreateRequest(
                scenario_name="Pay Cut",
                scenario_type="income_decrease",
                amount_delta=Decimal("60000.00"),
            ),
            FinancialScenarioCreateRequest(
                scenario_name="Rent Hike",
                scenario_type="expense_increase",
                amount_delta=Decimal("5000.00"),
            ),
            FinancialScenarioCreateRequest(
                scenario_name="Budget Cut",
                scenario_type="expense_decrease",
                amount_delta=Decimal("8000.00"),
            ),
            FinancialScenarioCreateRequest(
                scenario_name="SIP Boost",
                scenario_type="additional_savings",
                amount_delta=Decimal("10000.00"),
                assumed_annual_return_percent=Decimal("12.00"),
            ),
            FinancialScenarioCreateRequest(
                scenario_name="Prepay Debt",
                scenario_type="additional_debt_repayment",
                amount_delta=Decimal("5000.00"),
            ),
            FinancialScenarioCreateRequest(
                scenario_name="Buy Car",
                scenario_type="major_purchase_affordability",
                purchase_price=Decimal("400000.00"),
                down_payment=Decimal("50000.00"),
                loan_tenure_months=48,
                annual_interest_rate=Decimal("9.50"),
            ),
            FinancialScenarioCreateRequest(
                scenario_name="Goal Boost",
                scenario_type="goal_contribution_change",
                amount_delta=Decimal("10000.00"),
            ),
            FinancialScenarioCreateRequest(
                scenario_name="EF Boost",
                scenario_type="emergency_fund_contribution_change",
                amount_delta=Decimal("10000.00"),
            ),
        ]

        for req in scenarios:
            res, _snap = await sim.run_simulation(user_id=user.id, payload=req)
            assert "baseline_position" in res
            assert "projected_position" in res
            assert "warnings_and_limitations" in res
            if req.scenario_type == "additional_debt_repayment":
                assert Decimal(res["debt_impact"]["interest_saved"]) > Decimal("0.00")
            if req.assumed_annual_return_percent is not None:
                assert any("NOT guaranteed" in w for w in res["warnings_and_limitations"])


def test_scoring_dedup_cooldown_and_feedback_personalization() -> None:
    c1 = RecommendationCandidate(
        category="emergency_fund_planning",
        dedupe_key="ef:INR:6m",
        currency="INR",
        title="Build EF",
        description="Build 6 months liquid cash.",
        estimated_monthly_impact=Decimal("15000.00"),
        estimated_annual_impact=Decimal("180000.00"),
        urgency_signal=Decimal("0.90"),
        risk_signal=Decimal("0.85"),
        goal_alignment_signal=Decimal("0.90"),
        evidence_strength=Decimal("0.92"),
    )
    s1 = score_candidate(
        candidate=c1,
        monthly_income=Decimal("100000.00"),
        data_quality_score=Decimal("0.8500"),
    )
    assert s1.priority in ("critical", "high")
    assert "score" in s1.priority_explanation

    kept = select_prioritized_recommendations(
        scored=[s1, s1],
        disabled_categories=set(),
        active_dedupe_keys=set(),
        cooldown_dedupe_keys={"ef:INR:6m"},
    )
    assert kept == []

    pref = RecommendationPreference(
        user_id=uuid4(),
        disabled_categories=[],
        category_weights={},
    )
    w_up = apply_feedback_to_preferences(
        preference=pref, category="emergency_fund_planning", feedback_type="accepted"
    )
    assert w_up["emergency_fund_planning"] == 1.1
    w_down = apply_feedback_to_preferences(
        preference=pref, category="emergency_fund_planning", feedback_type="dismissed"
    )
    assert w_down["emergency_fund_planning"] == 0.98


@pytest.mark.asyncio
async def test_celery_recommendation_tasks_are_idempotent(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with db_session_factory() as session:
        user = await _seed_rich_user(session)
        created1 = await run_recommendation_cycle_for_user(session, user_id=user.id)
        assert created1 >= 1
        # Running immediately again creates 0 duplicates
        created2 = await run_recommendation_cycle_for_user(session, user_id=user.id)
        assert created2 == 0

        dig1 = await run_weekly_spending_review_for_user(session, user_id=user.id)
        assert dig1 is True
        expired_cnt = await run_recommendation_expiration_sweep(session)
        assert expired_cnt >= 0
        # Verify RecommendationEngine can run directly cleanly
        rows, _ = await RecommendationEngine(session).generate_for_user(
            user_id=user.id, force_refresh=False
        )
        assert rows == []
