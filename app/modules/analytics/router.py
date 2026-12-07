"""Financial summary and analytics REST endpoints (/api/v1/analytics/*)."""

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.responses import APIResponse
from app.dependencies import AuthContext, get_current_auth_context, get_db
from app.modules.analytics.schemas import (
    AccountBreakdownResponse,
    BudgetPerformanceAnalyticsResponse,
    CashFlowHistoryResponse,
    CashFlowResponse,
    CashFlowUpcomingResponse,
    CategoryBreakdownResponse,
    FinancialObligationsAnalyticsResponse,
    FinancialOverviewResponse,
    FlowSummaryResponse,
    GranularityLiteral,
    InvestmentPerformanceAnalyticsResponse,
    LoanLiabilitiesAnalyticsResponse,
    NetWorthBreakdownResponse,
    NetWorthHistoryResponse,
    NetWorthResponse,
    PeriodLiteral,
    RecurringExpensesAnalyticsResponse,
    SavingsProgressAnalyticsResponse,
    SpendingAnomaliesResponse,
    SpendingCategoriesResponse,
    SpendingMerchantsResponse,
    SpendingOverviewResponse,
    SpendingTrendsResponse,
)
from app.modules.analytics.service import FinancialSummaryService

router = APIRouter(prefix="/analytics", tags=["Analytics"])


def _get_summary_service(db: AsyncSession = Depends(get_db)) -> FinancialSummaryService:
    return FinancialSummaryService(session=db)


@router.get(
    "/overview",
    response_model=APIResponse[FinancialOverviewResponse],
    summary="Get financial overview (income, expenses, net cash flow, balances, liabilities)",
)
async def get_financial_overview(
    period: PeriodLiteral = Query(default="monthly"),
    currency: str = Query(default="INR", min_length=3, max_length=3),
    start_date: datetime | None = Query(default=None),
    end_date: datetime | None = Query(default=None),
    auth: AuthContext = Depends(get_current_auth_context),
    service: FinancialSummaryService = Depends(_get_summary_service),
) -> APIResponse[FinancialOverviewResponse]:
    """Return period income/expenses/cashflow and live net available balance."""
    result = await service.get_overview(
        user_id=auth.user.id,
        currency=currency.strip().upper(),
        period=period,
        start_date=start_date,
        end_date=end_date,
    )
    return APIResponse(data=result)


@router.get(
    "/income",
    response_model=APIResponse[FlowSummaryResponse],
    summary="Get income summary for selected period",
)
async def get_income_summary(
    period: PeriodLiteral = Query(default="monthly"),
    currency: str = Query(default="INR", min_length=3, max_length=3),
    start_date: datetime | None = Query(default=None),
    end_date: datetime | None = Query(default=None),
    auth: AuthContext = Depends(get_current_auth_context),
    service: FinancialSummaryService = Depends(_get_summary_service),
) -> APIResponse[FlowSummaryResponse]:
    """Return income totals, counts, average, and largest inflow."""
    result = await service.get_flow_summary(
        user_id=auth.user.id,
        flow_type="income",
        currency=currency.strip().upper(),
        period=period,
        start_date=start_date,
        end_date=end_date,
    )
    return APIResponse(data=result)


@router.get(
    "/expenses",
    response_model=APIResponse[FlowSummaryResponse],
    summary="Get expense summary for selected period",
)
async def get_expense_summary(
    period: PeriodLiteral = Query(default="monthly"),
    currency: str = Query(default="INR", min_length=3, max_length=3),
    start_date: datetime | None = Query(default=None),
    end_date: datetime | None = Query(default=None),
    auth: AuthContext = Depends(get_current_auth_context),
    service: FinancialSummaryService = Depends(_get_summary_service),
) -> APIResponse[FlowSummaryResponse]:
    """Return expense totals, counts, average, and largest outflow."""
    result = await service.get_flow_summary(
        user_id=auth.user.id,
        flow_type="expense",
        currency=currency.strip().upper(),
        period=period,
        start_date=start_date,
        end_date=end_date,
    )
    return APIResponse(data=result)


@router.get(
    "/cashflow",
    response_model=APIResponse[CashFlowResponse],
    summary="Get time-bucketed cash flow timeline",
)
async def get_cashflow(
    period: PeriodLiteral = Query(default="monthly"),
    currency: str = Query(default="INR", min_length=3, max_length=3),
    start_date: datetime | None = Query(default=None),
    end_date: datetime | None = Query(default=None),
    auth: AuthContext = Depends(get_current_auth_context),
    service: FinancialSummaryService = Depends(_get_summary_service),
) -> APIResponse[CashFlowResponse]:
    """Return cash flow time-series excluding internal transfers."""
    result = await service.get_cashflow(
        user_id=auth.user.id,
        currency=currency.strip().upper(),
        period=period,
        start_date=start_date,
        end_date=end_date,
    )
    return APIResponse(data=result)


