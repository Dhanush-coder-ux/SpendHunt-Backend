"""Subscription and recurring payment REST endpoints (/api/v1/subscriptions/*)."""

from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE
from app.core.responses import APIResponse, PaginatedResponse, PaginationMeta
from app.dependencies import AuthContext, get_current_auth_context, get_db
from app.modules.authentication.schemas import MessageResponse
from app.modules.subscriptions.schemas import (
    BillingCycleLiteral,
    SubscriptionCreate,
    SubscriptionDetailResponse,
    SubscriptionResponse,
    SubscriptionsOverviewResponse,
    SubscriptionStatusLiteral,
    SubscriptionUpdate,
    UpcomingRenewalsResponse,
)
from app.modules.subscriptions.service import SubscriptionService

router = APIRouter(prefix="/subscriptions", tags=["Subscriptions"])


def _get_subscription_service(db: AsyncSession = Depends(get_db)) -> SubscriptionService:
    return SubscriptionService(session=db)


@router.get(
    "/upcoming",
    response_model=APIResponse[UpcomingRenewalsResponse],
    summary="List upcoming subscription renewals within N days",
)
async def get_upcoming_subscriptions(
    days_ahead: int = Query(default=30, ge=1, le=365),
    currency: str = Query(default="INR", min_length=3, max_length=3),
    auth: AuthContext = Depends(get_current_auth_context),
    service: SubscriptionService = Depends(_get_subscription_service),
) -> APIResponse[UpcomingRenewalsResponse]:
    upcoming = await service.get_upcoming_renewals(
        user_id=auth.user.id,
        days_ahead=days_ahead,
        currency=currency.strip().upper(),
    )
    return APIResponse(data=upcoming)


@router.get(
    "/overview",
    response_model=APIResponse[SubscriptionsOverviewResponse],
    summary="Get normalized monthly and yearly recurring subscription totals",
)
async def get_subscriptions_overview(
    currency: str = Query(default="INR", min_length=3, max_length=3),
    auth: AuthContext = Depends(get_current_auth_context),
    service: SubscriptionService = Depends(_get_subscription_service),
) -> APIResponse[SubscriptionsOverviewResponse]:
    overview = await service.get_overview(
        user_id=auth.user.id,
        currency=currency.strip().upper(),
    )
    return APIResponse(data=overview)


@router.get(
    "",
    response_model=PaginatedResponse[SubscriptionResponse],
    summary="List subscriptions with pagination and filters",
)
async def list_subscriptions(
    sub_status: SubscriptionStatusLiteral | None = Query(default=None, alias="status"),
    billing_cycle: BillingCycleLiteral | None = Query(default=None),
    currency: str | None = Query(default=None, min_length=3, max_length=3),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    auth: AuthContext = Depends(get_current_auth_context),
    service: SubscriptionService = Depends(_get_subscription_service),
) -> PaginatedResponse[SubscriptionResponse]:
    items, total = await service.list_subscriptions(
        user_id=auth.user.id,
        status=sub_status,
        billing_cycle=billing_cycle,
        currency=currency.strip().upper() if currency else None,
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


@router.post(
    "",
    response_model=APIResponse[SubscriptionResponse],
    status_code=status.HTTP_201_CREATED,
    summary="Create a new recurring subscription schedule",
)
async def create_subscription(
    payload: SubscriptionCreate,
    auth: AuthContext = Depends(get_current_auth_context),
    service: SubscriptionService = Depends(_get_subscription_service),
) -> APIResponse[SubscriptionResponse]:
    created = await service.create_subscription(user_id=auth.user.id, payload=payload)
    return APIResponse(data=created, message="Subscription created")


@router.get(
    "/{subscription_id}",
    response_model=APIResponse[SubscriptionDetailResponse],
    summary="Get subscription detail and scheduled occurrences",
)
async def get_subscription(
    subscription_id: UUID,
    auth: AuthContext = Depends(get_current_auth_context),
    service: SubscriptionService = Depends(_get_subscription_service),
) -> APIResponse[SubscriptionDetailResponse]:
    detail = await service.get_subscription_detail(
        user_id=auth.user.id,
        subscription_id=subscription_id,
    )
    return APIResponse(data=detail)


@router.patch(
    "/{subscription_id}",
    response_model=APIResponse[SubscriptionResponse],
    summary="Update subscription amount, cycle, reminder, or metadata",
)
async def update_subscription(
    subscription_id: UUID,
    payload: SubscriptionUpdate,
    auth: AuthContext = Depends(get_current_auth_context),
    service: SubscriptionService = Depends(_get_subscription_service),
) -> APIResponse[SubscriptionResponse]:
    updated = await service.update_subscription(
        user_id=auth.user.id,
        subscription_id=subscription_id,
        payload=payload,
    )
    return APIResponse(data=updated, message="Subscription updated")


@router.delete(
    "/{subscription_id}",
    response_model=APIResponse[MessageResponse],
    summary="Delete a subscription",
)
async def delete_subscription(
    subscription_id: UUID,
    auth: AuthContext = Depends(get_current_auth_context),
    service: SubscriptionService = Depends(_get_subscription_service),
) -> APIResponse[MessageResponse]:
    await service.delete_subscription(user_id=auth.user.id, subscription_id=subscription_id)
    return APIResponse(data=MessageResponse(message="Subscription deleted"))


@router.post(
    "/{subscription_id}/pause",
    response_model=APIResponse[SubscriptionResponse],
    summary="Pause an active subscription",
)
async def pause_subscription(
    subscription_id: UUID,
    auth: AuthContext = Depends(get_current_auth_context),
    service: SubscriptionService = Depends(_get_subscription_service),
) -> APIResponse[SubscriptionResponse]:
    updated = await service.transition_status(
        user_id=auth.user.id,
        subscription_id=subscription_id,
        target_status="paused",
    )
    return APIResponse(data=updated, message="Subscription paused")


@router.post(
    "/{subscription_id}/resume",
    response_model=APIResponse[SubscriptionResponse],
    summary="Resume a paused subscription",
)
async def resume_subscription(
    subscription_id: UUID,
    auth: AuthContext = Depends(get_current_auth_context),
    service: SubscriptionService = Depends(_get_subscription_service),
) -> APIResponse[SubscriptionResponse]:
    updated = await service.transition_status(
        user_id=auth.user.id,
        subscription_id=subscription_id,
        target_status="active",
    )
    return APIResponse(data=updated, message="Subscription resumed")


@router.post(
    "/{subscription_id}/cancel",
    response_model=APIResponse[SubscriptionResponse],
    summary="Cancel a subscription",
)
async def cancel_subscription(
    subscription_id: UUID,
    auth: AuthContext = Depends(get_current_auth_context),
    service: SubscriptionService = Depends(_get_subscription_service),
) -> APIResponse[SubscriptionResponse]:
    updated = await service.transition_status(
        user_id=auth.user.id,
        subscription_id=subscription_id,
        target_status="cancelled",
    )
    return APIResponse(data=updated, message="Subscription cancelled")
