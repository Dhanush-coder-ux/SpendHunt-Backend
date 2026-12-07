"""Object storage provider abstractions for report and document artifacts."""

from app.integrations.storage.base import ReportStorageProvider, StoredArtifact
from app.integrations.storage.documents import (
    DocumentStorageProvider,
    LocalDocumentStorageProvider,
    S3DocumentStorageProvider,
    StoredDocumentObject,
    get_document_storage_provider,
)
from app.integrations.storage.providers import (
    LocalReportStorageProvider,
    S3ReportStorageProvider,
    get_report_storage_provider,
)

__all__ = [
    "DocumentStorageProvider",
    "LocalDocumentStorageProvider",
    "LocalReportStorageProvider",
    "ReportStorageProvider",
    "S3DocumentStorageProvider",
    "S3ReportStorageProvider",
    "StoredArtifact",
    "StoredDocumentObject",
    "get_document_storage_provider",
    "get_report_storage_provider",
]
