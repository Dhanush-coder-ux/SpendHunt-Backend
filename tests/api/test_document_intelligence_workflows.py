"""Phase 12 regression tests: PDF classification, tax extraction, RAG, and ledger integrity."""

import io
from decimal import Decimal
from pathlib import Path

import pytest
from httpx import AsyncClient
from PIL import Image, ImageDraw

from app.modules.rag.ingestion.extractors.document_extractor import extract_document_content
from app.modules.rag.ingestion.extractors.financial_extractor import (
    extract_structured_financial_fields,
)
from app.modules.rag.ingestion.ocr.base import OCRPageResult, OCRProvider
from app.modules.rag.ingestion.ocr.rapidocr_provider import RapidOCROCRProvider

_REAL_PDF_PATH = Path(r"C:\Users\Dhanush Kumar\OneDrive\Documents\Accounting Voucher.pdf")
_REAL_WEBP_PATH = Path(r"D:\food-bill-generator.webp")


def _load_pdf_bytes_sync() -> bytes:
    return (
        _REAL_PDF_PATH.read_bytes()
        if _REAL_PDF_PATH.exists()
        else _build_synthetic_pdf_bytes_from_minimal_pdf()
    )


def _load_optional_webp_bytes_sync() -> bytes | None:
    return _REAL_WEBP_PATH.read_bytes() if _REAL_WEBP_PATH.exists() else None


class _FailIfCalledOCRProvider(OCRProvider):
    provider_name = "forbidden"
    model_name = "none"

    async def extract_text_from_image(
        self,
        *,
        image_bytes: bytes,
        mime_type: str,
        page_number: int = 1,
    ) -> OCRPageResult:
        raise AssertionError("OCR should NOT run on text-based native PDF pages.")


def _build_layout_pdf_invoice_text() -> str:
    return (
        "TAX INVOICE\n"
        "Asian Computers  Inv No :  Date :\n"
        "153, NORTH VELI STREET ,  GSTN-2526-2219  19-Mar-26\n"
        "Madurai - 625001\n"
        "Ph: 0452-4240100 ,  Ledger Info:  Terms of Payment\n"
        "GSTIN/UIN: 33CEJPJ7013P1Z8  Cash  1 Days\n"
        "Mode:  CASH\n"
        "Due Date :  20-Mar-26\n"
        "1  LENOVO LAPTOP (83JC00GCIN)  84713010  18  1 nos  75,000.00  63,559.32  63,559.32\n"
        "S.N:MP2SCNQK\n"
        "Sub Total  63,559.32\n"
        "CGST@9%  9 %  5,720.34\n"
        "SGST@9%  9 %  5,720.34\n"
        "Amount Inwords :  TOTAL  75,000.00\n"
        "Indian Rupees Seventy Five Thousand Only\n"
        "HSN/SAC  Taxable Value  Central Tax  State Tax  Total Tax Amount\n"
        "84713010  63,559.32  9%  5,720.34  9%  5,720.34  11,440.68\n"
        "Total  63,559.32  5,720.34  5,720.34  11,440.68\n"
    )


