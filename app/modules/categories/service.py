"""Application service for transaction category management."""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.audit.service import AuditService
from app.modules.categories.exceptions import (
    CategoryNotFoundError,
    DuplicateCategoryError,
    SystemCategoryImmutableError,
)
from app.modules.categories.models import TransactionCategory
from app.modules.categories.repository import CategoryRepository
from app.modules.categories.schemas import CategoryCreate, CategoryResponse, CategoryUpdate


class CategoryService:
    """Manages global system categories and user-created custom categories."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._repo = CategoryRepository(session)
        self._audit = AuditService(session)

    async def list_categories(
        self, *, user_id: UUID, category_type: str | None = None
    ) -> list[CategoryResponse]:
        """List accessible categories, ensuring defaults exist."""
        await self._repo.ensure_system_categories_seeded()
        await self._session.commit()
        rows = await self._repo.list_accessible(user_id=user_id, category_type=category_type)
        return [CategoryResponse.model_validate(row) for row in rows]

    async def create_category(self, *, user_id: UUID, payload: CategoryCreate) -> CategoryResponse:
        """Create a custom category owned strictly by user_id."""
        await self._repo.ensure_system_categories_seeded()
        if await self._repo.has_duplicate_name(
            user_id=user_id,
            name=payload.name,
            category_type=payload.category_type,
        ):
            raise DuplicateCategoryError()

        category = TransactionCategory(
            user_id=user_id,
            name=payload.name,
            category_type=payload.category_type,
            icon=payload.icon,
            color=payload.color,
            is_system=False,
        )
        await self._repo.create(category)
        await self._audit.record(
            user_id=user_id,
            action="category.created",
            entity_type="transaction_category",
            entity_id=category.id,
            metadata={"name": category.name, "category_type": category.category_type},
        )
        await self._session.commit()
        await self._session.refresh(category)
        return CategoryResponse.model_validate(category)

    async def update_category(
        self,
        *,
        user_id: UUID,
        category_id: UUID,
        payload: CategoryUpdate,
    ) -> CategoryResponse:
        """Update a user-owned category; forbid modifying system or cross-user categories."""
        category = await self._repo.get_by_id_raw(category_id)
        if category is None:
            raise CategoryNotFoundError()
        if category.is_system:
            raise SystemCategoryImmutableError()
        if category.user_id != user_id:
            raise CategoryNotFoundError()

        updates = payload.model_dump(exclude_unset=True)
        if "name" in updates and await self._repo.has_duplicate_name(
            user_id=user_id,
            name=str(updates["name"]),
            category_type=category.category_type,
            exclude_id=category.id,
        ):
            raise DuplicateCategoryError()

        for field, value in updates.items():
            setattr(category, field, value)

        if updates:
            await self._audit.record(
                user_id=user_id,
                action="category.updated",
                entity_type="transaction_category",
                entity_id=category.id,
                metadata=updates,
            )
            await self._session.commit()
            await self._session.refresh(category)

        return CategoryResponse.model_validate(category)

    async def delete_category(self, *, user_id: UUID, category_id: UUID) -> None:
        """Delete a user-owned custom category; reject system or foreign categories."""
        category = await self._repo.get_by_id_raw(category_id)
        if category is None:
            raise CategoryNotFoundError()
        if category.is_system:
            raise SystemCategoryImmutableError()
        if category.user_id != user_id:
            raise CategoryNotFoundError()

        await self._repo.delete(category)
        await self._audit.record(
            user_id=user_id,
            action="category.deleted",
            entity_type="transaction_category",
            entity_id=category_id,
            metadata={"name": category.name},
        )
        await self._session.commit()
