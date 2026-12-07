"""Pure-Python RFC-4180 CSV exporter for structured financial reports."""

import csv
import io
from typing import Any


def build_financial_report_csv(summary: dict[str, Any]) -> bytes:
    """Serialize a comprehensive report summary dictionary into UTF-8 CSV bytes."""
    buf = io.StringIO()
    writer = csv.writer(buf)

    writer.writerow(["Section", "Metric / Name", "Value", "Extra / Details"])

    # Period & Overview
    writer.writerow(["Meta", "Report Type", summary.get("report_type", ""), ""])
    writer.writerow(["Meta", "Currency", summary.get("currency", ""), ""])
    writer.writerow(
        [
            "Meta",
            "Period",
            summary.get("period_start", ""),
            summary.get("period_end", ""),
        ]
    )

    inc = summary.get("income_summary", {})
    exp = summary.get("expense_summary", {})
    cf = summary.get("cash_flow", {})
    writer.writerow(
        [
            "Cash Flow",
            "Total Income",
            inc.get("total_amount", "0.00"),
            f"Txns: {inc.get('transaction_count', 0)}",
        ]
    )
    writer.writerow(
        [
            "Cash Flow",
            "Total Expenses",
            exp.get("total_amount", "0.00"),
            f"Txns: {exp.get('transaction_count', 0)}",
        ]
    )
    writer.writerow(
        [
            "Cash Flow",
            "Net Cash Flow",
            cf.get("net_cash_flow", "0.00"),
            f"Savings Rate: {cf.get('savings_rate_percent', '0.00')}%",
        ]
    )

    # Net Worth
    nw = summary.get("net_worth", {})
    writer.writerow(
        ["Net Worth", "Cash & Bank Balances", nw.get("cash_and_bank_balance", "0.00"), ""]
    )
    writer.writerow(["Net Worth", "Investment Value", nw.get("investment_value", "0.00"), ""])
    writer.writerow(["Net Worth", "Total Assets", nw.get("total_assets", "0.00"), ""])
    writer.writerow(
        ["Net Worth", "Credit Card Liabilities", nw.get("credit_card_liabilities", "0.00"), ""]
    )
    writer.writerow(["Net Worth", "Loan Outstanding", nw.get("loan_outstanding", "0.00"), ""])
    writer.writerow(["Net Worth", "Total Liabilities", nw.get("total_liabilities", "0.00"), ""])
    writer.writerow(["Net Worth", "Net Worth", nw.get("net_worth", "0.00"), ""])

    # Category Breakdown
    for item in summary.get("category_breakdown", []):
        writer.writerow(
            [
                "Category Expense",
                item.get("category_name", ""),
                item.get("total_amount", "0.00"),
                f"{item.get('percentage', '0.00')}% ({item.get('transaction_count', 0)} txns)",
            ]
        )

    # Budgets
    bp = summary.get("budget_performance", {})
    bp_limit = bp.get("total_budgeted_amount", "0.00")
    bp_util = bp.get("overall_utilization_percent", "0.00")
    writer.writerow(
        [
            "Budgets",
            "Deduplicated Total Spent vs Budgeted",
            bp.get("deduplicated_total_spent", "0.00"),
            f"Limit: {bp_limit} ({bp_util}%)",
        ]
    )

    # Savings
    sp = summary.get("savings_progress", {})
    sp_target = sp.get("total_target_amount", "0.00")
    sp_pct = sp.get("overall_progress_percentage", "0.00")
    writer.writerow(
        [
            "Savings",
            "Total Saved vs Target",
            sp.get("total_saved_amount", "0.00"),
            f"Target: {sp_target} ({sp_pct}%)",
        ]
    )

    # Obligations
    ob = summary.get("financial_obligations", {})
    writer.writerow(
        [
            "Obligations",
            "Monthly Loan EMI",
            ob.get("monthly_loan_emi", "0.00"),
            f"Upcoming 30d: {ob.get('upcoming_30d_loan_emis', '0.00')}",
        ]
    )
    writer.writerow(
        [
            "Obligations",
            "Monthly Recurring Subscriptions",
            ob.get("monthly_recurring_subscriptions", "0.00"),
            f"Upcoming 30d: {ob.get('upcoming_30d_subscriptions', '0.00')}",
        ]
    )

    return buf.getvalue().encode("utf-8")
