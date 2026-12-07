"""Service layer for user notifications and read state updates."""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.notifications.exceptions import NotificationNotFoundError
from app.modules.notifications.repository import NotificationRepository
from app.modules.notifications.schemas import (
    NotificationMarkAllReadResponse,
    NotificationResponse,
)


class NotificationService:
    """Handles listing, emitting idempotent notifications, and marking read."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo = NotificationRepository(session)

    async def list_notifications(
        self,
        *,
        user_id: UUID,
        is_read: bool | None = None,
        category: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[NotificationResponse], int]:
        items, total = await self.repo.list_for_user(
            user_id=user_id,
            is_read=is_read,
            category=category,
            page=page,
            page_size=page_size,
        )
        return [NotificationResponse.model_validate(item) for item in items], total

    async def mark_read(
        self,
        *,
        user_id: UUID,
        notification_id: UUID,
    ) -> NotificationResponse:
        item = await self.repo.get_by_id_for_user(
            notification_id=notification_id,
            user_id=user_id,
        )
        if item is None:
            raise NotificationNotFoundError(message="Notification not found.")

        if not item.is_read:
            item.is_read = True
            item.read_at = datetime.now(UTC)
            await self.session.commit()
            await self.session.refresh(item)
        return NotificationResponse.model_validate(item)

    async def mark_all_read(self, *, user_id: UUID) -> NotificationMarkAllReadResponse:
        count = await self.repo.mark_all_read(user_id=user_id)
        await self.session.commit()
        return NotificationMarkAllReadResponse(marked_count=count)