def _build_synthetic_pdf_bytes_from_minimal_pdf() -> bytes:
    """Create a valid minimal text-based single-page PDF using ReportLab-free raw PDF objects."""
    stream_lines = [
        "BT /F1 10 Tf 40 760 Td (TAX INVOICE) Tj",
        "0 -16 Td (Asian Computers   Inv No : GSTN-2526-2219   Date : 19-Mar-26) Tj",
        "0 -16 Td (153, NORTH VELI STREET, Madurai - 625001) Tj",
        "0 -16 Td (Mode: CASH   Due Date : 20-Mar-26) Tj",
        "0 -16 Td (1  LENOVO LAPTOP 83JC00GCIN  1 nos  63,559.32) Tj",
        "0 -16 Td (Sub Total  63,559.32) Tj",
        "0 -16 Td (CGST@9%  9 %  5,720.34) Tj",
        "0 -16 Td (SGST@9%  9 %  5,720.34) Tj",
        "0 -16 Td (TOTAL  75,000.00) Tj",
        "0 -16 Td (HSN/SAC Taxable Value Central Tax State Tax Total Tax Amount) Tj",
        "0 -16 Td (Total  63,559.32  5,720.34  5,720.34  11,440.68) Tj ET",
    ]
    stream = "\n".join(stream_lines).encode("latin-1")
    objs = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >> endobj\n",
        b"4 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
        f"5 0 obj << /Length {len(stream)} >> stream\n".encode("latin-1")
        + stream
        + b"\nendstream endobj\n",
    ]
    header = b"%PDF-1.4\n"
    offsets: list[int] = []
    body = bytearray(header)
    for o in objs:
        offsets.append(len(body))
        body.extend(o)
    xref_pos = len(body)
    body.extend(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode("latin-1"))
    for off in offsets:
        body.extend(f"{off:010d} 00000 n \n".encode("latin-1"))
    body.extend(
        f"trailer << /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode(
            "latin-1"
        )
    )
    return bytes(body)


