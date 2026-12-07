"""Unit, OCR accuracy, security parser, and RAG evaluation benchmark tests (Milestone 7)."""

import io
import math
import time
import zipfile
from decimal import Decimal
from uuid import uuid4

import pytest
from docx import Document as DocxDocument
from PIL import Image, ImageDraw
from pypdf import PdfWriter
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.rag.embeddings.base import cosine_similarity
from app.modules.rag.embeddings.providers import DeterministicSemanticEmbeddingProvider
from app.modules.rag.exceptions import DocumentValidationError
from app.modules.rag.ingestion.chunker import chunk_document_hierarchical
from app.modules.rag.ingestion.extractors.document_extractor import extract_document_content
from app.modules.rag.ingestion.extractors.financial_extractor import (
    extract_structured_financial_fields,
)
from app.modules.rag.ingestion.ocr.preprocessor import preprocess_image_for_ocr
from app.modules.rag.ingestion.ocr.rapidocr_provider import RapidOCROCRProvider
from app.modules.rag.ingestion_service import DocumentIngestionService
from app.modules.rag.retrieval.compressor import build_validated_citations, validate_citations
from app.modules.rag.retrieval.hyde import generate_hypothetical_passage
from app.modules.rag.retrieval.query_rewriter import rewrite_query_for_rag
from app.modules.rag.retrieval.reranker import RetrievalCandidate
from app.modules.rag.schemas import RAGAskRequest, RAGSearchRequest
from app.modules.rag.service import RAGService
from app.modules.rag.validation import validate_uploaded_document


def _make_receipt_png_bytes(lines: list[str]) -> bytes:
    img = Image.new("RGB", (680, 420), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    y = 24
    for ln in lines:
        draw.text((28, y), ln, fill=(0, 0, 0))
        y += 32
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _make_minimal_pdf_bytes() -> bytes:
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _make_docx_bytes() -> bytes:
    doc = DocxDocument()
    doc.add_heading("Monthly Utility Summary", level=1)
    doc.add_paragraph("Provider: BESCOM Electricity Board\nInvoice No: ELEC-2026-918")
    table = doc.add_table(rows=2, cols=3)
    table.cell(0, 0).text = "Item"
    table.cell(0, 1).text = "Units"
    table.cell(0, 2).text = "Amount"
    table.cell(1, 0).text = "Energy Charge"
    table.cell(1, 1).text = "240"
    table.cell(1, 2).text = "1850.00"
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def test_upload_validation_blocks_magic_mismatch_zip_bombs_and_null_bytes() -> None:
    # Valid PNG passes
    png_bytes = _make_receipt_png_bytes(["Receipt #1", "Total: 100.00"])
    v_png = validate_uploaded_document(
        filename="../../receipt.png",
        content_type="image/png",
        content=png_bytes,
        max_bytes=5_000_000,
        max_pdf_pages=50,
    )
    assert v_png.safe_original_name == "receipt.png"
    assert v_png.canonical_mime_type == "image/png"

    # Spoofed JPG magic signature fails
    with pytest.raises(DocumentValidationError):
        validate_uploaded_document(
            filename="fake.jpg",
            content_type="image/jpeg",
            content=b"NOT_A_JPEG_FILE",
            max_bytes=5_000_000,
            max_pdf_pages=50,
        )

    # Unsupported executable blocked
    with pytest.raises(DocumentValidationError):
        validate_uploaded_document(
            filename="payload.exe",
            content_type="application/octet-stream",
            content=b"MZ\x90\x00",
            max_bytes=5_000_000,
            max_pdf_pages=50,
        )

    # Path traversal inside DOCX ZIP container blocked
    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, "w") as zf:
        zf.writestr("../../evil.txt", "bad")
        zf.writestr("word/document.xml", "<w:document/>")
    with pytest.raises(DocumentValidationError):
        validate_uploaded_document(
            filename="bad.docx",
            content_type=None,
            content=zip_buf.getvalue(),
            max_bytes=5_000_000,
            max_pdf_pages=50,
        )

    # Null bytes in CSV blocked
    with pytest.raises(DocumentValidationError):
        validate_uploaded_document(
            filename="stmt.csv",
            content_type="text/csv",
            content=b"date,amount\x00\n2026-01-01,100",
            max_bytes=5_000_000,
            max_pdf_pages=50,
        )


