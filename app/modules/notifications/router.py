"""Notification REST endpoints (/api/v1/notifications/*)."""

from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE
from app.core.responses import APIResponse, PaginatedResponse, PaginationMeta
from app.dependencies import AuthContext, get_current_auth_context, get_db
from app.modules.notifications.schemas import (
    NotificationMarkAllReadResponse,
    NotificationResponse,
)
from app.modules.notifications.service import NotificationService

router = APIRouter(prefix="/notifications", tags=["Notifications"])


def _get_notification_service(db: AsyncSession = Depends(get_db)) -> NotificationService:
    return NotificationService(session=db)


@router.get(
    "",
    response_model=PaginatedResponse[NotificationResponse],
    summary="List user notifications with read/category filtering",
)
async def list_notifications(
    is_read: bool | None = Query(default=None),
    category: str | None = Query(default=None, max_length=48),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    auth: AuthContext = Depends(get_current_auth_context),
    service: NotificationService = Depends(_get_notification_service),
) -> PaginatedResponse[NotificationResponse]:
    items, total = await service.list_notifications(
        user_id=auth.user.id,
        is_read=is_read,
        category=category,
        page=page,
        page_size=page_size,
    )
    total_pages = max(1, (total + page_size - 1) // page_size)
    return PaginatedResponse(
        data=items,
        meta=PaginationMeta(
            page=page,
            page_size=page_size,
            total_items=total,
            total_pages=total_pages,
            has_next=page < total_pages,
            has_prev=page > 1,
        ),
    )


@router.patch(
    "/{notification_id}/read",
    response_model=APIResponse[NotificationResponse],
    summary="Mark a notification as read",
)
async def mark_notification_read(
    notification_id: UUID,
    auth: AuthContext = Depends(get_current_auth_context),
    service: NotificationService = Depends(_get_notification_service),
) -> APIResponse[NotificationResponse]:
    updated = await service.mark_read(user_id=auth.user.id, notification_id=notification_id)
    return APIResponse(data=updated, message="Notification marked as read")


@router.post(
    "/read-all",
    response_model=APIResponse[NotificationMarkAllReadResponse],
    summary="Mark all unread notifications as read",
)
async def mark_all_notifications_read(
    auth: AuthContext = Depends(get_current_auth_context),
    service: NotificationService = Depends(_get_notification_service),
) -> APIResponse[NotificationMarkAllReadResponse]:
    result = await service.mark_all_read(user_id=auth.user.id)
    return APIResponse(data=result, message="All notifications marked as read")
