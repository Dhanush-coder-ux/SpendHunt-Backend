"""SQLAlchemy repository for deduplicated persistent notifications."""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.notifications.models import Notification


class NotificationRepository:
    """User-scoped persistence repository with dedupe_key idempotency."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create_idempotent(
        self,
        *,
        user_id: UUID,
        title: str,
        message: str,
        category: str,
        event_type: str,
        dedupe_key: str,
        entity_type: str | None = None,
        entity_id: UUID | None = None,
        action_route: str | None = None,
    ) -> tuple[Notification, bool]:
        """Insert a notification unless `(user_id, dedupe_key)` already exists."""
        existing_stmt = select(Notification).where(
            Notification.user_id == user_id,
            Notification.dedupe_key == dedupe_key,
        )
        existing = (await self.session.execute(existing_stmt)).scalar_one_or_none()
        if existing is not None:
            return existing, False

        notification = Notification(
            user_id=user_id,
            title=title,
            message=message,
            category=category,
            event_type=event_type,
            dedupe_key=dedupe_key,
            entity_type=entity_type,
            entity_id=entity_id,
            action_route=action_route,
            is_read=False,
            read_at=None,
        )
        try:
            async with self.session.begin_nested():
                self.session.add(notification)
                await self.session.flush()
            return notification, True
        except IntegrityError:
            existing_after_race = (await self.session.execute(existing_stmt)).scalar_one()
            return existing_after_race, False

    async def get_by_id_for_user(
        self,
        *,
        notification_id: UUID,
        user_id: UUID,
    ) -> Notification | None:
        stmt = select(Notification).where(
            Notification.id == notification_id,
            Notification.user_id == user_id,
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def list_for_user(
        self,
        *,
        user_id: UUID,
        is_read: bool | None = None,
        category: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[Notification], int]:
        filters = [Notification.user_id == user_id]
        if is_read is not None:
            filters.append(Notification.is_read == is_read)
        if category is not None:
            filters.append(Notification.category == category)

        total_stmt = select(func.count(Notification.id)).where(*filters)
        total = int((await self.session.execute(total_stmt)).scalar_one() or 0)

        stmt = (
            select(Notification)
            .where(*filters)
            .order_by(Notification.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        items = list((await self.session.execute(stmt)).scalars().all())
        return items, total

    async def mark_all_read(self, *, user_id: UUID) -> int:
        now = datetime.now(UTC)
        stmt = (
            update(Notification)
            .where(Notification.user_id == user_id, Notification.is_read.is_(False))
            .values(is_read=True, read_at=now)
        )
        result = await self.session.execute(stmt)
        return int(getattr(result, "rowcount", 0) or 0)
