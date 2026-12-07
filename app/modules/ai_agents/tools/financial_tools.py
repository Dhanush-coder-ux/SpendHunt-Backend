"""Read-only, user-scoped LangChain StructuredTools backed by authoritative services."""

import asyncio
import time
from typing import Any
from uuid import UUID

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ai.exceptions import AITimeoutError
from app.core.logging import get_logger
from app.modules.analytics.cashflow import CashFlowIntelligenceService
from app.modules.analytics.schemas import GranularityLiteral, PeriodLiteral
from app.modules.analytics.service import FinancialSummaryService
from app.modules.intelligence.facade import FinancialIntelligenceFacade
from app.modules.investments.service import InvestmentService
from app.modules.loans.service import LoanService
from app.modules.reports.service import FinancialReportService
from app.modules.savings.service import SavingsService

logger = get_logger(__name__)


class _PeriodCurrencyArgs(BaseModel):
    period: PeriodLiteral = Field(default="monthly", description="Time period window.")
    currency: str = Field(default="INR", min_length=3, max_length=3)


class _CurrencyOnlyArgs(BaseModel):
    currency: str = Field(default="INR", min_length=3, max_length=3)


class _TrendsArgs(BaseModel):
    period: PeriodLiteral = Field(default="monthly")
    granularity: GranularityLiteral = Field(default="daily")
    currency: str = Field(default="INR", min_length=3, max_length=3)


class _UpcomingArgs(BaseModel):
    days_ahead: int = Field(default=30, ge=1, le=365)
    currency: str = Field(default="INR", min_length=3, max_length=3)


class _ForecastArgs(BaseModel):
    months_ahead: int = Field(default=3, ge=1, le=24)
    currency: str = Field(default="INR", min_length=3, max_length=3)


class _ReportsArgs(BaseModel):
    limit: int = Field(default=5, ge=1, le=20)


class FinancialToolContext:
    """Encapsulates authenticated user_id + DB session + timeout for safe tool execution."""

    def __init__(
        self,
        *,
        session: AsyncSession,
        user_id: UUID,
        default_currency: str = "INR",
        timeout_seconds: float = 10.0,
    ) -> None:
        self.session = session
        self.user_id = user_id
        self.default_currency = default_currency.upper()
        self.timeout_seconds = timeout_seconds
        self.execution_log: list[dict[str, Any]] = []

    async def _run_timed(self, tool_name: str, coro: Any) -> dict[str, Any]:
        started = time.perf_counter()
        try:
            res = await asyncio.wait_for(coro, timeout=self.timeout_seconds)
            elapsed_ms = int((time.perf_counter() - started) * 1000)
            self.execution_log.append({"tool": tool_name, "latency_ms": elapsed_ms, "status": "ok"})
            logger.info(
                "ai_tool_executed",
                extra={"tool": tool_name, "latency_ms": elapsed_ms, "status": "ok"},
            )
            return res  # type: ignore[no-any-return]
        except TimeoutError as exc:
            elapsed_ms = int((time.perf_counter() - started) * 1000)
            self.execution_log.append(
                {"tool": tool_name, "latency_ms": elapsed_ms, "status": "timeout"}
            )
            logger.warning(
                "ai_tool_timeout",
                extra={"tool": tool_name, "latency_ms": elapsed_ms},
            )
            raise AITimeoutError(
                f"Tool '{tool_name}' exceeded {self.timeout_seconds}s timeout."
            ) from exc


