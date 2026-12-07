"""Audit logging service for recording financial mutations."""

import json
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import redact_sensitive_data, request_id_ctx
from app.modules.audit.models import AuditLog
from app.modules.audit.repository import AuditRepository


class AuditService:
    """Records immutable audit events with automatic sensitive field redaction."""

    def __init__(self, session: AsyncSession) -> None:
        self._repo = AuditRepository(session)

    async def record(
        self,
        *,
        user_id: UUID,
        action: str,
        entity_type: str,
        entity_id: UUID | None = None,
        ip_address: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> AuditLog:
        """Write a redacted audit log entry within the current DB transaction."""
        sanitized_meta = redact_sensitive_data(metadata or {})
        json_safe_meta: dict[str, Any] = (
            json.loads(json.dumps(sanitized_meta, default=str))
            if isinstance(sanitized_meta, dict)
            else {}
        )
        entry = AuditLog(
            user_id=user_id,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            request_id=request_id_ctx.get(),
            ip_address=ip_address,
            metadata_json=json_safe_meta,
        )
        return await self._repo.create_log(entry)
