"""Multi-format document text & layout extractor with PDF classification (native/scanned/mixed)."""

import asyncio
import csv
import io
import re
from dataclasses import dataclass, field
from typing import Literal

from docx import Document as DocxDocument
from pypdf import PdfReader

from app.modules.ai_agents.security import sanitize_untrusted_text
from app.modules.rag.ingestion.ocr.base import OCRPageResult, OCRProvider

PDFPageClass = Literal["text_based", "scanned", "mixed"]


@dataclass(frozen=True, slots=True)
class ExtractedPage:
    """Single page or logical section extracted from a document."""

    page_number: int
    raw_text: str
    sanitized_text: str
    confidence: float
    ocr_used: bool
    page_classification: str = "text_based"


@dataclass(frozen=True, slots=True)
class ExtractedDocumentContent:
    """Normalized extracted document text, pages, language, and warnings."""

    raw_text: str
    sanitized_text: str
    pages: list[ExtractedPage]
    page_count: int
    language: str
    ocr_used: bool
    average_confidence: float
    provider_name: str
    model_name: str
    pdf_classification: str | None = None
    warnings: list[str] = field(default_factory=list)


def detect_language(text: str) -> str:
    """Lightweight language detector supporting English, Hindi (Devanagari), and mixed text."""
    if not text:
        return "en"
    devanagari = len(re.findall(r"[\u0900-\u097F]", text))
    latin = len(re.findall(r"[A-Za-z]", text))
    if devanagari > 15 and latin > 15:
        return "hi-en"
    if devanagari > latin:
        return "hi"
    return "en"


def sanitize_document_text(text: str) -> str:
    """Neutralize prompt-injection directives inside OCR/document text line-by-line cleanly."""
    cleaned_lines: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            cleaned_lines.append("")
            continue
        cleaned_lines.append(sanitize_untrusted_text(stripped, max_len=1600))
    return "\n".join(cleaned_lines).strip()


def _extract_docx_sync(content: bytes) -> str:
    doc = DocxDocument(io.BytesIO(content))
    parts: list[str] = []
    for para in doc.paragraphs:
        txt = para.text.strip()
        if not txt:
            continue
        style_name = (para.style.name or "").lower() if para.style else ""
        if "heading" in style_name:
            parts.append(f"## {txt}")
        else:
            parts.append(txt)

    for table in doc.tables:
        rows_md: list[str] = []
        for idx, row in enumerate(table.rows):
            cells = [cell.text.strip().replace("\n", " ") for cell in row.cells]
            rows_md.append("| " + " | ".join(cells) + " |")
            if idx == 0 and cells:
                rows_md.append("| " + " | ".join(["---"] * len(cells)) + " |")
        if rows_md:
            parts.append("\n".join(rows_md))

    return "\n\n".join(parts).strip()


def _extract_csv_text(text: str) -> str:
    reader = csv.reader(io.StringIO(text))
    rows = [row for row in reader if any(cell.strip() for cell in row)]
    if not rows:
        return ""
    headers = rows[0]
    lines: list[str] = ["| " + " | ".join(headers) + " |"]
    lines.append("| " + " | ".join(["---"] * len(headers)) + " |")
    for row in rows[1:]:
        padded = row + [""] * max(0, len(headers) - len(row))
        lines.append("| " + " | ".join(c.strip() for c in padded[: len(headers)]) + " |")
    return "\n".join(lines)


def _extract_pdf_page_images(page: object) -> list[bytes]:
    images_bytes: list[bytes] = []
    images = getattr(page, "images", None)
    if not images:
        return images_bytes
    for img_file in images[:6]:
        data = getattr(img_file, "data", None)
        if isinstance(data, (bytes, bytearray)) and data:
            images_bytes.append(bytes(data))
    return images_bytes


def _normalize_layout_text(layout_text: str) -> str:
    """Preserve column separation cleanly with double spaces while dropping huge blank padding."""
    out_lines: list[str] = []
    blank_streak = 0
    for raw_line in layout_text.splitlines():
        trimmed = raw_line.rstrip()
        if not trimmed.strip():
            blank_streak += 1
            if blank_streak <= 1 and out_lines:
                out_lines.append("")
            continue
        blank_streak = 0
        # Preserve multi-space column gaps as clean '  ' separators without leading margin padding.
        normalized = re.sub(r"\s{3,}", "  ", trimmed.lstrip())
        out_lines.append(normalized)
    return "\n".join(out_lines).strip()


