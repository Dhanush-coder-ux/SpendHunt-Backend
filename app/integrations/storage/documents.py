"""User-scoped document storage provider supporting sandboxed local FS and S3/MinIO."""

import asyncio
import tempfile
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

import httpx

from app.config import Settings, get_settings
from app.core.exceptions import ExternalServiceError, ValidationError
from app.integrations.storage.providers import _s3_auth_headers


@dataclass(frozen=True, slots=True)
class StoredDocumentObject:
    """Metadata describing a persisted private user document binary."""

    storage_uri: str
    storage_key: str
    provider: str
    size_bytes: int


class DocumentStorageProvider(ABC):
    """Abstract storage contract using opaque user-isolated document keys."""

    provider_name: str = "local"

    @abstractmethod
    async def save_document(
        self,
        *,
        user_id: UUID,
        document_id: UUID,
        extension: str,
        content: bytes,
        content_type: str,
    ) -> StoredDocumentObject:
        """Persist document binary under opaque key scoped to `user_id`."""

    @abstractmethod
    async def read_document(
        self,
        *,
        user_id: UUID,
        storage_uri: str,
    ) -> bytes | None:
        """Read document bytes strictly verifying `user_id` ownership."""

    @abstractmethod
    async def delete_document(
        self,
        *,
        user_id: UUID,
        storage_uri: str,
    ) -> bool:
        """Delete document object strictly verifying `user_id` ownership."""


def _resolve_doc_base_dir(settings: Settings) -> Path:
    base = (
        Path(settings.DOCUMENTS_STORAGE_DIR)
        if settings.DOCUMENTS_STORAGE_DIR.strip()
        else Path(tempfile.gettempdir()) / "finpilot_documents"
    )
    resolved = base.resolve()
    resolved.mkdir(parents=True, exist_ok=True)
    return resolved


def _safe_opaque_key(user_id: UUID, document_id: UUID, extension: str) -> str:
    clean_ext = "." + extension.lstrip(".").lower() if extension else ""
    if any(ch in clean_ext for ch in ("/", "\\", "..")):
        raise ValidationError("Invalid document extension.")
    return f"{user_id}/{document_id}{clean_ext}"


def _write_doc_local(
    *, settings: Settings, user_id: UUID, document_id: UUID, extension: str, content: bytes
) -> tuple[Path, str]:
    base_dir = _resolve_doc_base_dir(settings)
    user_dir = (base_dir / str(user_id)).resolve()
    if not user_dir.is_relative_to(base_dir):
        raise ValidationError("Invalid document storage directory.")
    user_dir.mkdir(parents=True, exist_ok=True)
    key = _safe_opaque_key(user_id, document_id, extension)
    target = (base_dir / key).resolve()
    if not target.is_relative_to(user_dir):
        raise ValidationError("Invalid document storage target.")
    target.write_bytes(content)
    return target, key


def _read_doc_local(*, settings: Settings, user_id: UUID, storage_uri: str) -> bytes | None:
    base_dir = _resolve_doc_base_dir(settings)
    user_dir = (base_dir / str(user_id)).resolve()
    target = Path(storage_uri).resolve()
    if not target.is_relative_to(user_dir) or not target.is_file():
        return None
    return target.read_bytes()


def _delete_doc_local(*, settings: Settings, user_id: UUID, storage_uri: str) -> bool:
    base_dir = _resolve_doc_base_dir(settings)
    user_dir = (base_dir / str(user_id)).resolve()
    target = Path(storage_uri).resolve()
    if not target.is_relative_to(user_dir) or not target.is_file():
        return False
    target.unlink(missing_ok=True)
    return True


class LocalDocumentStorageProvider(DocumentStorageProvider):
    """Sandboxed local filesystem document storage strictly scoped by user_id."""

    provider_name = "local"

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()

    async def save_document(
        self,
        *,
        user_id: UUID,
        document_id: UUID,
        extension: str,
        content: bytes,
        content_type: str,
    ) -> StoredDocumentObject:
        _ = content_type
        path, key = await asyncio.to_thread(
            _write_doc_local,
            settings=self._settings,
            user_id=user_id,
            document_id=document_id,
            extension=extension,
            content=content,
        )
        return StoredDocumentObject(
            storage_uri=str(path),
            storage_key=key,
            provider=self.provider_name,
            size_bytes=len(content),
        )

    async def read_document(
        self,
        *,
        user_id: UUID,
        storage_uri: str,
    ) -> bytes | None:
        return await asyncio.to_thread(
            _read_doc_local,
            settings=self._settings,
            user_id=user_id,
            storage_uri=storage_uri,
        )

    async def delete_document(
        self,
        *,
        user_id: UUID,
        storage_uri: str,
    ) -> bool:
        return await asyncio.to_thread(
            _delete_doc_local,
            settings=self._settings,
            user_id=user_id,
            storage_uri=storage_uri,
        )