@router.get(
    "/cashflow/history",
    response_model=APIResponse[CashFlowHistoryResponse],
    summary="Get multi-month historical actual cash flow series",
)
async def get_cashflow_history(
    months: int = Query(default=6, ge=1, le=36),
    currency: str = Query(default="INR", min_length=3, max_length=3),
    auth: AuthContext = Depends(get_current_auth_context),
    service: FinancialSummaryService = Depends(_get_summary_service),
) -> APIResponse[CashFlowHistoryResponse]:
    result = await service.get_cashflow_history(
        user_id=auth.user.id,
        currency=currency.strip().upper(),
        months=months,
    )
    return APIResponse(data=result)


@router.get(
    "/cashflow/upcoming",
    response_model=APIResponse[CashFlowUpcomingResponse],
    summary="Get estimated upcoming scheduled loan EMIs and recurring subscriptions",
)
async def get_cashflow_upcoming(
    days_ahead: int = Query(default=30, ge=1, le=365),
    currency: str = Query(default="INR", min_length=3, max_length=3),
    auth: AuthContext = Depends(get_current_auth_context),
    service: FinancialSummaryService = Depends(_get_summary_service),
) -> APIResponse[CashFlowUpcomingResponse]:
    result = await service.get_cashflow_upcoming(
        user_id=auth.user.id,
        currency=currency.strip().upper(),
        days_ahead=days_ahead,
    )
    return APIResponse(data=result)


@router.get(
    "/net-worth",
    response_model=APIResponse[NetWorthResponse],
    summary="Get current Net Worth with asset/liability accounting notes",
)
async def get_net_worth(
    currency: str = Query(default="INR", min_length=3, max_length=3),
    auth: AuthContext = Depends(get_current_auth_context),
    service: FinancialSummaryService = Depends(_get_summary_service),
) -> APIResponse[NetWorthResponse]:
    result = await service.get_net_worth(
        user_id=auth.user.id,
        currency=currency.strip().upper(),
    )
    return APIResponse(data=result)


@router.get(
    "/net-worth/history",
    response_model=APIResponse[NetWorthHistoryResponse],
    summary="Get historical Net Worth series from ledger & recorded valuations",
)
async def get_net_worth_history(
    months: int = Query(default=6, ge=1, le=36),
    currency: str = Query(default="INR", min_length=3, max_length=3),
    auth: AuthContext = Depends(get_current_auth_context),
    service: FinancialSummaryService = Depends(_get_summary_service),
) -> APIResponse[NetWorthHistoryResponse]:
    result = await service.get_net_worth_history(
        user_id=auth.user.id,
        currency=currency.strip().upper(),
        months=months,
    )
    return APIResponse(data=result)


@router.get(
    "/net-worth/breakdown",
    response_model=APIResponse[NetWorthBreakdownResponse],
    summary="Get detailed asset & liability breakdown contributing to Net Worth",
)
async def get_net_worth_breakdown(
    currency: str = Query(default="INR", min_length=3, max_length=3),
    auth: AuthContext = Depends(get_current_auth_context),
    service: FinancialSummaryService = Depends(_get_summary_service),
) -> APIResponse[NetWorthBreakdownResponse]:
    result = await service.get_net_worth_breakdown(
        user_id=auth.user.id,
        currency=currency.strip().upper(),
    )
    return APIResponse(data=result)


@router.get(
    "/spending",
    response_model=APIResponse[SpendingOverviewResponse],
    summary="Get comprehensive spending intelligence and previous-period comparison",
)
async def get_spending_overview(
    period: PeriodLiteral = Query(default="monthly"),
    currency: str = Query(default="INR", min_length=3, max_length=3),
    start_date: datetime | None = Query(default=None),
    end_date: datetime | None = Query(default=None),
    auth: AuthContext = Depends(get_current_auth_context),
    service: FinancialSummaryService = Depends(_get_summary_service),
) -> APIResponse[SpendingOverviewResponse]:
    result = await service.get_spending_overview(
        user_id=auth.user.id,
        currency=currency.strip().upper(),
        period=period,
        start_date=start_date,
        end_date=end_date,
    )
    return APIResponse(data=result)


