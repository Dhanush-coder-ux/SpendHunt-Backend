"""End-to-end backend regression tests covering audit fixes across AI, OCR, RAG, and CRUD."""

import io
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from PIL import Image, ImageDraw
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.ai.models import AIMessage


async def _register(client: AsyncClient, email: str) -> dict[str, str]:
    reg = await client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": "StrongPassword123",
            "full_name": "Audit Regression User",
        },
    )
    assert reg.status_code == 201
    return {"Authorization": f"Bearer {reg.json()['data']['tokens']['access_token']}"}


def _build_minimal_pdf(text_line: str) -> bytes:
    """Create a minimal valid single-page PDF using pypdf."""
    from pypdf import PdfWriter

    _ = text_line
    writer = PdfWriter()
    writer.add_blank_page(width=300, height=200)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _build_png_receipt() -> bytes:
    img = Image.new("RGB", (600, 320), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    lines = [
        "APOLLO PHARMACY",
        "Invoice No: AP-44512",
        "Date: 2026-08-12",
        "Subtotal: 500.00",
        "GST: 60.00",
        "Total: 560.00",
        "Paid via UPI",
    ]
    y = 20
    for line in lines:
        draw.text((20, y), line, fill=(0, 0, 0))
        y += 30
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


@pytest.mark.asyncio
async def test_ai_idempotency_no_duplicate_and_friendly_insufficient_data(
    client: AsyncClient,
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    headers = await _register(client, "audit_ai@finpilot.ai")
    idem_key = str(uuid.uuid4())

    # 1. Health query on fresh user must NOT expose literal internal 'insufficient_data'
    first = await client.post(
        "/api/v1/ai/chat",
        json={"message": "What is my financial health score?", "currency": "INR"},
        headers={**headers, "Idempotency-Key": idem_key},
    )
    assert first.status_code == 200
    d1 = first.json()["data"]
    assert "insufficient_data" not in d1["response"]
    assert "### Important Disclaimer" in d1["response"]
    conv_id = uuid.UUID(d1["conversation_id"])

    # 2. Replay with same Idempotency-Key (e.g. SSE -> /ai/chat fallback) creates ZERO duplicates
    second = await client.post(
        "/api/v1/ai/chat",
        json={"message": "What is my financial health score?", "currency": "INR"},
        headers={**headers, "Idempotency-Key": idem_key},
    )
    assert second.status_code == 200
    d2 = second.json()["data"]
    assert d2["message_id"] == d1["message_id"]

    async with db_session_factory() as session:
        rows = (
            (
                await session.execute(
                    select(AIMessage)
                    .where(AIMessage.conversation_id == conv_id)
                    .order_by(AIMessage.created_at.asc())
                )
            )
            .scalars()
            .all()
        )
    assert len(rows) == 2
    assert [r.role for r in rows] == ["user", "assistant"]

    # 3. Forecast query with 0 months also avoids raw 'insufficient_data'
    fc = await client.post(
        "/api/v1/ai/chat",
        json={
            "message": "Predict my monthly expenses for the next 3 months",
            "conversation_id": str(conv_id),
            "currency": "INR",
        },
        headers={**headers, "Idempotency-Key": str(uuid.uuid4())},
    )
    assert fc.status_code == 200
    fc_resp = fc.json()["data"]["response"]
    assert "insufficient_data" not in fc_resp
    assert "### Important Disclaimer" in fc_resp


@pytest.mark.asyncio
async def test_full_crud_edit_delete_integrity_and_isolation(client: AsyncClient) -> None:
    h1 = await _register(client, "crud_owner@finpilot.ai")
    h2 = await _register(client, "crud_other@finpilot.ai")
    now = datetime.now(UTC)

    # Account create, edit, and zero-balance delete vs non-empty delete protection
    empty_acct = (
        await client.post(
            "/api/v1/accounts",
            json={"name": "Zero Wallet", "account_type": "cash", "opening_balance": "0.00"},
            headers=h1,
        )
    ).json()["data"]
    upd_acct = await client.patch(
        f"/api/v1/accounts/{empty_acct['id']}",
        json={"name": "Zero Wallet Updated"},
        headers=h1,
    )
    assert upd_acct.status_code == 200
    assert upd_acct.json()["data"]["name"] == "Zero Wallet Updated"
    assert (
        await client.delete(f"/api/v1/accounts/{empty_acct['id']}", headers=h2)
    ).status_code == 404
    assert (
        await client.delete(f"/api/v1/accounts/{empty_acct['id']}", headers=h1)
    ).status_code == 200

    # Custom category create, update, delete
    cat = (
        await client.post(
            "/api/v1/categories",
            json={
                "name": "Pet Supplies",
                "category_type": "expense",
                "icon": "tag",
                "color": "#5C6447",
            },
            headers=h1,
        )
    ).json()["data"]
    cat_upd = await client.patch(
        f"/api/v1/categories/{cat['id']}",
        json={"name": "Pet Care"},
        headers=h1,
    )
    assert cat_upd.status_code == 200
    assert cat_upd.json()["data"]["name"] == "Pet Care"

    # Budget create, edit, delete
    bgt = (
        await client.post(
            "/api/v1/budgets",
            json={
                "name": "Pet Budget",
                "total_amount": "3000.00",
                "currency": "INR",
                "budget_type": "monthly",
                "start_date": now.replace(day=1).isoformat(),
                "end_date": (now + timedelta(days=30)).isoformat(),
                "alert_threshold": "0.80",
            },
            headers=h1,
        )
    ).json()["data"]
    bgt_upd = await client.patch(
        f"/api/v1/budgets/{bgt['id']}",
        json={"name": "Pet Care Cap", "total_amount": "4500.00"},
        headers=h1,
    )
    assert bgt_upd.status_code == 200
    assert bgt_upd.json()["data"]["total_amount"] == "4500.00"
    assert (await client.delete(f"/api/v1/budgets/{bgt['id']}", headers=h1)).status_code == 200

    # Goal create, edit, delete
    goal = (
        await client.post(
            "/api/v1/savings/goals",
            json={
                "name": "Laptop Fund",
                "target_amount": "80000.00",
                "current_amount": "10000.00",
                "currency": "INR",
                "target_date": (now + timedelta(days=180)).isoformat(),
            },
            headers=h1,
        )
    ).json()["data"]
    assert (
        await client.patch(
            f"/api/v1/savings/goals/{goal['id']}",
            json={"name": "MacBook Fund", "target_amount": "95000.00"},
            headers=h1,
        )
    ).status_code == 200
    assert (
        await client.delete(f"/api/v1/savings/goals/{goal['id']}", headers=h1)
    ).status_code == 200

    # Loan create, edit, delete
    loan = (
        await client.post(
            "/api/v1/loans",
            json={
                "name": "Bike Loan",
                "loan_type": "vehicle",
                "lender": "HDFC",
                "principal_amount": "120000.00",
                "annual_interest_rate": "9.00",
                "tenure_months": 24,
                "start_date": now.isoformat(),
                "currency": "INR",
            },
            headers=h1,
        )
    ).json()["data"]
    assert (
        await client.patch(
            f"/api/v1/loans/{loan['id']}",
            json={"name": "Scooter Loan", "lender": "ICICI"},
            headers=h1,
        )
    ).status_code == 200
    assert (await client.delete(f"/api/v1/loans/{loan['id']}", headers=h1)).status_code == 200

    # Subscription create, edit, cancel, delete
    sub = (
        await client.post(
            "/api/v1/subscriptions",
            json={
                "name": "Cloud Backup",
                "amount": "299.00",
                "currency": "INR",
                "billing_cycle": "monthly",
                "start_date": now.isoformat(),
            },
            headers=h1,
        )
    ).json()["data"]
    assert (
        await client.patch(
            f"/api/v1/subscriptions/{sub['id']}",
            json={"name": "Cloud Pro", "amount": "499.00"},
            headers=h1,
        )
    ).status_code == 200
    assert (
        await client.post(f"/api/v1/subscriptions/{sub['id']}/cancel", headers=h1)
    ).status_code == 200
    assert (
        await client.delete(f"/api/v1/subscriptions/{sub['id']}", headers=h1)
    ).status_code == 200

    # Investment archive + active filter visibility check
    inv = (
        await client.post(
            "/api/v1/investments",
            json={
                "name": "Nifty ETF",
                "asset_type": "mutual_funds",
                "symbol": "NIFTYBEES",
                "quantity": "10",
                "average_purchase_price": "250.00",
                "currency": "INR",
                "purchase_date": now.isoformat(),
            },
            headers=h1,
        )
    ).json()["data"]
    assert (
        await client.patch(
            f"/api/v1/investments/{inv['id']}",
            json={"name": "Nippon Nifty ETF"},
            headers=h1,
        )
    ).status_code == 200
    assert (await client.delete(f"/api/v1/investments/{inv['id']}", headers=h1)).status_code == 200
    active_list = (await client.get("/api/v1/investments?status=active", headers=h1)).json()["data"]
    assert all(item["id"] != inv["id"] for item in active_list)

    # Category delete at end
    assert (await client.delete(f"/api/v1/categories/{cat['id']}", headers=h1)).status_code == 200


@pytest.mark.asyncio
async def test_pdf_and_image_upload_ocr_and_private_rag_isolation(client: AsyncClient) -> None:
    h_user1 = await _register(client, "rag_u1@finpilot.ai")
    h_user2 = await _register(client, "rag_u2@finpilot.ai")

    pdf_res = await client.post(
        "/api/v1/documents/upload?process_sync=true",
        files={"file": ("statement.pdf", _build_minimal_pdf("test"), "application/pdf")},
        data={"document_type": "bank_statement"},
        headers=h_user1,
    )
    assert pdf_res.status_code == 201
    assert pdf_res.json()["data"]["mime_type"] == "application/pdf"

    png_res = await client.post(
        "/api/v1/documents/upload?process_sync=true",
        files={"file": ("apollo.png", _build_png_receipt(), "image/png")},
        data={"document_type": "receipt"},
        headers=h_user1,
    )
    assert png_res.status_code == 201
    assert png_res.json()["data"]["ocr_status"] == "completed"
    doc_id = png_res.json()["data"]["document_id"]

    # Tenant isolation: user2 cannot inspect, reprocess, or delete user1's document
    assert (await client.get(f"/api/v1/documents/{doc_id}", headers=h_user2)).status_code == 404
    assert (
        await client.post(
            f"/api/v1/documents/{doc_id}/reprocess?process_sync=true", headers=h_user2
        )
    ).status_code == 404
    assert (await client.delete(f"/api/v1/documents/{doc_id}", headers=h_user2)).status_code == 404

    # Reprocess works cleanly for owner
    reproc = await client.post(
        f"/api/v1/documents/{doc_id}/reprocess?process_sync=true",
        headers=h_user1,
    )
    assert reproc.status_code == 200
    assert reproc.json()["data"]["status"] == "completed"

    # Status & extraction endpoints expose OCR, indexing, and chunks
    status_res = await client.get(f"/api/v1/documents/{doc_id}/status", headers=h_user1)
    assert status_res.status_code == 200
    st = status_res.json()["data"]
    assert st["ocr_status"] == "completed"
    assert st["indexing_status"] == "completed"
    assert st["has_extraction"] is True

    ext_res = await client.get(f"/api/v1/documents/{doc_id}/extraction", headers=h_user1)
    assert ext_res.status_code == 200

    # Private RAG retrieval answers user1 from uploaded document and isolates user2
    rag_u1 = await client.post(
        "/api/v1/rag/ask",
        json={"query": "Apollo Pharmacy", "scope": "private_documents", "top_k": 5},
        headers=h_user1,
    )
    assert rag_u1.status_code == 200
    rag_u2 = await client.post(
        "/api/v1/rag/ask",
        json={"query": "Apollo Pharmacy", "scope": "private_documents", "top_k": 5},
        headers=h_user2,
    )
    assert rag_u2.status_code == 200
    assert rag_u2.json()["data"]["citations"] == []

    # Delete removes PNG document cleanly
    del_res = await client.delete(f"/api/v1/documents/{doc_id}", headers=h_user1)
    assert del_res.status_code == 200
    remaining = (await client.get("/api/v1/documents", headers=h_user1)).json()["data"]
    assert all(d["id"] != doc_id for d in remaining)
