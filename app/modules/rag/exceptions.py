"""Domain exceptions for RAG knowledge management, document ingestion, and OCR."""

from app.core.exceptions import (
    ConflictError,
    FinPilotError,
    NotFoundError,
    ValidationError,
)


class DocumentValidationError(ValidationError):
    """Raised when uploaded file type, signature, size, or page bounds fail safety checks."""

    error_code = "document_validation_error"


class DocumentQuotaExceededError(FinPilotError):
    """Raised when a user's cumulative document storage quota would be exceeded."""

    status_code = 413
    error_code = "document_quota_exceeded"
    message = "User document storage quota exceeded."


class DocumentDuplicateError(ConflictError):
    """Raised when an identical document hash is uploaded by the same user."""

    error_code = "duplicate_document"
    message = "An identical document already exists in your library."


class DocumentNotFoundError(NotFoundError):
    """Raised when a private user document is missing or belongs to another user."""

    error_code = "document_not_found"
    message = "Document not found."


class ExtractionNotFoundError(NotFoundError):
    """Raised when no OCR/structured extraction record exists for the document."""

    error_code = "extraction_not_found"
    message = "Document extraction not found."


class IngestionJobNotFoundError(NotFoundError):
    """Raised when an ingestion job does not exist or is outside user scope."""

    error_code = "ingestion_job_not_found"
    message = "Ingestion job not found."


class KnowledgeSourceConflictError(ConflictError):
    """Raised when a shared knowledge source or version already exists."""

    error_code = "knowledge_source_conflict"
    message = "Knowledge source or document version already exists."


class KnowledgeDocumentNotFoundError(NotFoundError):
    """Raised when a shared knowledge document does not exist."""

    error_code = "knowledge_document_not_found"
    message = "Knowledge document not found."


class RetrievalTraceNotFoundError(NotFoundError):
    """Raised when a RAG retrieval audit trace is missing or outside user scope."""

    error_code = "retrieval_trace_not_found"
    message = "Retrieval trace not found."