def _extract_native_pdf_page_text(page: object) -> str:
    """Extract PDF page text using layout mode when available, preserving tables & columns."""
    layout_text = ""
    try:
        layout_raw = page.extract_text(extraction_mode="layout")  # type: ignore[attr-defined]
        if isinstance(layout_raw, str):
            layout_text = _normalize_layout_text(layout_raw)
    except Exception:
        layout_text = ""

    plain_text = ""
    try:
        plain_raw = page.extract_text()  # type: ignore[attr-defined]
        if isinstance(plain_raw, str):
            plain_text = plain_raw.strip()
    except Exception:
        plain_text = ""

    if layout_text and len(re.findall(r"[A-Za-z0-9]", layout_text)) >= max(
        1, int(len(re.findall(r"[A-Za-z0-9]", plain_text)) * 0.85)
    ):
        return layout_text
    return plain_text or layout_text


def _classify_pdf_page(native_text: str, image_count: int) -> tuple[PDFPageClass, float]:
    """Classify a PDF page as text_based, scanned, or mixed beyond raw character count."""
    stripped = native_text.strip()
    non_ws = re.sub(r"\s+", "", stripped)
    alnum_chars = len(re.findall(r"[A-Za-z0-9]", stripped))
    words = re.findall(r"[A-Za-z0-9]{2,}", stripped)
    alnum_ratio = (alnum_chars / len(non_ws)) if non_ws else 0.0

    # Assess native text quality using meaningful word count & alphanumeric density.
    meaningful_native = len(words) >= 5 and alnum_ratio >= 0.40 and len(stripped) >= 24

    if not meaningful_native and image_count > 0:
        return "scanned", 0.30
    if meaningful_native and image_count > 0:
        # Digital PDFs with minor logos (> 200 chars & high word count) rarely need OCR,
        # whereas sparse text alongside images may contain scanned tables/stamps.
        if len(words) >= 35 and len(stripped) >= 200:
            return "text_based", 0.97
        return "mixed", 0.85
    if meaningful_native:
        return "text_based", 0.97
    return ("scanned" if not non_ws else "text_based"), (0.20 if not non_ws else 0.65)


def _deduplicate_ocr_against_native(native_text: str, ocr_texts: list[str]) -> str:
    """Combine native PDF text and unique OCR lines from embedded images without duplication."""
    seen = {
        re.sub(r"\s+", " ", ln.strip().lower()) for ln in native_text.splitlines() if ln.strip()
    }
    extra_lines: list[str] = []
    for block in ocr_texts:
        for ln in block.splitlines():
            clean = ln.strip()
            norm = re.sub(r"\s+", " ", clean.lower())
            if not clean or norm in seen:
                continue
            seen.add(norm)
            extra_lines.append(clean)
    if not extra_lines:
        return native_text.strip()
    if not native_text.strip():
        return "\n".join(extra_lines).strip()
    return f"{native_text.strip()}\n" + "\n".join(extra_lines)


