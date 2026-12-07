"""Structured financial field parser & arithmetic reconciliation (Decimal precision)."""

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from app.core.constants import MONEY_QUANTIZE
from app.modules.ai_agents.security import sanitize_untrusted_text
from app.modules.rag.schemas import (
    DocumentTypeLiteral,
    ExtractedLineItem,
    StructuredDocumentExtractionPayload,
)

_CURRENCY_SYMBOL_MAP = {
    "₹": "INR",
    "rs.": "INR",
    "rs ": "INR",
    "inr": "INR",
    "$": "USD",
    "usd": "USD",
    "€": "EUR",
    "eur": "EUR",
    "£": "GBP",
    "gbp": "GBP",
    "aed": "AED",
    "sgd": "SGD",
}

_DATE_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(\d{4}-\d{2}-\d{2})\b"), "%Y-%m-%d"),
    (re.compile(r"\b(\d{2}/\d{2}/\d{4})\b"), "%d/%m/%Y"),
    (re.compile(r"\b(\d{2}-\d{2}-\d{4})\b"), "%d-%m-%Y"),
    (re.compile(r"\b(\d{1,2}\s+[A-Za-z]{3}\s+\d{4})\b"), "%d %b %Y"),
    (re.compile(r"\b(\d{1,2}-[A-Za-z]{3}-\d{4})\b"), "%d-%b-%Y"),
    (re.compile(r"\b(\d{1,2}-[A-Za-z]{3}-\d{2})\b"), "%d-%b-%y"),
    (re.compile(r"\b(\d{1,2}\s+[A-Za-z]{3}\s+\d{2})\b"), "%d %b %y"),
    (re.compile(r"\b(\d{2}/\d{2}/\d{2})\b"), "%d/%m/%y"),
    (re.compile(r"\b(\d{2}-\d{2}-\d{2})\b"), "%d-%m-%y"),
)

# Match formatted money values (including OCR thousand-dot artifacts & R from ₹)
_MONEY_TOKEN_RE = re.compile(
    r"(?:INR|Rs\.?|₹|\$|USD|EUR|€|GBP|£|R(?=\d[\d,]*\.\d{2}\b)|#(?=\d))?"
    r"\s*(-?\d[\d,]*(?:[.,]\d{3})*(?:\.\d{1,2})|-?\d[\d,]*(?:\.\d{1,2}))(?!\s*%)"
)
_EXPLICIT_CURR_INT_RE = re.compile(
    r"(?:INR|Rs\.?|₹|\$|USD|EUR|€|GBP|£)\s*(\d[\d,]*)(?!\s*%)",
    re.IGNORECASE,
)

_PAYMENT_METHOD_RE = re.compile(
    r"\b(UPI|GPay|Google\s+Pay|PhonePe|Paytm|Credit\s+Card|Debit\s+Card|VISA|Mastercard|RuPay|NEFT|IMPS|RTGS|Cash|Card|Cheque)\b",
    re.IGNORECASE,
)

_QTY_DESC_LINE_RE = re.compile(
    r"^(?P<qty>\d+(?:\.\d+)?)\s*[xX*]\s*(?P<desc>.+?)(?:\s+(?P<amounts>(?:(?:INR|Rs\.?|₹|\$|R(?=\d)|#(?=\d))?\s*\d[\d,]*(?:\.\d{1,2})?\s*)+))?$"
)
_DESC_X_QTY_RE = re.compile(
    r"^(?P<desc>[A-Za-z0-9][A-Za-z0-9\s,&./()\-]{2,80}?)\s+"
    r"(?P<qty>\d+(?:\.\d+)?)\s*[xX*]\s*(?P<unit>\d[\d,]*(?:\.\d{1,2})?)\s+"
    r"(?:INR|Rs\.?|₹|\$|R(?=\d))?\s*(?P<total>\d[\d,]*\.\d{2})\s*$"
)
_TRAILING_MONEY_LINE_RE = re.compile(
    r"^(?P<desc>[A-Za-z0-9][A-Za-z0-9\s,&./()\-:#]{2,110}?)\s+"
    r"(?:INR|Rs\.?|₹|\$|R(?=\d))?\s*(?P<total>\d[\d,]*\.\d{2})\s*$"
)
_SERIAL_TABLE_ROW_RE = re.compile(r"^(?P<sno>\d{1,3})\s+(?P<rest>.+)$")
_QTY_UNIT_RE = re.compile(
    r"\b(?P<qty>\d+(?:\.\d+)?)\s*(?P<unit>nos?|pcs?|units?|kg|g|ltr|ml|box(?:es)?|pack(?:s)?)\b",
    re.IGNORECASE,
)

