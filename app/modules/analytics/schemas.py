"""Pydantic v2 schemas for financial analytics, net worth, spending, and cash flow."""

from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.modules.budgets.schemas import BudgetResponse
from app.modules.investments.schemas import AssetAllocationItem
from app.modules.savings.schemas import SavingsGoalResponse
from app.modules.subscriptions.schemas import SubscriptionsOverviewResponse

PeriodLiteral = Literal["daily", "weekly", "monthly", "yearly", "custom"]
GranularityLiteral = Literal["daily", "weekly", "monthly"]
TrendDirectionLiteral = Literal["up", "down", "flat"]
DataOriginLiteral = Literal["actual", "estimated", "forecasted"]


class DateRangeWindow(BaseModel):
    """Resolved UTC date window for analytics calculations."""

    period: PeriodLiteral
    start_date: datetime
    end_date: datetime


class FinancialOverviewResponse(BaseModel):
    """Comprehensive financial snapshot distinguishing cash flow from balance sheet net worth."""

    currency: str
    window: DateRangeWindow
    total_income: Decimal
    total_expenses: Decimal
    net_cash_flow: Decimal
    savings_rate_percent: Decimal
    total_cash_and_bank_balance: Decimal
    credit_card_liabilities: Decimal
    net_available_balance: Decimal
    active_accounts_count: int
    # Milestone 5 balance-sheet & obligation additions
    investment_value: Decimal = Decimal("0.00")
    loan_outstanding: Decimal = Decimal("0.00")
    total_assets: Decimal = Decimal("0.00")
    total_liabilities: Decimal = Decimal("0.00")
    net_worth: Decimal = Decimal("0.00")
    monthly_savings: Decimal = Decimal("0.00")
    budget_utilization_percent: Decimal = Decimal("0.00")
    recurring_obligations_monthly: Decimal = Decimal("0.00")
    accounting_notes: list[str] = Field(default_factory=list)


class FlowSummaryResponse(BaseModel):
    """Period summary for either income or expenses."""

    currency: str
    flow_type: Literal["income", "expense"]
    window: DateRangeWindow
    total_amount: Decimal
    transaction_count: int
    average_amount: Decimal
    largest_amount: Decimal


class CashFlowPoint(BaseModel):
    """Single bucket in cash flow timeline."""

    bucket_label: str
    income: Decimal
    expenses: Decimal
    net_cash_flow: Decimal


class CashFlowResponse(BaseModel):
    """Time-series cash flow report excluding internal transfers."""

    currency: str
    window: DateRangeWindow
    total_income: Decimal
    total_expenses: Decimal
    net_cash_flow: Decimal
    savings_rate_percent: Decimal = Decimal("0.00")
    data_type: Literal["actual"] = "actual"
    series: list[CashFlowPoint]


class CashFlowHistoryItem(BaseModel):
    """Monthly actual cash flow observation with MoM comparison."""

    month: str
    income: Decimal
    expenses: Decimal
    net_cash_flow: Decimal
    net_savings: Decimal
    savings_rate_percent: Decimal
    mom_net_change: Decimal | None = None
    data_type: Literal["actual"] = "actual"


class CashFlowHistoryResponse(BaseModel):
    """Multi-month actual cash flow history and trajectory."""

    currency: str
    months: int
    average_monthly_income: Decimal
    average_monthly_expenses: Decimal
    average_monthly_net_savings: Decimal
    trend_direction: TrendDirectionLiteral
    series: list[CashFlowHistoryItem]


class UpcomingObligationItem(BaseModel):
    """Scheduled future obligation from loan EMIs or subscriptions (estimated, not posted)."""

    source_type: Literal["loan_emi", "subscription"]
    source_id: UUID
    name: str
    amount: Decimal
    currency: str
    due_date: datetime
    days_until_due: int
    data_type: Literal["estimated"] = "estimated"


class CashFlowUpcomingResponse(BaseModel):
    """Upcoming scheduled obligations and their burden against trailing monthly income."""

    currency: str
    days_ahead: int
    total_upcoming_obligations: Decimal
    loan_emi_total: Decimal
    subscription_total: Decimal
    trailing_monthly_income: Decimal
    obligation_to_income_ratio_percent: Decimal
    data_type: Literal["estimated"] = "estimated"
    obligations: list[UpcomingObligationItem]


class CategoryBreakdownItem(BaseModel):
    """Category total with share percentage."""

    category_id: UUID | None
    category_name: str
    category_type: Literal["income", "expense"]
    total_amount: Decimal
    percentage: Decimal
    transaction_count: int


