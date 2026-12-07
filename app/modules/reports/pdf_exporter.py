"""Pure-Python multi-page PDF 1.4 generator requiring zero native dependencies."""

from typing import Any


def _escape_pdf_text(text: str) -> str:
    ascii_text = text.encode("latin-1", errors="replace").decode("latin-1")
    return (
        ascii_text.replace("\\", "\\\\")
        .replace("(", "\\(")
        .replace(")", "\\)")
        .replace("\r", " ")
        .replace("\n", " ")
    )


def _summary_to_lines(summary: dict[str, Any]) -> list[tuple[str, bool]]:
    """Flatten structured report summary into `(line_text, is_heading)` rows."""
    curr = summary.get("currency", "INR")
    lines: list[tuple[str, bool]] = [
        ("FINPILOT AI - FINANCIAL INTELLIGENCE REPORT", True),
        (
            f"Type: {str(summary.get('report_type', '')).upper()} | Currency: {curr}",
            False,
        ),
        (
            f"Window: {summary.get('period_start', '')} to {summary.get('period_end', '')}",
            False,
        ),
        ("", False),
        ("1. INCOME & EXPENSE SUMMARY", True),
    ]
    inc = summary.get("income_summary", {})
    exp = summary.get("expense_summary", {})
    cf = summary.get("cash_flow", {})
    lines.extend(
        [
            (
                f"Total Income: {inc.get('total_amount', '0.00')} {curr} "
                f"(Transactions: {inc.get('transaction_count', 0)})",
                False,
            ),
            (
                f"Total Expenses: {exp.get('total_amount', '0.00')} {curr} "
                f"(Transactions: {exp.get('transaction_count', 0)})",
                False,
            ),
            (
                f"Net Cash Flow: {cf.get('net_cash_flow', '0.00')} {curr} | "
                f"Savings Rate: {cf.get('savings_rate_percent', '0.00')}%",
                False,
            ),
            ("", False),
            ("2. NET WORTH & BALANCE SHEET", True),
        ]
    )
    nw = summary.get("net_worth", {})
    lines.extend(
        [
            (f"Cash & Bank Balances: {nw.get('cash_and_bank_balance', '0.00')} {curr}", False),
            (f"Investment Value: {nw.get('investment_value', '0.00')} {curr}", False),
            (f"Total Assets: {nw.get('total_assets', '0.00')} {curr}", False),
            (f"Credit Card Liabilities: {nw.get('credit_card_liabilities', '0.00')} {curr}", False),
            (f"Loan Principal Outstanding: {nw.get('loan_outstanding', '0.00')} {curr}", False),
            (f"Total Liabilities: {nw.get('total_liabilities', '0.00')} {curr}", False),
            (f"Net Worth: {nw.get('net_worth', '0.00')} {curr}", False),
            ("", False),
            ("3. TOP EXPENSE CATEGORIES", True),
        ]
    )
    cats = summary.get("category_breakdown", [])
    if not cats:
        lines.append(("No posted expenses in this period.", False))
    else:
        for item in cats[:12]:
            lines.append(
                (
                    f"- {item.get('category_name', '')}: {item.get('total_amount', '0.00')} {curr} "
                    f"({item.get('percentage', '0.00')}%, {item.get('transaction_count', 0)} txns)",
                    False,
                )
            )

    bp = summary.get("budget_performance", {})
    sp = summary.get("savings_progress", {})
    ob = summary.get("financial_obligations", {})
    lines.extend(
        [
            ("", False),
            ("4. BUDGETS, SAVINGS & OBLIGATIONS", True),
            (
                f"Budgets: {bp.get('deduplicated_total_spent', '0.00')} / "
                f"{bp.get('total_budgeted_amount', '0.00')} {curr} "
                f"({bp.get('overall_utilization_percent', '0.00')}% utilized)",
                False,
            ),
            (
                f"Savings Goals: {sp.get('total_saved_amount', '0.00')} / "
                f"{sp.get('total_target_amount', '0.00')} {curr} "
                f"({sp.get('overall_progress_percentage', '0.00')}% overall)",
                False,
            ),
            (
                f"Monthly Fixed Obligations: EMI {ob.get('monthly_loan_emi', '0.00')} + "
                f"Subscriptions {ob.get('monthly_recurring_subscriptions', '0.00')} = "
                f"{ob.get('total_monthly_fixed_obligations', '0.00')} {curr}",
                False,
            ),
            (
                f"Upcoming 30-Day Obligations: "
                f"{ob.get('total_upcoming_30d_obligations', '0.00')} {curr}",
                False,
            ),
        ]
    )
    return lines


def build_financial_report_pdf(summary: dict[str, Any]) -> bytes:
    """Build a valid multi-page PDF 1.4 byte stream from structured report data."""
    rows = _summary_to_lines(summary)
    lines_per_page = 42
    pages = [rows[i : i + lines_per_page] for i in range(0, max(1, len(rows)), lines_per_page)]

    objects: list[bytes] = []
    # Object 1: Catalog, Object 2: Pages (populated after page object IDs are known)
    # Object 3: Font Helvetica, Object 4: Font Helvetica-Bold
    objects.append(b"")  # placeholder 1
    objects.append(b"")  # placeholder 2
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>")

    page_obj_ids: list[int] = []
    for page_rows in pages:
        stream_cmds: list[str] = ["BT"]
        y = 750
        for text, is_heading in page_rows:
            font = "/F2 12 Tf" if is_heading else "/F1 10 Tf"
            escaped = _escape_pdf_text(text[:95])
            stream_cmds.append(f"{font} 1 0 0 1 48 {y} Tm ({escaped}) Tj")
            y -= 16
        stream_cmds.append("ET")
        content_bytes = "\n".join(stream_cmds).encode("latin-1")

        content_id = len(objects) + 1
        objects.append(
            f"<< /Length {len(content_bytes)} >>\nstream\n".encode("ascii")
            + content_bytes
            + b"\nendstream"
        )
        page_id = len(objects) + 1
        page_obj_ids.append(page_id)
        objects.append(
            (
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> "
                f"/Contents {content_id} 0 R >>"
            ).encode("ascii")
        )

    kids = " ".join(f"{pid} 0 R" for pid in page_obj_ids)
    objects[0] = b"<< /Type /Catalog /Pages 2 0 R >>"
    objects[1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_obj_ids)} >>".encode("ascii")

    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: list[int] = [0]
    for idx, obj_body in enumerate(objects, start=1):
        offsets.append(len(out))
        out.extend(f"{idx} 0 obj\n".encode("ascii"))
        out.extend(obj_body)
        out.extend(b"\nendobj\n")

    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    trailer = f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n"
    out.extend(trailer.encode("ascii"))
    return bytes(out)