_TAX_SUMMARY_HEADER_RE = re.compile(
    r"(?:hsn(?:/sac)?\s+.*tax|taxable\s+value.*(?:central\s+tax|state\s+tax|cgst|sgst)|central\s+tax\s+state\s+tax)",
    re.IGNORECASE,
)
_TERMS_HEADER_RE = re.compile(
    r"^\s*(?:1\.\s+above|terms\s*(?:&|and)\s*conditions|declaration)\b", re.IGNORECASE
)

_NUMBER_WORDS_ONES = {
    "zero": 0,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
    "fourteen": 14,
    "fifteen": 15,
    "sixteen": 16,
    "seventeen": 17,
    "eighteen": 18,
    "nineteen": 19,
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
    "sixty": 60,
    "seventy": 70,
    "eighty": 80,
    "ninety": 90,
}
_NUMBER_WORDS_SCALES = {
    "hundred": 100,
    "thousand": 1000,
    "lakh": 100000,
    "lac": 100000,
    "million": 1000000,
    "crore": 10000000,
}


def _normalize_numeric_token(raw: str) -> str:
    """Fix OCR dot-as-thousands-separator (e.g., 1.081.50 -> 1,081.50) safely."""
    cleaned = raw.strip()
    m_ocr_thousand = re.match(r"^(-?\d{1,3})\.(\d{3})\.(\d{1,2})$", cleaned)
    if m_ocr_thousand:
        return f"{m_ocr_thousand.group(1)}{m_ocr_thousand.group(2)}.{m_ocr_thousand.group(3)}"
    return cleaned.replace(",", "")


def _to_decimal(raw: str | None) -> Decimal | None:
    if not raw:
        return None
    cleaned = _normalize_numeric_token(raw)
    try:
        return Decimal(cleaned).quantize(MONEY_QUANTIZE)
    except (InvalidOperation, ValueError):
        return None


def _extract_money_values(segment: str) -> list[Decimal]:
    """Extract plausible currency values from a segment, ignoring HSN/phone/PIN/rates."""
    values: list[Decimal] = []
    # Pre-normalize OCR 1.081.50 -> 1,081.50 inline
    normalized = re.sub(r"\b(\d{1,3})\.(\d{3})\.(\d{2})\b", r"\1,\2.\3", segment)
    # Remove explicit rate annotations like @9%, 9 %, (2.5%) before scanning tokens
    stripped_rates = re.sub(
        r"@\s*\d+(?:\.\d+)?\s*%?|\b\d+(?:\.\d+)?\s*%|\(\s*\d+(?:\.\d+)?\s*%\s*\)", " ", normalized
    )

    for m in _MONEY_TOKEN_RE.finditer(stripped_rates):
        raw_num = m.group(1)
        val = _to_decimal(raw_num)
        if val is not None:
            values.append(val)

    if not values:
        for m in _EXPLICIT_CURR_INT_RE.finditer(stripped_rates):
            val = _to_decimal(m.group(1))
            if val is not None:
                values.append(val)
    return values


def _parse_indian_english_words_amount(text: str) -> Decimal | None:
    """Parse phrases like 'Seventy Five Thousand Only' into Decimal when unambiguous."""
    m = re.search(
        r"(?:amount\s+in\s*words?\s*[:\-]?\s*.*?\n?|(?:indian\s+)?rupees\s+)([A-Za-z\s-]+?\b(?:only|paise\b[A-Za-z\s-]*))",
        text,
        re.IGNORECASE,
    )
    if not m:
        return None
    phrase = re.sub(r"[^a-z\s]", " ", m.group(1).lower())
    words = [w for w in phrase.split() if w not in {"and", "rupees", "indian", "inr", "only"}]
    if not words:
        return None
    total = 0
    current = 0
    recognized = 0
    for w in words:
        if w in _NUMBER_WORDS_ONES:
            current += _NUMBER_WORDS_ONES[w]
            recognized += 1
        elif w == "hundred":
            current = max(1, current) * 100
            recognized += 1
        elif w in _NUMBER_WORDS_SCALES:
            scale = _NUMBER_WORDS_SCALES[w]
            total += max(1, current) * scale
            current = 0
            recognized += 1
    total += current
    if recognized == 0 or total <= 0:
        return None
    return Decimal(total).quantize(MONEY_QUANTIZE)


def _detect_currency(text: str) -> str:
    lower = text.lower()
    for token, iso in _CURRENCY_SYMBOL_MAP.items():
        if token in lower:
            return iso
    if "rupees" in lower:
        return "INR"
    return "INR"


