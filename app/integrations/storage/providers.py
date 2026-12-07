"""Local filesystem and S3-compatible HTTP object storage providers."""

import asyncio
import hashlib
import hmac
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote, urlparse
from uuid import UUID

import httpx

from app.config import Settings, get_settings
from app.core.exceptions import ExternalServiceError, ValidationError
from app.integrations.storage.base import ReportStorageProvider, StoredArtifact


def _resolve_local_base_dir(settings: Settings) -> Path:
    base = (
        Path(settings.REPORTS_STORAGE_DIR)
        if settings.REPORTS_STORAGE_DIR.strip()
        else Path(tempfile.gettempdir()) / "finpilot_reports"
    )
    resolved = base.resolve()
    resolved.mkdir(parents=True, exist_ok=True)
    return resolved


def _write_local_sync(*, settings: Settings, user_id: UUID, file_name: str, content: bytes) -> Path:
    base_dir = _resolve_local_base_dir(settings)
    user_dir = (base_dir / str(user_id)).resolve()
    if not user_dir.is_relative_to(base_dir):
        raise ValidationError("Invalid report storage directory.")
    user_dir.mkdir(parents=True, exist_ok=True)
    safe_name = Path(file_name).name
    target = (user_dir / safe_name).resolve()
    if not target.is_relative_to(user_dir):
        raise ValidationError("Invalid report artifact filename.")
    target.write_bytes(content)
    return target


def _read_local_sync(*, settings: Settings, user_id: UUID, file_path: str) -> bytes | None:
    base_dir = _resolve_local_base_dir(settings)
    user_dir = (base_dir / str(user_id)).resolve()
    artifact = Path(file_path).resolve()
    if not artifact.is_relative_to(user_dir) or not artifact.is_file():
        return None
    return artifact.read_bytes()


class LocalReportStorageProvider(ReportStorageProvider):
    """Development/single-node filesystem storage strictly sandboxed per user_id."""

    provider_name = "local"

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()

    async def save_artifact(
        self,
        *,
        user_id: UUID,
        file_name: str,
        content: bytes,
        content_type: str,
    ) -> StoredArtifact:
        _ = content_type
        path = await asyncio.to_thread(
            _write_local_sync,
            settings=self._settings,
            user_id=user_id,
            file_name=file_name,
            content=content,
        )
        return StoredArtifact(
            storage_uri=str(path),
            file_name=path.name,
            size_bytes=len(content),
        )

    async def read_artifact(
        self,
        *,
        user_id: UUID,
        storage_uri: str,
        file_name: str,
    ) -> bytes | None:
        _ = file_name
        return await asyncio.to_thread(
            _read_local_sync,
            settings=self._settings,
            user_id=user_id,
            file_path=storage_uri,
        )


def _aws_sign(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def _s3_auth_headers(
    *,
    method: str,
    url: str,
    region: str,
    access_key: str,
    secret_key: str,
    payload: bytes,
    content_type: str | None = None,
) -> dict[str, str]:
    parsed = urlparse(url)
    host = parsed.netloc
    now = datetime.now(UTC)
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = now.strftime("%Y%m%d")
    payload_hash = hashlib.sha256(payload).hexdigest()

    headers_map: dict[str, str] = {
        "host": host,
        "x-amz-content-sha256": payload_hash,
        "x-amz-date": amz_date,
    }
    if content_type:
        headers_map["content-type"] = content_type

    signed_keys = sorted(headers_map.keys())
    canonical_headers = "".join(f"{k}:{headers_map[k]}\n" for k in signed_keys)
    signed_headers = ";".join(signed_keys)
    canonical_uri = quote(parsed.path or "/", safe="/~")
    canonical_request = "\n".join(
        [
            method.upper(),
            canonical_uri,
            "",
            canonical_headers,
            signed_headers,
            payload_hash,
        ]
    )
    scope = f"{date_stamp}/{region}/s3/aws4_request"
    string_to_sign = "\n".join(
        [
            "AWS4-HMAC-SHA256",
            amz_date,
            scope,
            hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
        ]
    )
    k_date = _aws_sign(("AWS4" + secret_key).encode("utf-8"), date_stamp)
    k_region = _aws_sign(k_date, region)
    k_service = _aws_sign(k_region, "s3")
    k_signing = _aws_sign(k_service, "aws4_request")
    signature = hmac.new(k_signing, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()

    out = {
        "x-amz-date": amz_date,
        "x-amz-content-sha256": payload_hash,
        "Authorization": (
            f"AWS4-HMAC-SHA256 Credential={access_key}/{scope}, "
            f"SignedHeaders={signed_headers}, Signature={signature}"
        ),
    }
    if content_type:
        out["Content-Type"] = content_type
    return out


class S3ReportStorageProvider(ReportStorageProvider):
    """S3-compatible object storage provider using AWS Signature V4 over httpx."""

    provider_name = "s3"

    def __init__(self, settings: Settings) -> None:
        self._endpoint = settings.STORAGE_ENDPOINT.rstrip("/")
        self._bucket = settings.STORAGE_BUCKET
        self._region = settings.STORAGE_REGION
        self._access_key = settings.STORAGE_ACCESS_KEY.get_secret_value()
        self._secret_key = settings.STORAGE_SECRET_KEY.get_secret_value()

    def _object_url(self, user_id: UUID, file_name: str) -> tuple[str, str]:
        safe_name = Path(file_name).name
        key = f"reports/{user_id}/{safe_name}"
        url = f"{self._endpoint}/{self._bucket}/{key}"
        return url, f"s3://{self._bucket}/{key}"

    async def save_artifact(
        self,
        *,
        user_id: UUID,
        file_name: str,
        content: bytes,
        content_type: str,
    ) -> StoredArtifact:
        url, uri = self._object_url(user_id, file_name)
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
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.put(url, content=content, headers=headers)
                resp.raise_for_status()
        except Exception as exc:
            raise ExternalServiceError(
                "Failed to upload report artifact to object storage."
            ) from exc

        return StoredArtifact(
            storage_uri=uri,
            file_name=Path(file_name).name,
            size_bytes=len(content),
        )

    async def read_artifact(
        self,
        *,
        user_id: UUID,
        storage_uri: str,
        file_name: str,
    ) -> bytes | None:
        expected_prefix = f"s3://{self._bucket}/reports/{user_id}/"
        if not storage_uri.startswith(expected_prefix):
            return None
        url, _ = self._object_url(user_id, file_name)
        headers = _s3_auth_headers(
            method="GET",
            url=url,
            region=self._region,
            access_key=self._access_key,
            secret_key=self._secret_key,
            payload=b"",
        )
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(url, headers=headers)
                if resp.status_code == 404:
                    return None
                resp.raise_for_status()
                return resp.content
        except Exception as exc:
            raise ExternalServiceError(
                "Failed to download report artifact from object storage."
            ) from exc


def get_report_storage_provider(settings: Settings | None = None) -> ReportStorageProvider:
    """Return S3-compatible provider when configured, else sandboxed local storage."""
    cfg = settings or get_settings()
    if (
        cfg.STORAGE_ENDPOINT.strip()
        and cfg.STORAGE_ACCESS_KEY.get_secret_value().strip()
        and cfg.STORAGE_SECRET_KEY.get_secret_value().strip()
    ):
        return S3ReportStorageProvider(cfg)
    return LocalReportStorageProvider(cfg)