def build_user_scoped_tools(
    ctx: FinancialToolContext,
    *,
    include_rag: bool = False,
    include_m8: bool = False,
) -> dict[str, StructuredTool]:
    """Construct read-only LangChain StructuredTools bound strictly to `ctx.user_id`."""
    facade = FinancialIntelligenceFacade(ctx.session)
    summary_svc = FinancialSummaryService(ctx.session)

    async def _get_financial_overview(
        period: PeriodLiteral = "monthly", currency: str = ctx.default_currency
    ) -> dict[str, Any]:
        async def _op() -> dict[str, Any]:
            dto = await facade.get_financial_overview(
                user_id=ctx.user_id, currency=currency.upper(), period=period
            )
            return dto.model_dump(mode="json")

        return await ctx._run_timed("get_financial_overview", _op())

    async def _get_net_worth(currency: str = ctx.default_currency) -> dict[str, Any]:
        async def _op() -> dict[str, Any]:
            dto = await facade.get_net_worth(user_id=ctx.user_id, currency=currency.upper())
            return dto.model_dump(mode="json")

        return await ctx._run_timed("get_net_worth", _op())

    async def _get_spending_analysis(
        period: PeriodLiteral = "monthly", currency: str = ctx.default_currency
    ) -> dict[str, Any]:
        async def _op() -> dict[str, Any]:
            dto = await facade.get_spending_analysis(
                user_id=ctx.user_id, currency=currency.upper(), period=period
            )
            anomalies = await summary_svc.get_spending_anomalies(
                user_id=ctx.user_id,
                currency=currency.upper(),
                period=period,
                start_date=None,
                end_date=None,
            )
            merchants = await summary_svc.get_spending_merchants(
                user_id=ctx.user_id,
                currency=currency.upper(),
                period=period,
                start_date=None,
                end_date=None,
                limit=10,
            )
            out = dto.model_dump(mode="json")
            out["anomalies"] = anomalies.model_dump(mode="json")
            out["top_merchants"] = merchants.model_dump(mode="json")["items"]
            return out

        return await ctx._run_timed("get_spending_analysis", _op())

    async def _get_spending_by_category(
        period: PeriodLiteral = "monthly", currency: str = ctx.default_currency
    ) -> dict[str, Any]:
        async def _op() -> dict[str, Any]:
            dto = await summary_svc.get_spending_categories(
                user_id=ctx.user_id,
                currency=currency.upper(),
                period=period,
                start_date=None,
                end_date=None,
            )
            return dto.model_dump(mode="json")

        return await ctx._run_timed("get_spending_by_category", _op())

    async def _get_spending_trends(
        period: PeriodLiteral = "monthly",
        granularity: GranularityLiteral = "daily",
        currency: str = ctx.default_currency,
    ) -> dict[str, Any]:
        async def _op() -> dict[str, Any]:
            dto = await summary_svc.get_spending_trends(
                user_id=ctx.user_id,
                currency=currency.upper(),
                period=period,
                granularity=granularity,
                start_date=None,
                end_date=None,
            )
            return dto.model_dump(mode="json")

        return await ctx._run_timed("get_spending_trends", _op())

    async def _get_budget_status(currency: str = ctx.default_currency) -> dict[str, Any]:
        async def _op() -> dict[str, Any]:
            dto = await facade.get_budget_status(user_id=ctx.user_id, currency=currency.upper())
            return dto.model_dump(mode="json")

        return await ctx._run_timed("get_budget_status", _op())

    async def _get_savings_goals(currency: str = ctx.default_currency) -> dict[str, Any]:
        async def _op() -> dict[str, Any]:
            dto = await SavingsService(ctx.session).get_overview(
                user_id=ctx.user_id, currency=currency.upper()
            )
            return dto.model_dump(mode="json")

        return await ctx._run_timed("get_savings_goals", _op())

    async def _get_investment_portfolio(currency: str = ctx.default_currency) -> dict[str, Any]:
        async def _op() -> dict[str, Any]:
            inv_svc = InvestmentService(ctx.session)
            portfolio = await inv_svc.get_portfolio_summary(
                user_id=ctx.user_id, currency=currency.upper()
            )
            allocation = await inv_svc.get_asset_allocation(
                user_id=ctx.user_id, currency=currency.upper()
            )
            holdings, _ = await inv_svc.list_investments(
                user_id=ctx.user_id, currency=currency.upper(), status="active", page_size=20
            )
            return {
                "portfolio": portfolio.model_dump(mode="json"),
                "allocation": allocation.model_dump(mode="json")["allocations"],
                "holdings": [h.model_dump(mode="json") for h in holdings],
            }

        return await ctx._run_timed("get_investment_portfolio", _op())

    async def _get_loan_summary(currency: str = ctx.default_currency) -> dict[str, Any]:
        async def _op() -> dict[str, Any]:
            loan_svc = LoanService(ctx.session)
            overview = await loan_svc.get_overview(user_id=ctx.user_id, currency=currency.upper())
            loans, _ = await loan_svc.list_loans(
                user_id=ctx.user_id, currency=currency.upper(), status="active", page_size=20
            )
            return {
                "overview": overview.model_dump(mode="json"),
                "active_loans": [item.model_dump(mode="json") for item in loans],
            }

        return await ctx._run_timed("get_loan_summary", _op())

    async def _get_upcoming_emis(
        days_ahead: int = 30, currency: str = ctx.default_currency
    ) -> dict[str, Any]:
        async def _op() -> dict[str, Any]:
            dto = await CashFlowIntelligenceService(ctx.session).get_upcoming_obligations(
                user_id=ctx.user_id, currency=currency.upper(), days_ahead=days_ahead
            )
            return dto.model_dump(mode="json")

        return await ctx._run_timed("get_upcoming_emis", _op())

    async def _get_financial_health(currency: str = ctx.default_currency) -> dict[str, Any]:
        async def _op() -> dict[str, Any]:
            dto = await facade.get_financial_health(
                user_id=ctx.user_id, currency=currency.upper(), persist_snapshot=False
            )
            return dto.model_dump(mode="json")

        return await ctx._run_timed("get_financial_health", _op())

    async def _get_financial_forecast(
        months_ahead: int = 3, currency: str = ctx.default_currency
    ) -> dict[str, Any]:
        async def _op() -> dict[str, Any]:
            dto = await facade.get_financial_forecast(
                user_id=ctx.user_id, currency=currency.upper(), months_ahead=months_ahead
            )
            return dto.model_dump(mode="json")

        return await ctx._run_timed("get_financial_forecast", _op())

    async def _get_financial_insights(currency: str = ctx.default_currency) -> dict[str, Any]:
        async def _op() -> dict[str, Any]:
            items = await facade.get_financial_insights(
                user_id=ctx.user_id, currency=currency.upper(), refresh=False, limit=10
            )
            return {"insights": [item.model_dump(mode="json") for item in items]}

        return await ctx._run_timed("get_financial_insights", _op())

    async def _get_cashflow(
        period: PeriodLiteral = "monthly", currency: str = ctx.default_currency
    ) -> dict[str, Any]:
        async def _op() -> dict[str, Any]:
            dto = await facade.get_cashflow(
                user_id=ctx.user_id, currency=currency.upper(), period=period
            )
            hist = await summary_svc.get_cashflow_history(
                user_id=ctx.user_id, currency=currency.upper(), months=3
            )
            return {
                "current": dto.model_dump(mode="json"),
                "history": hist.model_dump(mode="json"),
            }

        return await ctx._run_timed("get_cashflow", _op())

    async def _get_financial_reports(limit: int = 5) -> dict[str, Any]:
        async def _op() -> dict[str, Any]:
            items, total = await FinancialReportService(ctx.session).list_reports(
                user_id=ctx.user_id, page=1, page_size=limit
            )
            return {
                "total_reports": total,
                "reports": [r.model_dump(mode="json") for r in items],
            }

        return await ctx._run_timed("get_financial_reports", _op())

    tools = [
        StructuredTool.from_function(
            coroutine=_get_financial_overview,
            name="get_financial_overview",
            description="Get cash flow, net worth, budgets, and monthly obligation overview.",
            args_schema=_PeriodCurrencyArgs,
        ),
        StructuredTool.from_function(
            coroutine=_get_net_worth,
            name="get_net_worth",
            description="Get current Net Worth across bank, investments, cards, and loans.",
            args_schema=_CurrencyOnlyArgs,
        ),
        StructuredTool.from_function(
            coroutine=_get_spending_analysis,
            name="get_spending_analysis",
            description="Analyze spending totals, period comparisons, merchants, and anomalies.",
            args_schema=_PeriodCurrencyArgs,
        ),
        StructuredTool.from_function(
            coroutine=_get_spending_by_category,
            name="get_spending_by_category",
            description="Get expense category breakdown and previous-period delta.",
            args_schema=_PeriodCurrencyArgs,
        ),
        StructuredTool.from_function(
            coroutine=_get_spending_trends,
            name="get_spending_trends",
            description="Get daily, weekly, or monthly spending trends with moving averages.",
            args_schema=_TrendsArgs,
        ),
        StructuredTool.from_function(
            coroutine=_get_budget_status,
            name="get_budget_status",
            description="Get active budget utilization, threshold warnings, and overruns.",
            args_schema=_CurrencyOnlyArgs,
        ),
        StructuredTool.from_function(
            coroutine=_get_savings_goals,
            name="get_savings_goals",
            description="Get savings goals progress, targets, and remaining amounts.",
            args_schema=_CurrencyOnlyArgs,
        ),
        StructuredTool.from_function(
            coroutine=_get_investment_portfolio,
            name="get_investment_portfolio",
            description="Get investment portfolio holdings, cost basis, P&L, and asset allocation.",
            args_schema=_CurrencyOnlyArgs,
        ),
        StructuredTool.from_function(
            coroutine=_get_loan_summary,
            name="get_loan_summary",
            description="Get active loans, outstanding principal, interest rates, and EMIs.",
            args_schema=_CurrencyOnlyArgs,
        ),
        StructuredTool.from_function(
            coroutine=_get_upcoming_emis,
            name="get_upcoming_emis",
            description="Get upcoming loan EMI installments and recurring subscriptions.",
            args_schema=_UpcomingArgs,
        ),
        StructuredTool.from_function(
            coroutine=_get_financial_health,
            name="get_financial_health",
            description="Get 5-pillar Financial Health Score and component explanations.",
            args_schema=_CurrencyOnlyArgs,
        ),
        StructuredTool.from_function(
            coroutine=_get_financial_forecast,
            name="get_financial_forecast",
            description="Get deterministic monthly expense, income, and savings forecasts.",
            args_schema=_ForecastArgs,
        ),
        StructuredTool.from_function(
            coroutine=_get_financial_insights,
            name="get_financial_insights",
            description="Get recent rule-based financial insights with supporting metrics.",
            args_schema=_CurrencyOnlyArgs,
        ),
        StructuredTool.from_function(
            coroutine=_get_cashflow,
            name="get_cashflow",
            description="Get actual income vs expense cash flow and trailing 3-month history.",
            args_schema=_PeriodCurrencyArgs,
        ),
        StructuredTool.from_function(
            coroutine=_get_financial_reports,
            name="get_financial_reports",
            description="Get recent generated PDF/CSV financial report summaries.",
            args_schema=_ReportsArgs,
        ),
    ]
    if include_rag:
        from app.modules.ai_agents.tools.rag_tools import build_rag_tools

        tools.extend(build_rag_tools(ctx))
    if include_m8:
        from app.modules.ai_agents.tools.recommendation_tools import build_m8_tools

        tools.extend(build_m8_tools(ctx))
    return {tool.name: tool for tool in tools}


__all__ = ["FinancialToolContext", "StructuredTool", "build_user_scoped_tools"]