def classify_document_type(text: str, filename_hint: str = "") -> DocumentTypeLiteral:
    """Classify financial document type from content & filename with invoice > receipt > bill."""
    combined = f"{filename_hint}\n{text}".lower()
    if any(k in combined for k in ("credit card statement", "minimum amount due", "card ending")):
        return "credit_card_statement"
    if any(
        k in combined for k in ("account statement", "opening balance", "closing balance", "ifsc")
    ):
        return "bank_statement"
    if any(
        k in combined
        for k in ("loan statement", "emi schedule", "principal outstanding", "amortization")
    ):
        return "loan_statement"
    if any(
        k in combined for k in ("mutual fund", "folio", "demat", "nav", "equity holdings", "isin")
    ):
        return "investment_statement"
    if any(
        k in combined
        for k in ("form 16", "26as", "ais", "assessment year", "income tax", "tds certificate")
    ):
        return "tax_document"
    if any(k in combined for k in ("tax invoice", "invoice no", "inv no", "invoice #", "gstin")):
        return "invoice"
    if any(k in combined for k in ("receipt no", "receipt #", "food court", "pos", "thank you")):
        return "receipt"
    if any(
        k in combined
        for k in (
            "electricity",
            "broadband",
            "water bill",
            "gas bill",
            "utility bill",
            "bill no",
            "due date",
        )
    ):
        return "bill"
    if any(k in combined for k in ("receipt", "upi", "subtotal", "grand total")):
        return "receipt"
    return "other"


def _split_columns(line: str) -> list[str]:
    return [col.strip() for col in re.split(r"\s{2,}", line.strip()) if col.strip()]


def _extract_stacked_column_value(
    lines: list[str], label_re: re.Pattern[str]
) -> list[tuple[str, int, str]]:
    """Find label value candidates inline, in next same-row column, or in column below."""
    hits: list[tuple[str, int, str]] = []
    for idx, line in enumerate(lines):
        cols = _split_columns(line)
        for col_idx, col in enumerate(cols):
            m = label_re.search(col)
            if not m:
                continue
            after = col[m.end() :].strip(" :|-")
            if after:
                hits.append((after, idx + 1, line))
                continue
            # Adjacent same-row column (e.g., "Receipt No  FB-2041")
            if col_idx + 1 < len(cols) and not label_re.search(cols[col_idx + 1]):
                next_same_row = cols[col_idx + 1].strip(" :|-")
                if next_same_row and not next_same_row.endswith(":"):
                    hits.append((next_same_row, idx + 1, line))
            # Check vertically aligned column in next line
            if idx + 1 < len(lines):
                next_cols = _split_columns(lines[idx + 1])
                if col_idx < len(next_cols):
                    hits.append((next_cols[col_idx], idx + 2, f"{line} -> {lines[idx + 1]}"))
                right_offset = len(cols) - col_idx
                if len(next_cols) >= right_offset > 0:
                    hits.append((next_cols[-right_offset], idx + 2, f"{line} -> {lines[idx + 1]}"))
    return hits


def _parse_date_string(text: str) -> date | None:
    for pat, fmt in _DATE_PATTERNS:
        m = pat.search(text)
        if m:
            try:
                return datetime.strptime(m.group(1), fmt).date()
            except ValueError:
                continue
    return None


def _extract_dates(lines: list[str], full_text: str) -> tuple[date | None, date | None]:
    due_dt: date | None = None
    for due_raw, _, _ in _extract_stacked_column_value(
        lines, re.compile(r"\bdue\s*date\b", re.IGNORECASE)
    ):
        cand = _parse_date_string(due_raw)
        if cand is not None:
            due_dt = cand
            break

    tx_dt: date | None = None
    for inv_raw, _, _ in _extract_stacked_column_value(
        lines, re.compile(r"\b(?:invoice|bill|receipt|voucher|order)?\s*date\s*:?", re.IGNORECASE)
    ):
        cand = _parse_date_string(inv_raw)
        if cand is not None and (due_dt is None or cand != due_dt):
            tx_dt = cand
            break
    if tx_dt is None:
        # Exclude due-date matches if searching lines
        for line in lines:
            if "due date" in line.lower():
                continue
            cand = _parse_date_string(line)
            if cand is not None:
                tx_dt = cand
                break
        if tx_dt is None:
            tx_dt = _parse_date_string(full_text)
    return tx_dt, due_dt