@router.get(
    "/spending/trends",
    response_model=APIResponse[SpendingTrendsResponse],
    summary="Get daily/weekly/monthly spending trends with moving average",
)
async def get_spending_trends(
    period: PeriodLiteral = Query(default="monthly"),
    granularity: GranularityLiteral = Query(default="daily"),
    currency: str = Query(default="INR", min_length=3, max_length=3),
    start_date: datetime | None = Query(default=None),
    end_date: datetime | None = Query(default=None),
    auth: AuthContext = Depends(get_current_auth_context),
    service: FinancialSummaryService = Depends(_get_summary_service),
) -> APIResponse[SpendingTrendsResponse]:
    result = await service.get_spending_trends(
        user_id=auth.user.id,
        currency=currency.strip().upper(),
        period=period,
        granularity=granularity,
        start_date=start_date,
        end_date=end_date,
    )
    return APIResponse(data=result)


@router.get(
    "/spending/categories",
    response_model=APIResponse[SpendingCategoriesResponse],
    summary="Get category spending analysis with period-over-period delta",
)
async def get_spending_categories(
    period: PeriodLiteral = Query(default="monthly"),
    currency: str = Query(default="INR", min_length=3, max_length=3),
    start_date: datetime | None = Query(default=None),
    end_date: datetime | None = Query(default=None),
    auth: AuthContext = Depends(get_current_auth_context),
    service: FinancialSummaryService = Depends(_get_summary_service),
) -> APIResponse[SpendingCategoriesResponse]:
    result = await service.get_spending_categories(
        user_id=auth.user.id,
        currency=currency.strip().upper(),
        period=period,
        start_date=start_date,
        end_date=end_date,
    )
    return APIResponse(data=result)


@router.get(
    "/spending/merchants",
    response_model=APIResponse[SpendingMerchantsResponse],
    summary="Get merchant-wise expenses and recurring candidates",
)
async def get_spending_merchants(
    period: PeriodLiteral = Query(default="monthly"),
    currency: str = Query(default="INR", min_length=3, max_length=3),
    limit: int = Query(default=25, ge=1, le=100),
    start_date: datetime | None = Query(default=None),
    end_date: datetime | None = Query(default=None),
    auth: AuthContext = Depends(get_current_auth_context),
    service: FinancialSummaryService = Depends(_get_summary_service),
) -> APIResponse[SpendingMerchantsResponse]:
    result = await service.get_spending_merchants(
        user_id=auth.user.id,
        currency=currency.strip().upper(),
        period=period,
        start_date=start_date,
        end_date=end_date,
        limit=limit,
    )
    return APIResponse(data=result)


@router.get(
    "/spending/anomalies",
    response_model=APIResponse[SpendingAnomaliesResponse],
    summary="Detect unusual expense transactions relative to historical baseline",
)
async def get_spending_anomalies(
    period: PeriodLiteral = Query(default="monthly"),
    currency: str = Query(default="INR", min_length=3, max_length=3),
    start_date: datetime | None = Query(default=None),
    end_date: datetime | None = Query(default=None),
    auth: AuthContext = Depends(get_current_auth_context),
    service: FinancialSummaryService = Depends(_get_summary_service),
) -> APIResponse[SpendingAnomaliesResponse]:
    result = await service.get_spending_anomalies(
        user_id=auth.user.id,
        currency=currency.strip().upper(),
        period=period,
        start_date=start_date,
        end_date=end_date,
    )
    return APIResponse(data=result)


@router.get(
    "/category-breakdown",
    response_model=APIResponse[CategoryBreakdownResponse],
    summary="Get category-wise spending or income breakdown",
)
async def get_category_breakdown(
    transaction_type: Literal["income", "expense"] = Query(default="expense"),
    period: PeriodLiteral = Query(default="monthly"),
    currency: str = Query(default="INR", min_length=3, max_length=3),
    start_date: datetime | None = Query(default=None),
    end_date: datetime | None = Query(default=None),
    auth: AuthContext = Depends(get_current_auth_context),
    service: FinancialSummaryService = Depends(_get_summary_service),
) -> APIResponse[CategoryBreakdownResponse]:
    """Return category sums and percentage shares."""
    result = await service.get_category_breakdown(
        user_id=auth.user.id,
        transaction_type=transaction_type,
        currency=currency.strip().upper(),
        period=period,
        start_date=start_date,
        end_date=end_date,
    )
    return APIResponse(data=result)