@pytest.mark.asyncio
async def test_image_preprocess_rapidocr_docx_and_reconciliation_warnings() -> None:
    png_bytes = _make_receipt_png_bytes(
        [
            "FRESH MART SUPERMARKET",
            "Invoice No: INV-4402",
            "Date: 14/05/2026",
            "Organic Apples 1 x 200.00 200.00",
            "Subtotal: 500.00",
            "GST @5%: 25.00",
            "Total: 525.00",
        ]
    )
    pre = preprocess_image_for_ocr(png_bytes)
    assert pre.width == 1360 and pre.height == 840 and pre.was_resized is True

    ocr = RapidOCROCRProvider()
    extracted_img = await extract_document_content(
        content=png_bytes,
        file_extension=".png",
        mime_type="image/png",
        ocr_provider=ocr,
    )
    assert extracted_img.ocr_used is True
    assert len(extracted_img.raw_text) > 10

    # DOCX table & heading preservation
    docx_bytes = _make_docx_bytes()
    extracted_docx = await extract_document_content(
        content=docx_bytes,
        file_extension=".docx",
        mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ocr_provider=ocr,
    )
    assert "## Monthly Utility Summary" in extracted_docx.raw_text
    assert "| Energy Charge | 240 | 1850.00 |" in extracted_docx.raw_text

    # Minimal valid PDF handled gracefully with warning instead of crash
    pdf_bytes = _make_minimal_pdf_bytes()
    extracted_pdf = await extract_document_content(
        content=pdf_bytes,
        file_extension=".pdf",
        mime_type="application/pdf",
        ocr_provider=ocr,
    )
    assert extracted_pdf.page_count == 1
    assert extracted_pdf.warnings

    # Financial structured extractor + arithmetic reconciliation warning on mismatched total
    clean_receipt_text = (
        "BLUE TOKAI COFFEE\n"
        "Receipt No: BTC-1089\n"
        "Date: 2026-06-15\n"
        "Cold Brew Coffee 250.00\n"
        "Butter Croissant 180.00\n"
        "Subtotal: 430.00\n"
        "GST 18%: 77.40\n"
        "Total: 600.00\n"
        "Paid via UPI\n"
    )
    structured = extract_structured_financial_fields(
        sanitized_text=clean_receipt_text,
        filename_hint="coffee_receipt.jpg",
        base_ocr_confidence=0.92,
    )
    assert structured.document_type == "receipt"
    assert structured.merchant_name == "BLUE TOKAI COFFEE"
    assert structured.subtotal_amount == Decimal("430.00")
    assert structured.tax_amount == Decimal("77.40")
    assert structured.total_amount == Decimal("600.00")
    assert structured.payment_method == "UPI"
    assert len(structured.line_items) == 2
    assert any("Arithmetic mismatch" in w for w in structured.reconciliation_warnings)


def test_hierarchical_chunker_rewriter_hyde_and_citation_validation() -> None:
    text = (
        "# Tax Deductions\n\n"
        "Section 80C allows INR 1,50,000 across ELSS, PPF, and EPF. "
        * 12
        + "\n\n## Table Summary\n| Plan | Limit |\n| --- | --- |\n| 80C | 150000 |\n| 80D | 25000 |"
    )
    parents, children = chunk_document_hierarchical(
        text=text, page_number=1, parent_max_chars=500, child_max_chars=180, child_overlap_chars=30
    )
    assert len(parents) >= 2
    assert len(children) >= len(parents)
    assert all(c.parent_index is not None for c in children)

    plan = rewrite_query_for_rag(
        query="What is the limit for it under 80C?",
        conversation_history=[
            {"role": "user", "content": "Tell me about ELSS mutual fund lock-in"}
        ],
    )
    assert plan.was_followup_resolved is True
    assert len(plan.sub_queries) >= 2

    cand = RetrievalCandidate(
        chunk_id=uuid4(),
        parent_chunk_id=uuid4(),
        corpus="shared_knowledge",
        document_id=uuid4(),
        document_title="Income Tax Guide",
        source_authority="CBDT",
        section_title="80C",
        page_number=1,
        version="2025-26.1",
        effective_from=None,
        content="Section 80C deduction limit is INR 1,50,000 per financial year.",
        rerank_score=0.89,
    )
    cits = build_validated_citations(candidates=[cand], query="Section 80C limit")
    assert len(cits) == 1
    # Only referenced real citation survives validation; [99] cannot inject fake source
    validated = validate_citations(
        response_text="The limit is INR 1,50,000 [1] (see unverified [99]).",
        retrieved_citations=cits,
    )
    assert [c.citation_id for c in validated] == ["[1]"]


