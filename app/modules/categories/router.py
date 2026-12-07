"""Transaction category REST endpoints (/api/v1/categories/*)."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.responses import APIResponse
from app.dependencies import AuthContext, get_current_auth_context, get_db
from app.modules.authentication.schemas import MessageResponse
from app.modules.categories.schemas import CategoryCreate, CategoryResponse, CategoryUpdate
from app.modules.categories.service import CategoryService

router = APIRouter(prefix="/categories", tags=["Categories"])


def _get_category_service(db: AsyncSession = Depends(get_db)) -> CategoryService:
    return CategoryService(session=db)


@router.get(
    "",
    response_model=APIResponse[list[CategoryResponse]],
    summary="List system and custom categories",
)
async def list_categories(
    category_type: Literal["income", "expense"] | None = Query(default=None),
    auth: AuthContext = Depends(get_current_auth_context),
    service: CategoryService = Depends(_get_category_service),
) -> APIResponse[list[CategoryResponse]]:
    """List global system categories and categories created by the authenticated user."""
    categories = await service.list_categories(
        user_id=auth.user.id,
        category_type=category_type,
    )
    return APIResponse(data=categories)


@router.post(
    "",
    response_model=APIResponse[CategoryResponse],
    status_code=status.HTTP_201_CREATED,
    summary="Create a custom category",
)
async def create_category(
    payload: CategoryCreate,
    auth: AuthContext = Depends(get_current_auth_context),
    service: CategoryService = Depends(_get_category_service),
) -> APIResponse[CategoryResponse]:
    """Create a custom income or expense category for the authenticated user."""
    created = await service.create_category(user_id=auth.user.id, payload=payload)
    return APIResponse(data=created)


@router.patch(
    "/{category_id}",
    response_model=APIResponse[CategoryResponse],
    summary="Update a custom category",
)
async def update_category(
    category_id: UUID,
    payload: CategoryUpdate,
    auth: AuthContext = Depends(get_current_auth_context),
    service: CategoryService = Depends(_get_category_service),
) -> APIResponse[CategoryResponse]:
    """Update a user-owned category (global system categories are immutable)."""
    updated = await service.update_category(
        user_id=auth.user.id,
        category_id=category_id,
        payload=payload,
    )
    return APIResponse(data=updated)


@router.delete(
    "/{category_id}",
    response_model=APIResponse[MessageResponse],
    summary="Delete a custom category",
)
async def delete_category(
    category_id: UUID,
    auth: AuthContext = Depends(get_current_auth_context),
    service: CategoryService = Depends(_get_category_service),
) -> APIResponse[MessageResponse]:
    """Delete a user-owned custom category."""
    await service.delete_category(user_id=auth.user.id, category_id=category_id)
    return APIResponse(data=MessageResponse(message="Category deleted successfully."))
