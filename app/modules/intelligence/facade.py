"""Unified AI-ready service facade exposing trusted financial intelligence tools.

These methods execute strictly deterministic SQL/Decimal computations scoped by
user_id with zero LLM/LangGraph dependencies so Milestone 6+ multi-agent workflows
can invoke them directly as verified tools.
"""

from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.analytics.schemas import (
    CashFlowResponse,
    FinancialOverviewResponse,
    NetWorthResponse,
    PeriodLiteral,
    SpendingOverviewResponse,
)
from app.modules.analytics.service import FinancialSummaryService, resolve_date_window
from app.modules.analytics.spending import SpendingIntelligenceService
from app.modules.budgets.schemas import BudgetsOverviewResponse
from app.modules.budgets.service import BudgetService
from app.modules.financial_health.schemas import FinancialHealthResponse
from app.modules.financial_health.service import FinancialHealthService
from app.modules.forecasting.schemas import (
    FinancialForecastResponse,
    ForecastMethodLiteral,
)
from app.modules.forecasting.service import ForecastingService
from app.modules.insights.schemas import InsightResponse
from app.modules.insights.service import FinancialInsightsService


class FinancialIntelligenceFacade:
    """Authoritative entry point for future LangGraph financial tool invocations."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_financial_overview(
        self,
        *,
        user_id: UUID,
        currency: str = "INR",
        period: PeriodLiteral = "monthly",
        start_date: datetime | None = None,
        end_date: datetime | None = None,
    ) -> FinancialOverviewResponse:
        """Return comprehensive cash flow, net worth, budgets, and fixed obligations."""
        return await FinancialSummaryService(self._session).get_overview(
            user_id=user_id,
            currency=currency,
            period=period,
            start_date=start_date,
            end_date=end_date,
        )

    async def get_net_worth(
        self,
        *,
        user_id: UUID,
        currency: str = "INR",
    ) -> NetWorthResponse:
        """Return verified current Net Worth across bank, investments, cards, and loans."""
        return await FinancialSummaryService(self._session).get_net_worth(
            user_id=user_id,
            currency=currency,
        )

    async def get_spending_analysis(
        self,
        *,
        user_id: UUID,
        currency: str = "INR",
        period: PeriodLiteral = "monthly",
        start_date: datetime | None = None,
        end_date: datetime | None = None,
    ) -> SpendingOverviewResponse:
        """Return spending trends, category deltas, and recurring expense candidates."""
        window = resolve_date_window(period=period, start_date=start_date, end_date=end_date)
        return await SpendingIntelligenceService(self._session).get_spending_overview(
            user_id=user_id,
            currency=currency,
            window=window,
        )

    async def get_cashflow(
        self,
        *,
        user_id: UUID,
        currency: str = "INR",
        period: PeriodLiteral = "monthly",
        start_date: datetime | None = None,
        end_date: datetime | None = None,
    ) -> CashFlowResponse:
        """Return actual period cash flow excluding inter-account transfers."""
        return await FinancialSummaryService(self._session).get_cashflow(
            user_id=user_id,
            currency=currency,
            period=period,
            start_date=start_date,
            end_date=end_date,
        )

    async def get_budget_status(
        self,
        *,
        user_id: UUID,
        currency: str = "INR",
    ) -> BudgetsOverviewResponse:
        """Return deduplicated budget utilization across active budgets."""
        return await BudgetService(self._session).get_overview(
            user_id=user_id,
            currency=currency,
        )

    async def get_financial_health(
        self,
        *,
        user_id: UUID,
        currency: str = "INR",
        persist_snapshot: bool = False,
    ) -> FinancialHealthResponse:
        """Return transparent rule-based Financial Health assessment."""
        return await FinancialHealthService(self._session).get_financial_health(
            user_id=user_id,
            currency=currency,
            persist_snapshot=persist_snapshot,
        )

    async def get_financial_forecast(
        self,
        *,
        user_id: UUID,
        currency: str = "INR",
        months_ahead: int = 3,
        method: ForecastMethodLiteral = "exponential_smoothing",
    ) -> FinancialForecastResponse:
        """Return deterministic income, expense, savings, and obligation forecast."""
        return await ForecastingService(self._session).get_financial_forecast(
            user_id=user_id,
            currency=currency,
            months_ahead=months_ahead,
            method=method,
        )

    async def get_financial_insights(
        self,
        *,
        user_id: UUID,
        currency: str = "INR",
        refresh: bool = True,
        limit: int = 20,
    ) -> list[InsightResponse]:
        """Return deduplicated rule-based financial insights with supporting metrics."""
        items, _ = await FinancialInsightsService(self._session).list_insights(
            user_id=user_id,
            currency=currency,
            refresh=refresh,
            page=1,
            page_size=limit,
        )
        return items