class S3DocumentStorageProvider(DocumentStorageProvider):
    """S3-compatible encrypted object storage for private user documents."""

    provider_name = "s3"

    def __init__(self, settings: Settings) -> None:
        self._endpoint = settings.STORAGE_ENDPOINT.rstrip("/")
        self._bucket = settings.STORAGE_BUCKET
        self._region = settings.STORAGE_REGION
        self._access_key = settings.STORAGE_ACCESS_KEY.get_secret_value()
        self._secret_key = settings.STORAGE_SECRET_KEY.get_secret_value()

    def _object_url_from_key(self, key: str) -> tuple[str, str]:
        return f"{self._endpoint}/{self._bucket}/{key}", f"s3://{self._bucket}/{key}"

    async def save_document(
        self,
        *,
        user_id: UUID,
        document_id: UUID,
        extension: str,
        content: bytes,
        content_type: str,
    ) -> StoredDocumentObject:
        opaque = _safe_opaque_key(user_id, document_id, extension)
        key = f"documents/{opaque}"
        url, uri = self._object_url_from_key(key)
        headers = _s3_auth_headers(
            method="PUT",
            url=url,
            region=self._region,
            access_key=self._access_key,
            secret_key=self._secret_key,
            payload=content,
            content_type=content_type,
        )
        try:
            async with httpx.AsyncClient(timeout=20.0) as client:
                resp = await client.put(url, content=content, headers=headers)
                resp.raise_for_status()
        except Exception as exc:
            raise ExternalServiceError("Failed to upload document to object storage.") from exc
        return StoredDocumentObject(
            storage_uri=uri,
            storage_key=key,
            provider=self.provider_name,
            size_bytes=len(content),
        )

    async def read_document(
        self,
        *,
        user_id: UUID,
        storage_uri: str,
    ) -> bytes | None:
        prefix = f"s3://{self._bucket}/documents/{user_id}/"
        if not storage_uri.startswith(prefix):
            return None
        key = storage_uri.removeprefix(f"s3://{self._bucket}/")
        url, _ = self._object_url_from_key(key)
        headers = _s3_auth_headers(
            method="GET",
            url=url,
            region=self._region,
            access_key=self._access_key,
            secret_key=self._secret_key,
            payload=b"",
        )
        try:
            async with httpx.AsyncClient(timeout=20.0) as client:
                resp = await client.get(url, headers=headers)
                if resp.status_code == 404:
                    return None
                resp.raise_for_status()
                return resp.content
        except Exception as exc:
            raise ExternalServiceError("Failed to read document from object storage.") from exc

    async def delete_document(
        self,
        *,
        user_id: UUID,
        storage_uri: str,
    ) -> bool:
        prefix = f"s3://{self._bucket}/documents/{user_id}/"
        if not storage_uri.startswith(prefix):
            return False
        key = storage_uri.removeprefix(f"s3://{self._bucket}/")
        url, _ = self._object_url_from_key(key)
        headers = _s3_auth_headers(
            method="DELETE",
            url=url,
            region=self._region,
            access_key=self._access_key,
            secret_key=self._secret_key,
            payload=b"",
        )
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.delete(url, headers=headers)
                if resp.status_code == 404:
                    return False
                resp.raise_for_status()
                return True
        except Exception as exc:
            raise ExternalServiceError("Failed to delete document from object storage.") from exc


def get_document_storage_provider(settings: Settings | None = None) -> DocumentStorageProvider:
    """Return S3 storage when configured, otherwise user-isolated local filesystem storage."""
    cfg = settings or get_settings()
    if (
        cfg.STORAGE_ENDPOINT.strip()
        and cfg.STORAGE_ACCESS_KEY.get_secret_value().strip()
        and cfg.STORAGE_SECRET_KEY.get_secret_value().strip()
    ):
        return S3DocumentStorageProvider(cfg)
    return LocalDocumentStorageProvider(cfg)
