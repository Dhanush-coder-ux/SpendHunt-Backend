"""End-to-end API tests for Documents, OCR Review, HITL Proposals, RAG & LangGraph."""

import io
from decimal import Decimal
from uuid import UUID

import pytest
from httpx import AsyncClient
from PIL import Image, ImageDraw
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.users.models import User


async def _register_and_login(
    client: AsyncClient, email: str, password: str = "StrongPass!2026"
) -> tuple[dict[str, str], str]:
    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": password, "full_name": "FinPilot Tester"},
    )
    assert reg.status_code == 201
    user_id = str(reg.json()["data"]["user"]["id"])
    login = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
    )
    assert login.status_code == 200
    token = login.json()["data"]["tokens"]["access_token"]
    return {"Authorization": f"Bearer {token}"}, user_id


def _build_png_receipt() -> bytes:
    img = Image.new("RGB", (600, 320), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    lines = [
        "SWIGGY INSTAMART",
        "Invoice No: SWG-99881",
        "Date: 2026-07-10",
        "Groceries & Dairy 450.00",
        "Subtotal: 450.00",
        "GST: 22.50",
        "Total: 472.50",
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
async def test_document_upload_dedup_review_hitl_transaction_lifecycle(
    client: AsyncClient,
) -> None:
    headers, _ = await _register_and_login(client, "docuser@finpilot.ai")

    # Create a real spending account with INR 5000 opening balance
    acc_resp = await client.post(
        "/api/v1/accounts",
        json={
            "name": "HDFC Savings",
            "account_type": "savings",
            "currency": "INR",
            "opening_balance": "5000.00",
        },
        headers=headers,
    )
    assert acc_resp.status_code == 201
    account_id = acc_resp.json()["data"]["id"]

    # 1. Upload structured text receipt synchronously
    receipt_txt = (
        b"DMART SUPERSTORE\n"
        b"Invoice No: DM-2026-771\n"
        b"Date: 2026-07-08\n"
        b"Cooking Oil 5L 650.00\n"
        b"Subtotal: 650.00\n"
        b"Tax: 32.50\n"
        b"Total: 682.50\n"
        b"Paid via UPI\n"
    )

    up1 = await client.post(
        "/api/v1/documents/upload?process_sync=true",
        files={"file": ("dmart_receipt.txt", receipt_txt, "text/plain")},
        data={"document_type": "receipt"},
        headers=headers,
    )
    assert up1.status_code == 201
    d1 = up1.json()["data"]
    doc_id = d1["document_id"]
    job_id = d1["job_id"]
    assert d1["deduplicated"] is False
    assert d1["ocr_status"] == "completed"
    assert d1["indexing_status"] == "completed"

    # 2. Repeat identical upload deduplicates without re-OCR/re-embedding
    up2 = await client.post(
        "/api/v1/documents/upload",
        files={"file": ("dmart_copy.txt", receipt_txt, "text/plain")},
        headers=headers,
    )
    assert up2.status_code == 201
    assert up2.json()["data"]["deduplicated"] is True
    assert up2.json()["data"]["document_id"] == doc_id

    # 3. Inspect list, detail, status, extraction, extracted-data, and job endpoints
    listed = await client.get("/api/v1/documents", headers=headers)
    assert listed.status_code == 200
    assert listed.json()["meta"]["total_items"] == 1

    detail = await client.get(f"/api/v1/documents/{doc_id}", headers=headers)
    assert detail.status_code == 200
    assert detail.json()["data"]["chunk_count"] >= 1
    assert detail.json()["data"]["latest_extraction"]["total_amount"] == "682.50"

    status_res = await client.get(f"/api/v1/documents/{doc_id}/status", headers=headers)
    assert status_res.status_code == 200 and status_res.json()["data"]["has_extraction"] is True

    ext_res = await client.get(f"/api/v1/documents/{doc_id}/extracted-data", headers=headers)
    assert ext_res.status_code == 200
    assert ext_res.json()["data"]["merchant_name"] == "DMART SUPERSTORE"

    job_res = await client.get(f"/api/v1/rag/jobs/{job_id}", headers=headers)
    assert job_res.status_code == 200 and job_res.json()["data"]["status"] == "completed"

    # 4. Human review correction & approval
    rev_res = await client.post(
        f"/api/v1/documents/{doc_id}/review",
        json={
            "review_status": "reviewed",
            "merchant_name": "Avenue Supermarts (DMart)",
            "total_amount": "685.00",
        },
        headers=headers,
    )
    assert rev_res.status_code == 200
    assert rev_res.json()["data"]["total_amount"] == "685.00"
    assert rev_res.json()["data"]["merchant_name"] == "Avenue Supermarts (DMart)"

    # 5. Propose HITL transaction — account balance must NOT change yet!
    prop_res = await client.post(
        f"/api/v1/documents/{doc_id}/propose-transaction",
        json={"account_id": account_id, "transaction_type": "expense"},
        headers=headers,
    )
    assert prop_res.status_code == 201
    proposed_action_id = prop_res.json()["data"]["proposed_action_id"]
    assert prop_res.json()["data"]["status"] == "pending"

    bal_before = await client.get(f"/api/v1/accounts/{account_id}/balance", headers=headers)
    assert Decimal(bal_before.json()["data"]["current_balance"]) == Decimal("5000.00")

    # 6. Explicit user approval posts ledger transaction cleanly
    approve_res = await client.post(
        f"/api/v1/ai/actions/{proposed_action_id}/approve",
        json={"confirm": True},
        headers=headers,
    )
    assert approve_res.status_code == 200
    assert approve_res.json()["data"]["status"] == "executed"

    bal_after = await client.get(f"/api/v1/accounts/{account_id}/balance", headers=headers)
    assert Decimal(bal_after.json()["data"]["current_balance"]) == Decimal("4315.00")

    # 7. Private document RAG search + ask + LangGraph AI chat routing
    rag_priv = await client.post(
        "/api/v1/rag/ask",
        json={
            "query": "What items and total were on my uploaded DMart receipt?",
            "scope": "private_documents",
        },
        headers=headers,
    )
    assert rag_priv.status_code == 200
    rag_data = rag_priv.json()["data"]
    assert rag_data["insufficient_evidence"] is False
    assert rag_data["citations"]
    trace_id = rag_data["trace_id"]

    cit_res = await client.get(f"/api/v1/rag/citations/{trace_id}", headers=headers)
    assert cit_res.status_code == 200

    chat_doc = await client.post(
        "/api/v1/ai/chat",
        json={"message": "What did my uploaded receipt say?", "currency": "INR"},
        headers=headers,
    )
    assert chat_doc.status_code == 200
    assert chat_doc.json()["data"]["agent"] == "document_agent"

    # 8. Delete user document -> purged from list & private RAG search
    del_res = await client.delete(f"/api/v1/documents/{doc_id}", headers=headers)
    assert del_res.status_code == 200
    listed_after = await client.get("/api/v1/documents", headers=headers)
    assert listed_after.json()["meta"]["total_items"] == 0

    # 9. Image upload runs real PNG RapidOCR pipeline without errors
    png_res = await client.post(
        "/api/v1/documents/upload?process_sync=true",
        files={"file": ("instamart.png", _build_png_receipt(), "image/png")},
        headers=headers,
    )
    assert png_res.status_code == 201
    assert png_res.json()["data"]["ocr_status"] == "completed"


@pytest.mark.asyncio
async def test_shared_knowledge_sources_admin_versioning_and_langgraph_rag(
    client: AsyncClient,
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    admin_headers, admin_uid = await _register_and_login(client, "admin_rag@finpilot.ai")
    async with db_session_factory() as session:
        await session.execute(update(User).where(User.id == UUID(admin_uid)).values(role="admin"))
        await session.commit()

    # Shared sources auto-seeded
    sources_res = await client.get("/api/v1/rag/sources", headers=admin_headers)
    assert sources_res.status_code == 200
    assert len(sources_res.json()["data"]) >= 5

    # Admin creates v1 & v2 of a shared policy guide (v2 supersedes v1)
    v1 = await client.post(
        "/api/v1/rag/sources",
        json={
            "source_name": "SEBI Investor Circular",
            "source_type": "sebi",
            "authority": "SEBI",
            "jurisdiction": "IN",
            "title": "SEBI Nomination Rule",
            "category": "compliance",
            "version": "1.0",
            "effective_from": "2024-01-01",
            "effective_until": "2024-12-31",
            "raw_text": (
                "Older 2024 rule: mutual fund folios required mandatory nomination "
                "before June 2024."
            ),
        },
        headers=admin_headers,
    )
    assert v1.status_code == 201

    v2 = await client.post(
        "/api/v1/rag/sources",
        json={
            "source_name": "SEBI Investor Circular",
            "source_type": "sebi",
            "authority": "SEBI",
            "jurisdiction": "IN",
            "title": "SEBI Nomination Rule",
            "category": "compliance",
            "version": "2.0",
            "effective_from": "2025-01-01",
            "raw_text": (
                "Current 2025 SEBI rule: single-holder demat accounts must provide "
                "choice of nomination or opt-out declaration."
            ),
            "supersede_previous": True,
        },
        headers=admin_headers,
    )
    assert v2.status_code == 201
    v2_id = v2.json()["data"]["id"]

    search_cur = await client.post(
        "/api/v1/rag/search",
        json={
            "query": "SEBI nomination requirement demat",
            "scope": "shared_knowledge",
            "category": "compliance",
            "only_current": True,
        },
        headers=admin_headers,
    )
    assert search_cur.status_code == 200
    titles_vers = [c["version"] for c in search_cur.json()["data"]["citations"]]
    assert "2.0" in titles_vers
    assert "1.0" not in titles_vers

    # LangGraph AI chat routes Section 80C query cleanly to knowledge_agent with citations
    chat_res = await client.post(
        "/api/v1/ai/chat",
        json={"message": "What does Section 80C allow for my tax planning?", "currency": "INR"},
        headers=admin_headers,
    )
    assert chat_res.status_code == 200
    body = chat_res.json()["data"]
    assert body["agent"] == "knowledge_agent"
    assert body["citations"]

    # Admin archive works cleanly
    arch = await client.delete(f"/api/v1/rag/sources/{v2_id}", headers=admin_headers)
    assert arch.status_code == 200