class CategoryBreakdownResponse(BaseModel):
    """Category-wise spending or income breakdown."""

    currency: str
    transaction_type: Literal["income", "expense"]
    window: DateRangeWindow
    total_amount: Decimal
    items: list[CategoryBreakdownItem]


class AccountBreakdownItem(BaseModel):
    """Per-account balance and period activity breakdown."""

    account_id: UUID
    name: str
    account_type: str
    status: str
    currency: str
    current_balance: Decimal
    outstanding_liability: Decimal
    period_income: Decimal
    period_expenses: Decimal


class AccountBreakdownResponse(BaseModel):
    """Account-wise balance, liability, and period cash flow breakdown."""

    currency: str
    window: DateRangeWindow
    total_cash_and_bank_balance: Decimal
    credit_card_liabilities: Decimal
    net_available_balance: Decimal
    accounts: list[AccountBreakdownItem]


class NetWorthResponse(BaseModel):
    """Point-in-time balance sheet net worth strictly without double-counting."""

    currency: str
    as_of: datetime
    cash_and_bank_balance: Decimal
    investment_value: Decimal
    total_assets: Decimal
    credit_card_liabilities: Decimal
    loan_outstanding: Decimal
    total_liabilities: Decimal
    net_worth: Decimal
    monthly_change_amount: Decimal | None = None
    monthly_change_percent: Decimal | None = None
    missing_valuation_count: int = 0
    valuation_warnings: list[str] = Field(default_factory=list)
    accounting_notes: list[str] = Field(default_factory=list)


class NetWorthHistoryPoint(BaseModel):
    """Historical month-end net worth snapshot reconstructed from ledger & valuations."""

    period_label: str
    as_of: datetime
    cash_and_bank_balance: Decimal
    investment_value: Decimal
    total_assets: Decimal
    credit_card_liabilities: Decimal
    loan_outstanding: Decimal
    total_liabilities: Decimal
    net_worth: Decimal
    period_change_amount: Decimal | None = None
    missing_valuation_count: int = 0
    data_status: Literal["complete", "partial_missing_valuations"] = "complete"


class NetWorthHistoryResponse(BaseModel):
    """Historical net worth time series without inventing missing valuations."""

    currency: str
    months: int
    points: list[NetWorthHistoryPoint]
    pre_opening_entries_detected: bool = False
    accounting_notes: list[str] = Field(default_factory=list)


class NetWorthAssetItem(BaseModel):
    """Single asset bucket entry on the balance sheet."""

    category: Literal["cash_and_bank", "investment"]
    name: str
    amount: Decimal
    share_percent: Decimal
    valuation_status: Literal["verified_ledger", "valued", "initial_only"] = "verified_ledger"


class NetWorthLiabilityItem(BaseModel):
    """Single liability bucket entry on the balance sheet."""

    category: Literal["credit_card", "loan"]
    name: str
    amount: Decimal
    share_percent: Decimal


class NetWorthBreakdownResponse(BaseModel):
    """Granular asset & liability attribution for net worth."""

    currency: str
    total_assets: Decimal
    total_liabilities: Decimal
    net_worth: Decimal
    investment_contribution_percent: Decimal
    loan_liability_share_percent: Decimal
    assets: list[NetWorthAssetItem]
    liabilities: list[NetWorthLiabilityItem]


class SpendingCategoryDeltaItem(BaseModel):
    """Category spending with period-over-period delta."""

    category_id: UUID | None
    category_name: str
    total_amount: Decimal
    previous_period_amount: Decimal
    delta_amount: Decimal
    delta_percent: Decimal | None = None
    share_percent: Decimal
    transaction_count: int


class SpendingMerchantItem(BaseModel):
    """Merchant-wise expense aggregation."""

    merchant_name: str
    total_amount: Decimal
    average_amount: Decimal
    transaction_count: int
    share_percent: Decimal
    last_transaction_date: datetime
    is_recurring_candidate: bool = False


class SpendingOverviewResponse(BaseModel):
    """Comprehensive spending intelligence snapshot."""

    currency: str
    window: DateRangeWindow
    total_spent: Decimal
    transaction_count: int
    average_transaction: Decimal
    largest_expense: Decimal
    daily_average: Decimal
    previous_period_spent: Decimal
    period_change_amount: Decimal
    period_change_percent: Decimal | None = None
    trend_direction: TrendDirectionLiteral
    top_categories: list[SpendingCategoryDeltaItem]
    recurring_identified: list[SpendingMerchantItem]


