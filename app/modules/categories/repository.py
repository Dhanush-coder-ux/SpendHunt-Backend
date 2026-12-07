"""Repository for system and user-owned transaction categories."""

from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.categories.defaults import DEFAULT_SYSTEM_CATEGORIES
from app.modules.categories.models import TransactionCategory


class CategoryRepository:
    """Data access layer for TransactionCategory."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def ensure_system_categories_seeded(self) -> None:
        """Idempotently seed default Indian personal finance system categories."""
        stmt = select(TransactionCategory.id).where(TransactionCategory.is_system.is_(True))
        result = await self._session.execute(stmt)
        existing_ids = set(result.scalars().all())

        missing = [
            TransactionCategory(
                id=spec.id,
                user_id=None,
                name=spec.name,
                category_type=spec.category_type,
                icon=spec.icon,
                color=spec.color,
                is_system=True,
            )
            for spec in DEFAULT_SYSTEM_CATEGORIES
            if spec.id not in existing_ids
        ]
        if missing:
            self._session.add_all(missing)
            await self._session.flush()

    async def list_accessible(
        self, *, user_id: UUID, category_type: str | None = None
    ) -> list[TransactionCategory]:
        """Return system categories plus custom categories owned by user_id."""
        stmt = select(TransactionCategory).where(
            or_(TransactionCategory.is_system.is_(True), TransactionCategory.user_id == user_id)
        )
        if category_type is not None:
            stmt = stmt.where(TransactionCategory.category_type == category_type)
        stmt = stmt.order_by(
            TransactionCategory.is_system.desc(),
            TransactionCategory.category_type.asc(),
            TransactionCategory.name.asc(),
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def get_accessible_by_id(
        self, *, category_id: UUID, user_id: UUID
    ) -> TransactionCategory | None:
        """Return category only if global system category or owned by user_id."""
        stmt = select(TransactionCategory).where(
            TransactionCategory.id == category_id,
            or_(TransactionCategory.is_system.is_(True), TransactionCategory.user_id == user_id),
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_by_id_raw(self, category_id: UUID) -> TransactionCategory | None:
        """Fetch category by ID to distinguish system vs foreign user ownership."""
        stmt = select(TransactionCategory).where(TransactionCategory.id == category_id)
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def has_duplicate_name(
        self,
        *,
        user_id: UUID,
        name: str,
        category_type: str,
        exclude_id: UUID | None = None,
    ) -> bool:
        """Check if a custom category or system category with matching name/type exists."""
        stmt = select(TransactionCategory.id).where(
            func.lower(TransactionCategory.name) == name.strip().lower(),
            TransactionCategory.category_type == category_type,
            or_(TransactionCategory.is_system.is_(True), TransactionCategory.user_id == user_id),
        )
        if exclude_id is not None:
            stmt = stmt.where(TransactionCategory.id != exclude_id)
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none() is not None

    async def create(self, category: TransactionCategory) -> TransactionCategory:
        """Persist a new custom user category."""
        self._session.add(category)
        await self._session.flush()
        return category

    async def delete(self, category: TransactionCategory) -> None:
        """Delete a user-owned custom category."""
        await self._session.delete(category)
        await self._session.flush()
