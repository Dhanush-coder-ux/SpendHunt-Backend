"""Repository for persistent financial and security audit logs."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.audit.models import AuditLog


class AuditRepository:
    """Append-only data access layer for AuditLog records."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create_log(self, entry: AuditLog) -> AuditLog:
        """Persist a new AuditLog record inside the active transaction."""
        self._session.add(entry)
        await self._session.flush()
        return entry

    async def list_for_entity(
        self, *, user_id: UUID, entity_type: str, entity_id: UUID
    ) -> list[AuditLog]:
        """List audit records strictly scoped to user_id and target entity."""
        stmt = (
            select(AuditLog)
            .where(
                AuditLog.user_id == user_id,
                AuditLog.entity_type == entity_type,
                AuditLog.entity_id == entity_id,
            )
            .order_by(AuditLog.created_at.desc())
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())