@router.get(
    "/account-breakdown",
    response_model=APIResponse[AccountBreakdownResponse],
    summary="Get account-wise balances, liabilities, and period flows",
)
async def get_account_breakdown(
    period: PeriodLiteral = Query(default="monthly"),
    currency: str = Query(default="INR", min_length=3, max_length=3),
    start_date: datetime | None = Query(default=None),
    end_date: datetime | None = Query(default=None),
    auth: AuthContext = Depends(get_current_auth_context),
    service: FinancialSummaryService = Depends(_get_summary_service),
) -> APIResponse[AccountBreakdownResponse]:
    """Return per-account balances, credit card liabilities, and period inflows/outflows."""
    result = await service.get_account_breakdown(
        user_id=auth.user.id,
        currency=currency.strip().upper(),
        period=period,
        start_date=start_date,
        end_date=end_date,
    )
    return APIResponse(data=result)


@router.get(
    "/budget-performance",
    response_model=APIResponse[BudgetPerformanceAnalyticsResponse],
    summary="Get deduplicated budget performance analytics",
)
async def get_budget_performance(
    currency: str = Query(default="INR", min_length=3, max_length=3),
    auth: AuthContext = Depends(get_current_auth_context),
    service: FinancialSummaryService = Depends(_get_summary_service),
) -> APIResponse[BudgetPerformanceAnalyticsResponse]:
    result = await service.get_budget_performance(
        user_id=auth.user.id,
        currency=currency.strip().upper(),
    )
    return APIResponse(data=result)


@router.get(
    "/savings-progress",
    response_model=APIResponse[SavingsProgressAnalyticsResponse],
    summary="Get portfolio savings goal progress analytics",
)
async def get_savings_progress(
    currency: str = Query(default="INR", min_length=3, max_length=3),
    auth: AuthContext = Depends(get_current_auth_context),
    service: FinancialSummaryService = Depends(_get_summary_service),
) -> APIResponse[SavingsProgressAnalyticsResponse]:
    result = await service.get_savings_progress(
        user_id=auth.user.id,
        currency=currency.strip().upper(),
    )
    return APIResponse(data=result)


@router.get(
    "/investment-performance",
    response_model=APIResponse[InvestmentPerformanceAnalyticsResponse],
    summary="Get investment performance and asset allocation analytics",
)
async def get_investment_performance(
    currency: str = Query(default="INR", min_length=3, max_length=3),
    auth: AuthContext = Depends(get_current_auth_context),
    service: FinancialSummaryService = Depends(_get_summary_service),
) -> APIResponse[InvestmentPerformanceAnalyticsResponse]:
    result = await service.get_investment_performance(
        user_id=auth.user.id,
        currency=currency.strip().upper(),
    )
    return APIResponse(data=result)


@router.get(
    "/loan-liabilities",
    response_model=APIResponse[LoanLiabilitiesAnalyticsResponse],
    summary="Get loan liability breakdown and upcoming EMI obligations",
)
async def get_loan_liabilities(
    currency: str = Query(default="INR", min_length=3, max_length=3),
    auth: AuthContext = Depends(get_current_auth_context),
    service: FinancialSummaryService = Depends(_get_summary_service),
) -> APIResponse[LoanLiabilitiesAnalyticsResponse]:
    result = await service.get_loan_liabilities(
        user_id=auth.user.id,
        currency=currency.strip().upper(),
    )
    return APIResponse(data=result)


@router.get(
    "/recurring-expenses",
    response_model=APIResponse[RecurringExpensesAnalyticsResponse],
    summary="Get normalized monthly/yearly recurring subscription analytics",
)
async def get_recurring_expenses(
    currency: str = Query(default="INR", min_length=3, max_length=3),
    auth: AuthContext = Depends(get_current_auth_context),
    service: FinancialSummaryService = Depends(_get_summary_service),
) -> APIResponse[RecurringExpensesAnalyticsResponse]:
    result = await service.get_recurring_expenses(
        user_id=auth.user.id,
        currency=currency.strip().upper(),
    )
    return APIResponse(data=result)


@router.get(
    "/financial-obligations",
    response_model=APIResponse[FinancialObligationsAnalyticsResponse],
    summary="Get consolidated fixed obligations, upcoming EMIs/renewals, and debt",
)
async def get_financial_obligations(
    currency: str = Query(default="INR", min_length=3, max_length=3),
    auth: AuthContext = Depends(get_current_auth_context),
    service: FinancialSummaryService = Depends(_get_summary_service),
) -> APIResponse[FinancialObligationsAnalyticsResponse]:
    result = await service.get_financial_obligations(
        user_id=auth.user.id,
        currency=currency.strip().upper(),
    )
    return APIResponse(data=result)