def _extract_merchant_and_address(
    lines: list[str],
) -> tuple[str | None, str | None, dict[str, Any]]:
    skip_tokens = (
        "tax invoice",
        "invoice",
        "receipt",
        "statement",
        "date",
        "bill",
        "gstin",
        "page ",
        "original",
        "duplicate",
        "buyer",
        "consignee",
    )
    merchant: str | None = None
    merchant_line_idx = -1
    for idx, line in enumerate(lines[:8]):
        first_col = _split_columns(line)[0] if _split_columns(line) else ""
        clean = sanitize_untrusted_text(first_col, max_len=150).strip(" :|-")
        if len(clean) < 3:
            continue
        lower = clean.lower()
        if any(tok in lower for tok in skip_tokens):
            continue
        if re.fullmatch(r"[\d\W]+", clean):
            continue
        merchant = clean[:150]
        merchant_line_idx = idx
        break

    address_parts: list[str] = []
    if merchant_line_idx >= 0:
        for line in lines[merchant_line_idx + 1 : merchant_line_idx + 4]:
            first_col = _split_columns(line)[0] if _split_columns(line) else ""
            clean = sanitize_untrusted_text(first_col, max_len=160).strip(" ,:|-")
            lower = clean.lower()
            if not clean or any(
                k in lower
                for k in ("gstin", "e-mail", "email", "buyer", "date", "receipt no", "customer")
            ):
                break
            if clean.lower().startswith("ph"):
                continue
            if any(
                k in lower
                for k in (
                    "street",
                    "road",
                    "rd",
                    "shop",
                    "nagar",
                    "madurai",
                    "pune",
                    "mumbai",
                    "delhi",
                    "chennai",
                    "bengaluru",
                    "-",
                )
            ) or re.search(r"\b\d{6}\b", clean):
                address_parts.append(clean)

    ref = (
        {
            "merchant_name": {
                "page": 1,
                "snippet": lines[merchant_line_idx][:160],
            }
        }
        if merchant_line_idx >= 0
        else {}
    )
    address = ", ".join(address_parts)[:240] if address_parts else None
    return merchant, address, ref


def _extract_doc_number(lines: list[str], doc_type: str) -> tuple[str | None, str | None]:
    hits = _extract_stacked_column_value(
        lines,
        re.compile(
            r"\b(?:invoice|inv|receipt|bill|voucher|order|ref(?:erence)?)\s*(?:no\.?|number|#)\s*:?",
            re.IGNORECASE,
        ),
    )
    for raw, _, _ in hits:
        token = raw.split()[0].strip(" :|-")
        clean = sanitize_untrusted_text(token, max_len=80)
        if (
            clean
            and any(ch.isdigit() for ch in clean)
            and clean.lower() not in {"date", "cash", "upi", "mode"}
            and not re.fullmatch(r"\d{1,2}-[A-Za-z]{3}-\d{2,4}", clean)
        ):
            return clean, (clean if doc_type == "receipt" else None)
    return None, None