def _build_synthetic_food_receipt_webp() -> bytes:
    img = Image.new("RGB", (540, 420), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    lines = [
        "ANNAPURNA FOOD COURT",
        "Receipt No FB-2041",
        "Date 2026-10-14",
        "Payment UPI",
        "2 x Veg Thali       360.00",
        "1 x Masala Dosa     110.00",
        "1 x Paneer Masala   240.00",
        "SUBTOTAL            710.00",
        "CGST (2.5%)          17.75",
        "SGST (2.5%)          17.75",
        "TOTAL               745.50",
    ]
    y = 20
    for line in lines:
        draw.text((24, y), line, fill=(0, 0, 0))
        y += 32
    buf = io.BytesIO()
    img.save(buf, format="WEBP")
    return buf.getvalue()


async def _register_and_login(
    client: AsyncClient, email: str, password: str = "StrongPass!2026"
) -> dict[str, str]:
    await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": password, "full_name": "Doc Tester"},
    )
    login = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
    )
    assert login.status_code == 200
    token = login.json()["data"]["tokens"]["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_financial_extractor_separates_grand_total_from_hsn_tax_total() -> None:
    payload = extract_structured_financial_fields(
        sanitized_text=_build_layout_pdf_invoice_text(),
        filename_hint="Accounting Voucher.pdf",
        base_ocr_confidence=0.96,
    )
    assert payload.document_type == "invoice"
    assert payload.merchant_name == "Asian Computers"
    assert payload.invoice_number == "GSTN-2526-2219"
    assert str(payload.transaction_date) == "2026-03-19"
    assert str(payload.due_date) == "2026-03-20"
    assert payload.subtotal_amount == Decimal("63559.32")
    assert payload.cgst_amount == Decimal("5720.34")
    assert payload.sgst_amount == Decimal("5720.34")
    assert payload.igst_amount is None
    assert payload.total_tax_amount == Decimal("11440.68")
    assert payload.total_amount == Decimal("75000.00")
    assert payload.payment_method == "CASH"
    assert len(payload.line_items) == 1
    assert payload.line_items[0].line_total == Decimal("63559.32")
    assert payload.reconciliation_warnings == []


def test_financial_extractor_leaves_missing_taxes_as_null() -> None:
    text = (
        "METRO COFFEE HOUSE\n"
        "Receipt No: MCH-109\n"
        "Date: 2026-11-05\n"
        "1 x Cappuccino  220.00\n"
        "Total  220.00\n"
        "Payment: UPI\n"
    )
    payload = extract_structured_financial_fields(
        sanitized_text=text,
        filename_hint="coffee.png",
        base_ocr_confidence=0.90,
    )
    assert payload.total_amount == Decimal("220.00")
    assert payload.cgst_amount is None
    assert payload.sgst_amount is None
    assert payload.igst_amount is None
    assert payload.tax_amount is None
    assert payload.total_tax_amount is None
    assert payload.reconciliation_warnings == []


@pytest.mark.asyncio
async def test_native_pdf_skips_ocr_and_extracts_exact_totals() -> None:
    pdf_bytes = _load_pdf_bytes_sync()
    extracted = await extract_document_content(
        content=pdf_bytes,
        file_extension=".pdf",
        mime_type="application/pdf",
        ocr_provider=_FailIfCalledOCRProvider(),
    )
    assert extracted.pdf_classification == "text_based"
    assert extracted.ocr_used is False

    structured = extract_structured_financial_fields(
        sanitized_text=extracted.sanitized_text,
        filename_hint="Accounting Voucher.pdf",
        base_ocr_confidence=extracted.average_confidence,
    )
    assert structured.merchant_name == "Asian Computers"
    assert structured.invoice_number == "GSTN-2526-2219"
    assert structured.subtotal_amount == Decimal("63559.32")
    assert structured.cgst_amount == Decimal("5720.34")
    assert structured.sgst_amount == Decimal("5720.34")
    assert structured.total_tax_amount == Decimal("11440.68")
    assert structured.total_amount == Decimal("75000.00")
    assert structured.reconciliation_warnings == []


@pytest.mark.asyncio
async def test_webp_ocr_pipeline_on_annapurna_fixture() -> None:
    webp_bytes = _load_optional_webp_bytes_sync()
    if webp_bytes is None:
        pytest.skip("Optional real local WebP fixture not present in environment.")
    ocr = RapidOCROCRProvider()
    extracted = await extract_document_content(
        content=webp_bytes,
        file_extension=".webp",
        mime_type="image/webp",
        ocr_provider=ocr,
    )
    assert extracted.ocr_used is True
    structured = extract_structured_financial_fields(
        sanitized_text=extracted.sanitized_text,
        filename_hint="food-bill-generator.webp",
        base_ocr_confidence=extracted.average_confidence,
    )
    assert structured.document_type == "receipt"
    assert structured.merchant_name == "ANNAPURNA FOOD COURT"
    assert structured.invoice_number == "FB-2041"
    assert str(structured.transaction_date) == "2026-10-14"
    assert structured.payment_method == "UPI"
    assert structured.subtotal_amount == Decimal("1030.00")
    assert structured.cgst_amount == Decimal("25.75")
    assert structured.sgst_amount == Decimal("25.75")
    assert structured.total_tax_amount == Decimal("51.50")
    assert structured.total_amount == Decimal("1081.50")
    assert len(structured.line_items) == 5
    assert structured.reconciliation_warnings == []


@pytest.mark.asyncio
async def test_end_to_end_pdf_spendhunt_chat_and_transaction_ledger_preservation(
    client: AsyncClient,
) -> None:
    headers_a = await _register_and_login(client, "docintel_a@finpilot.ai")
    headers_b = await _register_and_login(client, "docintel_b@finpilot.ai")

    acc_resp = await client.post(
        "/api/v1/accounts",
        json={
            "name": "ICICI Salary",
            "account_type": "savings",
            "currency": "INR",
            "opening_balance": "100000.00",
        },
        headers=headers_a,
    )
    assert acc_resp.status_code == 201
    account_id = acc_resp.json()["data"]["id"]

    pdf_bytes = _load_pdf_bytes_sync()
    up = await client.post(
        "/api/v1/documents/upload?process_sync=true",
        files={"file": ("Accounting_Voucher.pdf", pdf_bytes, "application/pdf")},
        headers=headers_a,
    )
    assert up.status_code == 201
    doc_id = up.json()["data"]["document_id"]
    assert up.json()["data"]["indexing_status"] == "completed"

    ext = await client.get(f"/api/v1/documents/{doc_id}/extraction", headers=headers_a)
    assert ext.status_code == 200
    ext_data = ext.json()["data"]
    assert Decimal(ext_data["total_amount"]) == Decimal("75000.00")
    assert Decimal(ext_data["total_tax_amount"]) == Decimal("11440.68")
    assert Decimal(ext_data["cgst_amount"]) == Decimal("5720.34")
    assert Decimal(ext_data["sgst_amount"]) == Decimal("5720.34")
    assert ext_data["reconciliation_warnings_json"] == []

    # Ask SpendHunt AI with attached document_ids (routes directly to document_agent)
    chat_res = await client.post(
        "/api/v1/ai/chat",
        json={
            "message": "What is the grand total and tax breakdown?",
            "currency": "INR",
            "document_ids": [doc_id],
        },
        headers=headers_a,
    )
    assert chat_res.status_code == 200
    chat_data = chat_res.json()["data"]
    assert chat_data["agent"] == "document_agent"
    assert "75000.00" in chat_data["response"] or "75,000.00" in chat_data["response"]
    assert chat_data["citations"]

    # Cross-tenant isolation: User B cannot attach User A's document_ids
    cross_res = await client.post(
        "/api/v1/ai/chat",
        json={
            "message": "Read the attached invoice totals",
            "currency": "INR",
            "document_ids": [doc_id],
        },
        headers=headers_b,
    )
    assert cross_res.status_code == 200
    assert "75000.00" not in cross_res.json()["data"]["response"]
    assert "Asian Computers" not in cross_res.json()["data"]["response"]

    # Create HITL transaction proposal -> approve -> check balance -> edit -> delete doc
    prop = await client.post(
        f"/api/v1/documents/{doc_id}/propose-transaction",
        json={"account_id": account_id, "transaction_type": "expense"},
        headers=headers_a,
    )
    assert prop.status_code == 201
    action_id = prop.json()["data"]["proposed_action_id"]

    approve = await client.post(
        f"/api/v1/ai/actions/{action_id}/approve",
        json={"confirm": True},
        headers=headers_a,
    )
    assert approve.status_code == 200
    tx_id = approve.json()["data"]["executed_entity_id"]
    assert tx_id is not None

    bal = await client.get(f"/api/v1/accounts/{account_id}/balance", headers=headers_a)
    assert Decimal(bal.json()["data"]["current_balance"]) == Decimal("25000.00")

    # Delete source document -> posted ledger transaction MUST remain intact!
    del_doc = await client.delete(f"/api/v1/documents/{doc_id}", headers=headers_a)
    assert del_doc.status_code == 200

    tx_get = await client.get(f"/api/v1/transactions/{tx_id}", headers=headers_a)
    assert tx_get.status_code == 200
    assert Decimal(tx_get.json()["data"]["amount"]) == Decimal("75000.00")
    assert tx_get.json()["data"]["reference_number"] == "GSTN-2526-2219"

    # Update & reverse transaction verify full financial ledger integrity
    upd = await client.patch(
        f"/api/v1/transactions/{tx_id}",
        json={"amount": "74000.00", "notes": "Negotiated discount"},
        headers=headers_a,
    )
    assert upd.status_code == 200
    bal2 = await client.get(f"/api/v1/accounts/{account_id}/balance", headers=headers_a)
    assert Decimal(bal2.json()["data"]["current_balance"]) == Decimal("26000.00")

    rev = await client.delete(f"/api/v1/transactions/{tx_id}", headers=headers_a)
    assert rev.status_code == 200
    assert rev.json()["data"]["status"] == "reversed"
    bal3 = await client.get(f"/api/v1/accounts/{account_id}/balance", headers=headers_a)
    assert Decimal(bal3.json()["data"]["current_balance"]) == Decimal("100000.00")

    # WebP upload test via API
    webp_res = await client.post(
        "/api/v1/documents/upload?process_sync=true",
        files={"file": ("food_receipt.webp", _build_synthetic_food_receipt_webp(), "image/webp")},
        headers=headers_a,
    )
    assert webp_res.status_code == 201
    assert webp_res.json()["data"]["ocr_status"] == "completed"
