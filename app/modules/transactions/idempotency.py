"""Idempotency enforcement service for financial mutations."""

import hashlib
import json
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError
from app.modules.transactions.models import IdempotencyRecord

_IDEMPOTENCY_TTL_HOURS = 24


def compute_request_hash(payload: dict[str, Any]) -> str:
    """Compute canonical SHA-256 fingerprint for a mutation payload."""
    canonical = json.dumps(payload, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class IdempotencyService:
    """Prevents duplicate financial mutations for identical Idempotency-Key headers."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_replay_record(
        self,
        *,
        user_id: UUID,
        operation: str,
        idempotency_key: str,
        request_hash: str,
    ) -> IdempotencyRecord | None:
        """Return cached record if valid replay, or raise ConflictError if payload differs."""
        stmt = select(IdempotencyRecord).where(
            IdempotencyRecord.user_id == user_id,
            IdempotencyRecord.operation == operation,
            IdempotencyRecord.idempotency_key == idempotency_key,
        )
        result = await self._session.execute(stmt)
        record = result.scalar_one_or_none()
        if record is None:
            return None

        expires_at = (
            record.expires_at.replace(tzinfo=UTC)
            if record.expires_at.tzinfo is None
            else record.expires_at.astimezone(UTC)
        )
        if expires_at <= datetime.now(UTC):
            await self._session.delete(record)
            await self._session.flush()
            return None

        if record.request_hash != request_hash:
            raise ConflictError(
                "Idempotency-Key was already used with a different request payload.",
                error_code="idempotency_conflict",
            )
        return record

    async def save_record(
        self,
        *,
        user_id: UUID,
        operation: str,
        idempotency_key: str,
        request_hash: str,
        status_code: int,
        response_body: dict[str, Any],
        resource_id: UUID | None = None,
    ) -> IdempotencyRecord:
        """Persist idempotency record inside the active transaction."""
        record = IdempotencyRecord(
            user_id=user_id,
            operation=operation,
            idempotency_key=idempotency_key,
            request_hash=request_hash,
            response_status_code=status_code,
            response_body=response_body,
            resource_id=resource_id,
            expires_at=datetime.now(UTC) + timedelta(hours=_IDEMPOTENCY_TTL_HOURS),
        )
        self._session.add(record)
        await self._session.flush()
        return record