def _parse_line_items(lines: list[str], summary_start_idx: int) -> list[ExtractedLineItem]:
    items: list[ExtractedLineItem] = []
    scan_lines = lines[:summary_start_idx] if summary_start_idx > 0 else lines

    for idx, ln in enumerate(scan_lines):
        lower = ln.lower()
        if any(
            k in lower
            for k in (
                "total",
                "subtotal",
                "sub total",
                "taxable",
                "cgst",
                "sgst",
                "igst",
                "discount",
                "balance",
                "outstanding",
                "gstin",
                "ph:",
                "amount inwords",
            )
        ):
            continue

        # Pattern 1: "2 x Veg Thali  R360.00" (or amount on line after)
        m_qty = _QTY_DESC_LINE_RE.match(ln)
        if m_qty and m_qty.group("amounts"):
            vals = _extract_money_values(m_qty.group("amounts"))
            qty = _to_decimal(m_qty.group("qty")) or Decimal("1.00")
            desc = sanitize_untrusted_text(m_qty.group("desc"), max_len=180).strip(" -|")
            if vals and desc and qty > Decimal("0.00"):
                line_total = vals[-1]
                unit_p = vals[0] if len(vals) >= 2 else (line_total / qty).quantize(MONEY_QUANTIZE)
                items.append(
                    ExtractedLineItem(
                        description=desc,
                        quantity=qty,
                        unit_price=unit_p,
                        line_total=line_total,
                    )
                )
                continue

        # Pattern 2: "Veg Thali 2 x 180.00 360.00"
        m_desc_x = _DESC_X_QTY_RE.match(ln)
        if m_desc_x:
            qty = _to_decimal(m_desc_x.group("qty")) or Decimal("1.00")
            unit_p_cand: Decimal | None = _to_decimal(m_desc_x.group("unit"))
            item_total = _to_decimal(m_desc_x.group("total"))
            desc = sanitize_untrusted_text(m_desc_x.group("desc"), max_len=180)
            if item_total and item_total > Decimal("0.00") and desc:
                items.append(
                    ExtractedLineItem(
                        description=desc,
                        quantity=qty,
                        unit_price=unit_p_cand or item_total,
                        line_total=item_total,
                    )
                )
                continue

        # Pattern 3: Numbered invoice table row ("1  LAPTOP ...  84713010  18  1 nos  63,559.32")
        m_sno = _SERIAL_TABLE_ROW_RE.match(ln)
        if m_sno and int(m_sno.group("sno")) <= 200:
            rest = m_sno.group("rest")
            # Split by multi-space columns first for accuracy
            cols = _split_columns(rest)
            desc_col = cols[0] if cols else rest
            tail_str = "  ".join(cols[1:]) if len(cols) > 1 else rest
            money_vals = _extract_money_values(tail_str if len(cols) > 1 else rest)
            if money_vals:
                qty_val = Decimal("1.00")
                unit_label: str | None = None
                qm = _QTY_UNIT_RE.search(tail_str if len(cols) > 1 else rest)
                if qm:
                    qty_val = _to_decimal(qm.group("qty")) or Decimal("1.00")
                    unit_label = qm.group("unit").lower()
                # Check integer GST% column like '18' or '18%'
                tax_rate_val: Decimal | None = None
                for c in cols[1:]:
                    rm = re.fullmatch(r"(\d{1,2}(?:\.\d+)?)\s*%?", c)
                    if rm and Decimal(rm.group(1)) <= Decimal("40"):
                        tax_rate_val = Decimal(rm.group(1)).quantize(MONEY_QUANTIZE)
                        break

                line_total = money_vals[-1]
                # Rightmost amount is taxable row total when preceding net/rate cols exist
                unit_price = (
                    money_vals[-2]
                    if len(money_vals) >= 2
                    else (line_total / max(qty_val, Decimal("1.00"))).quantize(MONEY_QUANTIZE)
                )
                if unit_price > line_total and qty_val <= Decimal("1.00") and len(money_vals) >= 2:
                    # Wait: if [75000.00, 63559.32, 63559.32], Rate per unit is 63559.32
                    unit_price = line_total
                desc_clean = sanitize_untrusted_text(desc_col, max_len=200)
                if idx + 1 < len(scan_lines) and scan_lines[idx + 1].strip().upper().startswith(
                    "S.N:"
                ):
                    desc_clean = f"{desc_clean} ({scan_lines[idx + 1].strip()})"[:255]
                if desc_clean and line_total > Decimal("0.00"):
                    items.append(
                        ExtractedLineItem(
                            description=desc_clean,
                            quantity=qty_val,
                            unit=unit_label,
                            unit_price=unit_price,
                            tax_rate=tax_rate_val,
                            line_total=line_total,
                        )
                    )
                    continue

        # Pattern 4: Simple trailing amount line ("Masala Dosa  110.00")
        m_simple = _TRAILING_MONEY_LINE_RE.match(ln)
        if m_simple:
            desc = sanitize_untrusted_text(m_simple.group("desc"), max_len=180)
            total_v = _to_decimal(m_simple.group("total"))
            lower_desc = desc.lower()
            if (
                desc
                and total_v
                and total_v > Decimal("0.00")
                and not any(
                    k in lower_desc
                    for k in ("date", "time", "invoice", "receipt", "phone", "gstin", "hsn")
                )
            ):
                items.append(
                    ExtractedLineItem(
                        description=desc,
                        quantity=Decimal("1.00"),
                        unit_price=total_v,
                        line_total=total_v,
                    )
                )

    return items


