"""Strict upload validation: extensions, magic signatures, archive-bomb & PDF guards."""

import hashlib
import io
import os
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path

from pypdf import PdfReader

from app.modules.rag.exceptions import DocumentValidationError

SUPPORTED_DOCUMENT_EXTENSIONS: frozenset[str] = frozenset(
    {".jpg", ".jpeg", ".png", ".webp", ".heic", ".pdf", ".docx", ".txt", ".csv"}
)

EXTENSION_TO_MIME: dict[str, frozenset[str]] = {
    ".jpg": frozenset({"image/jpeg", "image/jpg"}),
    ".jpeg": frozenset({"image/jpeg", "image/jpg"}),
    ".png": frozenset({"image/png"}),
    ".webp": frozenset({"image/webp"}),
    ".heic": frozenset({"image/heic", "image/heif"}),
    ".pdf": frozenset({"application/pdf"}),
    ".docx": frozenset({"application/vnd.openxmlformats-officedocument.wordprocessingml.document"}),
    ".txt": frozenset({"text/plain"}),
    ".csv": frozenset({"text/csv", "application/csv", "text/plain"}),
}

_CANONICAL_MIME: dict[str, str] = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".heic": "image/heic",
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".txt": "text/plain",
    ".csv": "text/csv",
}

_MAX_DOCX_ARCHIVE_ENTRIES = 250
_MAX_DOCX_UNCOMPRESSED_BYTES = 50 * 1024 * 1024
_MAX_COMPRESSION_RATIO = 100.0
_HEIC_BRANDS = (b"heic", b"heix", b"hevc", b"mif1", b"msf1")


@dataclass(frozen=True, slots=True)
class ValidatedUpload:
    """Verified upload payload metadata after security and integrity inspection."""

    safe_original_name: str
    extension: str
    canonical_mime_type: str
    sha256_hash: str
    size_bytes: int
    page_count: int


def sanitize_display_filename(filename: str) -> str:
    """Normalize client filename for display metadata while stripping path components."""
    base = Path(os.path.basename(filename or "document")).name
    cleaned = re.sub(r"[^A-Za-z0-9._\-\s]", "_", base).strip()
    return (cleaned or "document")[:200]


def _verify_image_signature(ext: str, content: bytes) -> None:
    if ext in {".jpg", ".jpeg"}:
        if not content.startswith(b"\xff\xd8\xff"):
            raise DocumentValidationError("File signature does not match JPEG format.")
    elif ext == ".png":
        if not content.startswith(b"\x89PNG\r\n\x1a\n"):
            raise DocumentValidationError("File signature does not match PNG format.")
    elif ext == ".webp":
        if len(content) < 12 or content[:4] != b"RIFF" or content[8:12] != b"WEBP":
            raise DocumentValidationError("File signature does not match WEBP format.")
    elif ext == ".heic" and (
        len(content) < 12 or content[4:8] != b"ftyp" or content[8:12] not in _HEIC_BRANDS
    ):
        raise DocumentValidationError("File signature does not match HEIC/HEIF format.")


def _verify_pdf_document(content: bytes, max_pages: int) -> int:
    if not content.startswith(b"%PDF-"):
        raise DocumentValidationError("File signature does not match PDF format.")
    try:
        reader = PdfReader(io.BytesIO(content))
        if reader.is_encrypted:
            raise DocumentValidationError("Password-protected or encrypted PDFs are not supported.")
        pages = len(reader.pages)
    except DocumentValidationError:
        raise
    except Exception as exc:
        raise DocumentValidationError(f"Malformed or unreadable PDF document: {exc}") from exc

    if pages <= 0:
        raise DocumentValidationError("PDF document contains no pages.")
    if pages > max_pages:
        raise DocumentValidationError(
            f"PDF exceeds maximum allowed page limit ({pages} > {max_pages})."
        )
    return pages


def _verify_docx_archive(content: bytes) -> None:
    if not content.startswith(b"PK\x03\x04"):
        raise DocumentValidationError("File signature does not match DOCX container.")
    try:
        with zipfile.ZipFile(io.BytesIO(content), "r") as zf:
            infos = zf.infolist()
            if len(infos) > _MAX_DOCX_ARCHIVE_ENTRIES:
                raise DocumentValidationError("DOCX archive exceeds safe entry limit.")
            total_uncompressed = 0
            names: set[str] = set()
            for info in infos:
                if ".." in Path(info.filename).parts or info.filename.startswith(("/", "\\")):
                    raise DocumentValidationError("DOCX archive contains unsafe member path.")
                if info.file_size < 0:
                    raise DocumentValidationError("Malformed DOCX entry size.")
                total_uncompressed += info.file_size
                if (
                    info.compress_size > 0
                    and (info.file_size / info.compress_size) > _MAX_COMPRESSION_RATIO
                ):
                    raise DocumentValidationError("DOCX compression ratio exceeds safety limit.")
                names.add(info.filename)
            if total_uncompressed > _MAX_DOCX_UNCOMPRESSED_BYTES:
                raise DocumentValidationError("DOCX expanded size exceeds safety threshold.")
            if "word/document.xml" not in names:
                raise DocumentValidationError("Invalid DOCX structure: missing word/document.xml.")
    except DocumentValidationError:
        raise
    except Exception as exc:
        raise DocumentValidationError(f"Corrupt or unreadable DOCX file: {exc}") from exc


def _verify_text_or_csv(content: bytes) -> None:
    if b"\x00" in content[:4096]:
        raise DocumentValidationError("Binary null bytes detected in text/CSV document.")
    try:
        content.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise DocumentValidationError("Text/CSV file must be valid UTF-8 encoded text.") from exc


def validate_uploaded_document(
    *,
    filename: str,
    content_type: str | None,
    content: bytes,
    max_bytes: int,
    max_pdf_pages: int,
) -> ValidatedUpload:
    """Validate upload size, extension, MIME, magic bytes, archive safety, and hash."""
    if not content:
        raise DocumentValidationError("Uploaded document is empty.")
    if len(content) > max_bytes:
        raise DocumentValidationError(
            f"Document size ({len(content)} bytes) exceeds limit ({max_bytes} bytes)."
        )

    safe_name = sanitize_display_filename(filename)
    ext = Path(safe_name).suffix.lower()
    if ext not in SUPPORTED_DOCUMENT_EXTENSIONS:
        raise DocumentValidationError(
            f"Unsupported file extension '{ext or 'none'}'. Supported: "
            f"{', '.join(sorted(SUPPORTED_DOCUMENT_EXTENSIONS))}."
        )

    if content_type:
        base_mime = content_type.split(";")[0].strip().lower()
        allowed_mimes = EXTENSION_TO_MIME[ext]
        if base_mime and base_mime != "application/octet-stream" and base_mime not in allowed_mimes:
            raise DocumentValidationError(
                f"Content-Type '{base_mime}' does not match extension '{ext}'."
            )

    page_count = 1
    if ext in {".jpg", ".jpeg", ".png", ".webp", ".heic"}:
        _verify_image_signature(ext, content)
    elif ext == ".pdf":
        page_count = _verify_pdf_document(content, max_pages=max_pdf_pages)
    elif ext == ".docx":
        _verify_docx_archive(content)
    elif ext in {".txt", ".csv"}:
        _verify_text_or_csv(content)

    sha256_hash = hashlib.sha256(content).hexdigest()
    return ValidatedUpload(
        safe_original_name=safe_name,
        extension=ext,
        canonical_mime_type=_CANONICAL_MIME[ext],
        sha256_hash=sha256_hash,
        size_bytes=len(content),
        page_count=page_count,
    )