@pytest.mark.asyncio
async def test_semantic_embedding_and_hyde_non_evidentiary() -> None:
    emb = DeterministicSemanticEmbeddingProvider(dimensions=768)
    v_query = await emb.embed_query("Section 80C ELSS tax deduction limit")
    v_match = await emb.embed_query(
        "Old tax regime Section 80C allows ELSS and PPF deduction up to 150000"
    )
    v_other = await emb.embed_query("Electricity meter reading kWh consumption billing tariff")
    assert len(v_query) == 768
    assert cosine_similarity(v_query, v_match) > cosine_similarity(v_query, v_other)

    hyde = await generate_hypothetical_passage(query="LTCG tax rate on equity mutual funds")
    assert hyde.is_evidentiary is False


@pytest.mark.asyncio
async def test_rag_evaluation_benchmark_recall_precision_mrr_ndcg(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Measure Recall@5, Precision@3, MRR, and NDCG@5 on India-first financial RAG benchmark."""
    benchmark_cases = [
        ("What is the Section 80C deduction limit for ELSS and PPF?", "Tax Regimes"),
        ("What is the LTCG exemption limit and tax rate on equity mutual funds?", "Capital Gains"),
        ("What happens if I only pay credit card Minimum Amount Due?", "RBI Master Direction"),
        (
            "Difference between Direct and Regular mutual fund Total Expense Ratio",
            "SEBI Mutual Fund",
        ),
        ("Should I pay off high APR debt first using Debt Avalanche?", "Personal Finance Playbook"),
    ]

    async with db_session_factory() as session:
        ingest_svc = DocumentIngestionService(session=session)
        await ingest_svc.ensure_seed_knowledge_loaded()
        rag_svc = RAGService(session=session)

        recall_hits = 0
        mrr_sum = 0.0
        ndcg_sum = 0.0
        prec3_sum = 0.0
        latencies_ms: list[float] = []

        for q, expected_title_substr in benchmark_cases:
            t0 = time.perf_counter()
            res = await rag_svc.search(
                user_id=None,
                request=RAGSearchRequest(query=q, scope="shared_knowledge", top_k=5),
            )
            latencies_ms.append((time.perf_counter() - t0) * 1000.0)
            titles = [r.document_title for r in res.results]
            rel = [1 if expected_title_substr.lower() in t.lower() else 0 for t in titles]

            if any(rel[:5]):
                recall_hits += 1
            prec3_sum += sum(rel[:3]) / 3.0
            first_hit = next((i + 1 for i, r in enumerate(rel) if r == 1), None)
            if first_hit is not None:
                mrr_sum += 1.0 / first_hit
            dcg = sum((r / math.log2(i + 2)) for i, r in enumerate(rel[:5]))
            ndcg_sum += dcg  # single target doc ideal DCG = 1.0

        recall_at_5 = recall_hits / len(benchmark_cases)
        mrr = mrr_sum / len(benchmark_cases)
        ndcg_at_5 = ndcg_sum / len(benchmark_cases)
        precision_at_3 = prec3_sum / len(benchmark_cases)
        avg_latency = sum(latencies_ms) / len(latencies_ms)

        assert recall_at_5 >= 0.80
        assert mrr >= 0.70
        assert ndcg_at_5 >= 0.65
        assert precision_at_3 >= 0.30
        assert avg_latency < 1000.0

        # Out-of-scope query triggers Self-RAG insufficient_evidence=True cleanly
        gap_res = await rag_svc.ask(
            user_id=None,
            request=RAGAskRequest(
                query="Cryptocurrency mining electricity subsidy in Antarctica 1995",
                scope="shared_knowledge",
                top_k=4,
            ),
        )
        assert gap_res.insufficient_evidence is True
        assert gap_res.citations == []