class SpendingTrendPoint(BaseModel):
    """Single bucket in daily/weekly/monthly spending trend."""

    bucket_label: str
    amount: Decimal
    transaction_count: int
    moving_average: Decimal | None = None


class SpendingTrendsResponse(BaseModel):
    """Daily, weekly, or monthly spending trend series."""

    currency: str
    granularity: GranularityLiteral
    window: DateRangeWindow
    total_spent: Decimal
    previous_total_spent: Decimal
    period_change_percent: Decimal | None = None
    series: list[SpendingTrendPoint]


class SpendingCategoriesResponse(BaseModel):
    """Category spending ranking and previous-period deltas."""

    currency: str
    window: DateRangeWindow
    total_spent: Decimal
    items: list[SpendingCategoryDeltaItem]


class SpendingMerchantsResponse(BaseModel):
    """Merchant spending breakdown ordered by total spend."""

    currency: str
    window: DateRangeWindow
    total_spent: Decimal
    items: list[SpendingMerchantItem]


class SpendingAnomalyItem(BaseModel):
    """Detected statistical outlier expense transaction."""

    transaction_id: UUID
    merchant_or_description: str
    category_name: str
    amount: Decimal
    transaction_date: datetime
    baseline_average: Decimal
    baseline_stddev: Decimal
    z_score: Decimal | None = None
    ratio_to_baseline: Decimal
    severity: Literal["warning", "critical"]
    method: str
    explanation: str


class SpendingAnomaliesResponse(BaseModel):
    """Statistical unusual spending detection results."""

    currency: str
    window: DateRangeWindow
    observations_count: int
    status: Literal["evaluated", "insufficient_data"]
    anomalies: list[SpendingAnomalyItem]


class BudgetPerformanceAnalyticsResponse(BaseModel):
    """Budget performance report with deduplicated spend across active budgets."""

    currency: str
    active_budgets_count: int
    total_budgeted_amount: Decimal
    deduplicated_total_spent: Decimal
    total_remaining_amount: Decimal
    overall_utilization_percent: Decimal
    threshold_breached_count: int
    exceeded_count: int
    budgets: list[BudgetResponse] = Field(default_factory=list)


class SavingsProgressAnalyticsResponse(BaseModel):
    """Savings goals progress report."""

    currency: str
    total_goals: int
    active_goals: int
    completed_goals: int
    total_target_amount: Decimal
    total_saved_amount: Decimal
    total_remaining_amount: Decimal
    overall_progress_percentage: Decimal
    goals: list[SavingsGoalResponse] = Field(default_factory=list)


class InvestmentPerformanceAnalyticsResponse(BaseModel):
    """Investment performance and asset allocation report."""

    currency: str
    holdings_count: int
    total_invested: Decimal
    total_current_value: Decimal
    total_unrealized_pnl: Decimal
    total_realized_pnl: Decimal
    total_pnl: Decimal
    return_percentage: Decimal
    allocations: list[AssetAllocationItem] = Field(default_factory=list)


class LoanTypeLiabilityItem(BaseModel):
    """Loan liability sub-total grouped by loan_type."""

    loan_type: str
    loans_count: int
    total_outstanding_principal: Decimal
    monthly_emi_total: Decimal


class LoanLiabilitiesAnalyticsResponse(BaseModel):
    """Consolidated active loan liability and installment burden report."""

    currency: str
    active_loans_count: int
    total_principal: Decimal
    total_outstanding_principal: Decimal
    total_monthly_emi: Decimal
    overdue_installments_count: int
    upcoming_installments_30d_amount: Decimal
    liabilities_by_type: list[LoanTypeLiabilityItem] = Field(default_factory=list)


RecurringExpensesAnalyticsResponse = SubscriptionsOverviewResponse


class FinancialObligationsAnalyticsResponse(BaseModel):
    """Consolidated fixed obligations and total debt across loans, subscriptions, and cards."""

    currency: str
    monthly_loan_emi: Decimal
    monthly_recurring_subscriptions: Decimal
    total_monthly_fixed_obligations: Decimal
    upcoming_30d_loan_emis: Decimal
    upcoming_30d_subscriptions: Decimal
    total_upcoming_30d_obligations: Decimal
    overdue_loan_installments_count: int
    credit_card_liabilities: Decimal
    total_debt_outstanding: Decimal