async def extract_document_content(
    *,
    content: bytes,
    file_extension: str,
    mime_type: str,
    ocr_provider: OCRProvider,
) -> ExtractedDocumentContent:
    """Extract normalized text & page layout across images, PDF, DOCX, TXT, and CSV."""
    ext = file_extension.lower()
    warnings: list[str] = []
    pages: list[ExtractedPage] = []
    ocr_used = False
    provider_used = "native_parser"
    model_used = ext.lstrip(".")
    pdf_class: str | None = None

    if ext in {".jpg", ".jpeg", ".png", ".webp", ".heic"}:
        ocr_used = True
        ocr_res: OCRPageResult = await ocr_provider.extract_text_from_image(
            image_bytes=content,
            mime_type=mime_type,
            page_number=1,
        )
        warnings.extend(ocr_res.warnings)
        raw = ocr_res.text
        pages.append(
            ExtractedPage(
                page_number=1,
                raw_text=raw,
                sanitized_text=sanitize_document_text(raw),
                confidence=ocr_res.confidence,
                ocr_used=True,
                page_classification="scanned_image",
            )
        )
        provider_used = ocr_res.provider
        model_used = ocr_provider.model_name

    elif ext == ".pdf":
        reader = await asyncio.to_thread(PdfReader, io.BytesIO(content))
        page_classes: set[str] = set()
        for idx, page in enumerate(reader.pages, start=1):
            native_text = await asyncio.to_thread(_extract_native_pdf_page_text, page)
            img_blobs = await asyncio.to_thread(_extract_pdf_page_images, page)
            page_kind, page_conf = _classify_pdf_page(native_text, len(img_blobs))
            page_classes.add(page_kind)
            page_ocr = False
            final_text = native_text

            if page_kind in ("scanned", "mixed") and img_blobs:
                ocr_chunks: list[str] = []
                confs: list[float] = []
                for blob in img_blobs:
                    res = await ocr_provider.extract_text_from_image(
                        image_bytes=blob, mime_type="image/png", page_number=idx
                    )
                    if res.text.strip():
                        ocr_chunks.append(res.text.strip())
                        confs.append(res.confidence)
                    warnings.extend(res.warnings)
                if ocr_chunks:
                    ocr_used = True
                    page_ocr = True
                    final_text = (
                        "\n".join(ocr_chunks)
                        if page_kind == "scanned"
                        else _deduplicate_ocr_against_native(native_text, ocr_chunks)
                    )
                    avg_ocr_conf = sum(confs) / len(confs)
                    page_conf = (
                        avg_ocr_conf if page_kind == "scanned" else max(page_conf, avg_ocr_conf)
                    )
                    provider_used = (
                        ocr_provider.provider_name if page_kind == "scanned" else "hybrid_pdf_ocr"
                    )
                    model_used = ocr_provider.model_name

            pages.append(
                ExtractedPage(
                    page_number=idx,
                    raw_text=final_text.strip(),
                    sanitized_text=sanitize_document_text(final_text),
                    confidence=round(page_conf, 4),
                    ocr_used=page_ocr,
                    page_classification=page_kind,
                )
            )
        if page_classes == {"text_based"}:
            pdf_class = "text_based"
        elif page_classes == {"scanned"}:
            pdf_class = "scanned"
        elif page_classes:
            pdf_class = "mixed"
        if not any(p.raw_text.strip() for p in pages):
            warnings.append("PDF contained no extractable text or OCR-readable embedded images.")

    elif ext == ".docx":
        raw = await asyncio.to_thread(_extract_docx_sync, content)
        pages.append(
            ExtractedPage(
                page_number=1,
                raw_text=raw,
                sanitized_text=sanitize_document_text(raw),
                confidence=0.98 if raw else 0.0,
                ocr_used=False,
                page_classification="native_docx",
            )
        )

    elif ext == ".csv":
        decoded = content.decode("utf-8", errors="replace")
        raw = _extract_csv_text(decoded)
        pages.append(
            ExtractedPage(
                page_number=1,
                raw_text=raw,
                sanitized_text=sanitize_document_text(raw),
                confidence=0.99 if raw else 0.0,
                ocr_used=False,
                page_classification="native_csv",
            )
        )

    else:  # .txt
        raw = content.decode("utf-8", errors="replace").strip()
        pages.append(
            ExtractedPage(
                page_number=1,
                raw_text=raw,
                sanitized_text=sanitize_document_text(raw),
                confidence=0.99 if raw else 0.0,
                ocr_used=False,
                page_classification="native_txt",
            )
        )

    full_raw = "\n\n".join(p.raw_text for p in pages if p.raw_text).strip()
    full_sanitized = "\n\n".join(p.sanitized_text for p in pages if p.sanitized_text).strip()
    avg_conf = round(sum(p.confidence for p in pages) / len(pages), 4) if pages else 0.0
    return ExtractedDocumentContent(
        raw_text=full_raw,
        sanitized_text=full_sanitized,
        pages=pages,
        page_count=max(len(pages), 1),
        language=detect_language(full_raw),
        ocr_used=ocr_used,
        average_confidence=avg_conf,
        provider_name=provider_used,
        model_name=model_used,
        pdf_classification=pdf_class,
        warnings=list(dict.fromkeys(warnings)),
    )
