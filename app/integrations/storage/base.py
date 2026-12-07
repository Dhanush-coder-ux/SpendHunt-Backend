"""Abstract contract for report and document object storage providers."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True, slots=True)
class StoredArtifact:
    """Reference to a persisted binary artifact."""

    storage_uri: str
    file_name: str
    size_bytes: int


class ReportStorageProvider(ABC):
    """Pluggable storage interface supporting local filesystem and S3-compatible buckets."""

    provider_name: str = "local"

    @abstractmethod
    async def save_artifact(
        self,
        *,
        user_id: UUID,
        file_name: str,
        content: bytes,
        content_type: str,
    ) -> StoredArtifact:
        """Persist report bytes scoped under user_id."""

    @abstractmethod
    async def read_artifact(
        self,
        *,
        user_id: UUID,
        storage_uri: str,
        file_name: str,
    ) -> bytes | None:
        """Read artifact bytes strictly verifying user_id ownership."""