def _reconcile_amounts(
    *,
    subtotal: Decimal | None,
    cgst: Decimal | None,
    sgst: Decimal | None,
    igst: Decimal | None,
    other_tax: Decimal | None,
    total_tax: Decimal | None,
    discount: Decimal | None,
    shipping: Decimal | None,
    round_off: Decimal | None,
    total: Decimal | None,
    line_items: list[ExtractedLineItem],
) -> list[str]:
    warnings: list[str] = []

    if cgst is not None or sgst is not None or igst is not None or other_tax is not None:
        tax_parts = sum(
            (v for v in (cgst, sgst, igst, other_tax) if v is not None),
            Decimal("0.00"),
        ).quantize(MONEY_QUANTIZE)
        if total_tax is not None and abs(tax_parts - total_tax) > Decimal("1.00"):
            warnings.append(
                f"Tax component sum ({tax_parts}) differs from stated total tax ({total_tax})."
            )

    eff_tax = total_tax if total_tax is not None else Decimal("0.00")
    eff_disc = discount if discount is not None else Decimal("0.00")
    eff_ship = shipping if shipping is not None else Decimal("0.00")
    eff_round = round_off if round_off is not None else Decimal("0.00")

    if subtotal is not None and total is not None:
        expected = subtotal + eff_tax - eff_disc + eff_ship + eff_round
        diff = abs(expected - total)
        if diff > Decimal("1.00"):
            # Check if subtotal was already tax-inclusive (subtotal - disc + ship + round == total)
            inclusive_diff = abs((subtotal - eff_disc + eff_ship + eff_round) - total)
            if inclusive_diff > Decimal("1.00"):
                warnings.append(
                    f"Arithmetic mismatch: subtotal ({subtotal}) + tax ({eff_tax}) "
                    f"- discount ({eff_disc}) = {expected}, differs from total ({total})."
                )

    if line_items:
        item_sum = sum(
            ((item.line_total or Decimal("0.00")) for item in line_items),
            Decimal("0.00"),
        ).quantize(MONEY_QUANTIZE)
        ref_total = subtotal if subtotal is not None else total
        if (
            ref_total is not None
            and item_sum > Decimal("0.00")
            and abs(item_sum - ref_total) > Decimal("2.00")
        ):
            warnings.append(
                f"Line-item sum ({item_sum}) differs from document subtotal/total ({ref_total})."
            )

    if total is None:
        warnings.append("Total monetary amount could not be extracted confidently.")
    return warnings


def extract_structured_financial_fields(
    *,
    sanitized_text: str,
    filename_hint: str = "",
    base_ocr_confidence: float = 0.85,
) -> StructuredDocumentExtractionPayload:
    """Parse structured invoice/receipt/statement fields with Decimal precision & tax separation."""
    lines = [ln.strip() for ln in sanitized_text.splitlines() if ln.strip()]
    doc_type = classify_document_type(sanitized_text, filename_hint=filename_hint)
    currency = _detect_currency(sanitized_text)
    merchant, merchant_address, source_refs = _extract_merchant_and_address(lines)
    invoice_number, receipt_number = _extract_doc_number(lines, doc_type)
    tx_date, due_date = _extract_dates(lines, sanitized_text)

    payment_method: str | None = None
    pay_hits = _extract_stacked_column_value(
        lines,
        re.compile(
            r"\b(?:payment\s*(?:mode|method)|terms\s+of\s+payment|mode|payment)\b", re.IGNORECASE
        ),
    )
    candidate_sources = [h[0] for h in pay_hits] + [sanitized_text]
    for candidate_src in candidate_sources:
        pm = _PAYMENT_METHOD_RE.search(candidate_src)
        if pm:
            payment_method = pm.group(1).strip()
            break

    # Locate boundary of HSN/GST tax summary table or terms footer
    tax_table_start = len(lines)
    summary_start_idx = -1
    for idx, ln in enumerate(lines):
        if summary_start_idx < 0 and re.search(
            r"\b(sub\s*[- ]?total|cgst|sgst|igst|grand\s+total|net\s+payable)\b", ln, re.IGNORECASE
        ):
            summary_start_idx = idx
        if tax_table_start == len(lines) and _TAX_SUMMARY_HEADER_RE.search(ln):
            tax_table_start = idx
        if _TERMS_HEADER_RE.search(ln) and idx > 5:
            if tax_table_start == len(lines):
                tax_table_start = idx
            break

    cgst_val: Decimal | None = None
    sgst_val: Decimal | None = None
    igst_val: Decimal | None = None
    other_tax_val: Decimal | None = None
    explicit_total_tax: Decimal | None = None

    subtotal_amount: Decimal | None = None
    discount_amount: Decimal | None = None
    shipping_amount: Decimal | None = None
    round_off_amount: Decimal | None = None
    amount_paid: Decimal | None = None
    outstanding_amount: Decimal | None = None

    grand_total_candidates: list[
        tuple[Decimal, int, str, int]
    ] = []  # (val, label_rank, line, line_no)

    for idx, ln in enumerate(lines):
        in_tax_table = idx >= tax_table_start
        lower = ln.lower()

        if in_tax_table:
            # Parse explicit total row inside HSN/SAC summary if useful for total tax
            if re.search(r"^\s*total\b", lower):
                vals = _extract_money_values(ln)
                if len(vals) >= 4:
                    # Compare HSN summary totals against extracted tax components
                    c_sum = (
                        (cgst_val or Decimal("0.00"))
                        + (sgst_val or Decimal("0.00"))
                        + (igst_val or Decimal("0.00"))
                    )
                    if c_sum > Decimal("0.00") and any(
                        abs(v - c_sum) <= Decimal("0.50") for v in vals
                    ):
                        explicit_total_tax = c_sum.quantize(MONEY_QUANTIZE)
            continue

        # Merge summary label columns across intervening tax-rate columns
        segments = _split_columns(ln)
        grouped_segs: list[str] = []
        i = 0
        while i < len(segments):
            cur = segments[i]
            if (
                i + 1 < len(segments)
                and not _extract_money_values(cur)
                and re.search(
                    r"\b(total|sub\s*[- ]?total|cgst|sgst|igst|utgst|cess|tax|vat|"
                    r"discount|shipping|delivery|round|paid|outstanding)\b",
                    cur,
                    re.IGNORECASE,
                )
            ):
                combined = cur
                j = i + 1
                merged_money = False
                while j < len(segments):
                    seg_j = segments[j]
                    # Stop before another unrelated summary label
                    if (
                        j > i + 1
                        and not _extract_money_values(seg_j)
                        and not re.search(r"\d\s*%", seg_j)
                    ):
                        break
                    combined += "  " + seg_j
                    if _extract_money_values(seg_j):
                        merged_money = True
                        j += 1
                        break
                    j += 1
                if merged_money:
                    grouped_segs.append(combined)
                    i = j
                    continue
            grouped_segs.append(cur)
            i += 1

        for seg in grouped_segs:
            vals = _extract_money_values(seg)
            if not vals:
                continue
            seg_lower = seg.lower()
            val = vals[-1]

            if re.search(
                r"\b(sub\s*[- ]?total|item\s*total|taxable\s*(?:value|amount))\b", seg_lower
            ):
                subtotal_amount = val
                source_refs["subtotal_amount"] = {"page": 1, "snippet": seg[:160]}
            elif re.search(r"\bcgst\b", seg_lower):
                cgst_val = val
                source_refs["cgst_amount"] = {"page": 1, "snippet": seg[:160]}
            elif re.search(r"\b(?:sgst|utgst)\b", seg_lower):
                sgst_val = val
                source_refs["sgst_amount"] = {"page": 1, "snippet": seg[:160]}
            elif re.search(r"\bigst\b", seg_lower):
                igst_val = val
                source_refs["igst_amount"] = {"page": 1, "snippet": seg[:160]}
            elif (
                re.search(r"\b(?:total\s+tax|gst\b|tax\s*amount|vat\b)\b", seg_lower)
                and "invoice" not in seg_lower
                and "taxable" not in seg_lower
            ):
                if "gstin" not in seg_lower:
                    other_tax_val = val
                    source_refs["tax_amount"] = {"page": 1, "snippet": seg[:160]}
            elif re.search(r"\b(discount|promo\s+off|savings)\b", seg_lower):
                discount_amount = abs(val)
            elif re.search(r"\b(shipping|delivery\s+charge|freight|packaging)\b", seg_lower):
                shipping_amount = val
            elif re.search(r"\bround\s*[- ]?off\b", seg_lower):
                round_off_amount = val
            elif re.search(r"\b(amount\s+paid|paid\s+amount)\b", seg_lower):
                amount_paid = val
            elif re.search(
                r"\b(total\s+outstanding|over\s*due\s+outstanding|balance\s+due|outstanding)\b",
                seg_lower,
            ):
                outstanding_amount = val
            elif re.search(
                r"\b(grand\s+total|net\s+payable|amount\s+payable|total\s+payable|invoice\s+total|bill\s+total)\b",
                seg_lower,
            ):
                grand_total_candidates.append((val, 3, seg, idx + 1))
            elif re.search(r"\b(?:amount\s+due|total)\b", seg_lower) and not re.search(
                r"\b(sub\s*[- ]?total|tax|qty|outstanding)\b", seg_lower
            ):
                grand_total_candidates.append((val, 2, seg, idx + 1))

    # Derive itemized vs aggregate tax cleanly (never inventing 0.00 when absent!)
    component_sum = Decimal("0.00")
    has_component = False
    for comp in (cgst_val, sgst_val, igst_val, other_tax_val):
        if comp is not None:
            component_sum += comp
            has_component = True

    total_tax_amount: Decimal | None = None
    if has_component:
        total_tax_amount = component_sum.quantize(MONEY_QUANTIZE)
    elif explicit_total_tax is not None:
        total_tax_amount = explicit_total_tax.quantize(MONEY_QUANTIZE)

    inwords_total = _parse_indian_english_words_amount(sanitized_text)

    # Score grand total candidates deterministically
    total_amount: Decimal | None = None
    ambiguous_fields: list[dict[str, Any]] = []
    if grand_total_candidates:
        eff_sub = subtotal_amount
        eff_tax = total_tax_amount or Decimal("0.00")
        eff_disc = discount_amount or Decimal("0.00")
        eff_ship = shipping_amount or Decimal("0.00")
        eff_round = round_off_amount or Decimal("0.00")

        scored: list[tuple[float, int, Decimal, str]] = []
        for val, rank, seg, line_no in grand_total_candidates:
            score = float(rank)
            if eff_sub is not None:
                expected = eff_sub + eff_tax - eff_disc + eff_ship + eff_round
                if abs(val - expected) <= Decimal("1.00"):
                    score += 6.0
                elif abs(val - (eff_sub - eff_disc + eff_ship + eff_round)) <= Decimal("1.00"):
                    score += 4.5
                if val >= eff_sub:
                    score += 1.5
            if inwords_total is not None and abs(val - inwords_total) <= Decimal("1.00"):
                score += 3.0
            scored.append((score, line_no, val, seg))

        scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
        total_amount = scored[0][2]
        source_refs["total_amount"] = {"page": 1, "snippet": scored[0][3][:160]}

        # Check genuine ambiguity among distinct candidate totals outside tax tables
        distinct_top = {s[2] for s in scored if s[0] >= scored[0][0] - 1.5}
        if len(distinct_top) > 1:
            ambiguous_fields.append(
                {
                    "field": "total_amount",
                    "candidates": [str(v) for v in sorted(distinct_top)],
                    "selected": str(total_amount),
                }
            )

    line_items = _parse_line_items(lines, summary_start_idx)

    warnings = _reconcile_amounts(
        subtotal=subtotal_amount,
        cgst=cgst_val,
        sgst=sgst_val,
        igst=igst_val,
        other_tax=other_tax_val,
        total_tax=total_tax_amount,
        discount=discount_amount,
        shipping=shipping_amount,
        round_off=round_off_amount,
        total=total_amount,
        line_items=line_items,
    )

    field_conf: dict[str, float] = {
        "merchant_name": round(min(0.95, base_ocr_confidence), 4) if merchant else 0.0,
        "transaction_date": round(min(0.95, base_ocr_confidence), 4) if tx_date else 0.0,
        "subtotal_amount": round(min(0.95, base_ocr_confidence), 4)
        if subtotal_amount is not None
        else 0.0,
        "total_amount": round(min(0.96, base_ocr_confidence), 4)
        if total_amount is not None
        else 0.0,
        "tax_amount": round(min(0.92, base_ocr_confidence), 4)
        if total_tax_amount is not None
        else 0.0,
        "invoice_number": round(min(0.92, base_ocr_confidence), 4) if invoice_number else 0.0,
    }
    present_scores = [v for v in field_conf.values() if v > 0]
    overall_conf = (
        Decimal(str(round(sum(present_scores) / len(present_scores), 4)))
        if present_scores
        else Decimal(str(round(base_ocr_confidence * 0.5, 4)))
    )

    return StructuredDocumentExtractionPayload(
        document_type=doc_type,
        merchant_name=merchant,
        merchant_address=merchant_address,
        transaction_date=tx_date,
        due_date=due_date,
        subtotal_amount=subtotal_amount,
        cgst_amount=cgst_val,
        sgst_amount=sgst_val,
        igst_amount=igst_val,
        other_tax_amount=other_tax_val,
        tax_amount=total_tax_amount,
        total_tax_amount=total_tax_amount,
        discount_amount=discount_amount,
        shipping_amount=shipping_amount,
        round_off_amount=round_off_amount,
        total_amount=total_amount,
        amount_paid=amount_paid,
        outstanding_amount=outstanding_amount,
        currency=currency,
        payment_method=payment_method,
        account_hint=None,
        invoice_number=invoice_number,
        receipt_number=receipt_number,
        line_items=line_items,
        field_confidences=field_conf,
        ambiguous_fields=ambiguous_fields,
        source_references=source_refs,
        reconciliation_warnings=warnings,
        overall_confidence=overall_conf,
        raw_metadata={"line_item_count": len(line_items)},
    )
