"""Savings Goals REST endpoints (/api/v1/savings/*)."""

from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, status
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import DEFAULT_PAGE_SIZE, IDEMPOTENCY_KEY_HEADER, MAX_PAGE_SIZE
from app.core.responses import APIResponse, PaginatedResponse, PaginationMeta
from app.dependencies import AuthContext, get_current_auth_context, get_db
from app.modules.authentication.schemas import MessageResponse
from app.modules.savings.schemas import (
    GoalContributionCreate,
    GoalContributionResponse,
    GoalProgressResponse,
    GoalStatusLiteral,
    SavingsGoalCreate,
    SavingsGoalResponse,
    SavingsGoalUpdate,
    SavingsOverviewResponse,
)
from app.modules.savings.service import SavingsService

router = APIRouter(prefix="/savings", tags=["Savings"])


def _get_savings_service(db: AsyncSession = Depends(get_db)) -> SavingsService:
    return SavingsService(session=db)


@router.get(
    "/overview",
    response_model=APIResponse[SavingsOverviewResponse],
    summary="Get portfolio savings goals overview",
)
async def get_savings_overview(
    currency: str = Query(default="INR", min_length=3, max_length=3),
    auth: AuthContext = Depends(get_current_auth_context),
    service: SavingsService = Depends(_get_savings_service),
) -> APIResponse[SavingsOverviewResponse]:
    """Return aggregate savings goal progress across non-archived goals."""
    overview = await service.get_overview(
        user_id=auth.user.id,
        currency=currency.strip().upper(),
    )
    return APIResponse(data=overview)


@router.get(
    "/goals",
    response_model=PaginatedResponse[SavingsGoalResponse],
    summary="List savings goals",
)
async def list_goals(
    goal_status: GoalStatusLiteral | None = Query(default=None, alias="status"),
    currency: str | None = Query(default=None, min_length=3, max_length=3),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    auth: AuthContext = Depends(get_current_auth_context),
    service: SavingsService = Depends(_get_savings_service),
) -> PaginatedResponse[SavingsGoalResponse]:
    """List paginated savings goals for the authenticated user."""
    items, total = await service.list_goals(
        user_id=auth.user.id,
        status=goal_status,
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
        ),
    )


@router.post(
    "/goals",
    response_model=APIResponse[SavingsGoalResponse],
    status_code=status.HTTP_201_CREATED,
    summary="Create a savings goal",
)
async def create_goal(
    payload: SavingsGoalCreate,
    auth: AuthContext = Depends(get_current_auth_context),
    service: SavingsService = Depends(_get_savings_service),
) -> APIResponse[SavingsGoalResponse]:
    """Create a savings goal target."""
    created = await service.create_goal(user_id=auth.user.id, payload=payload)
    return APIResponse(data=created)


@router.get(
    "/goals/{goal_id}",
    response_model=APIResponse[SavingsGoalResponse],
    summary="Get a single savings goal",
)
async def get_goal(
    goal_id: UUID,
    auth: AuthContext = Depends(get_current_auth_context),
    service: SavingsService = Depends(_get_savings_service),
) -> APIResponse[SavingsGoalResponse]:
    """Retrieve a user-owned savings goal."""
    goal = await service.get_goal(user_id=auth.user.id, goal_id=goal_id)
    return APIResponse(data=goal)


@router.patch(
    "/goals/{goal_id}",
    response_model=APIResponse[SavingsGoalResponse],
    summary="Update a savings goal",
)
async def update_goal(
    goal_id: UUID,
    payload: SavingsGoalUpdate,
    auth: AuthContext = Depends(get_current_auth_context),
    service: SavingsService = Depends(_get_savings_service),
) -> APIResponse[SavingsGoalResponse]:
    """Partially update a savings goal."""
    updated = await service.update_goal(
        user_id=auth.user.id,
        goal_id=goal_id,
        payload=payload,
    )
    return APIResponse(data=updated)


@router.delete(
    "/goals/{goal_id}",
    response_model=APIResponse[MessageResponse],
    summary="Delete a savings goal",
)
async def delete_goal(
    goal_id: UUID,
    auth: AuthContext = Depends(get_current_auth_context),
    service: SavingsService = Depends(_get_savings_service),
) -> APIResponse[MessageResponse]:
    """Delete a user-owned savings goal and its contribution history."""
    await service.delete_goal(user_id=auth.user.id, goal_id=goal_id)
    return APIResponse(data=MessageResponse(message="Savings goal deleted successfully."))


@router.post(
    "/goals/{goal_id}/contributions",
    response_model=APIResponse[GoalContributionResponse],
    status_code=status.HTTP_201_CREATED,
    summary="Add or withdraw savings goal contribution",
)
async def create_contribution(
    goal_id: UUID,
    payload: GoalContributionCreate,
    idempotency_key: str | None = Header(
        default=None, alias=IDEMPOTENCY_KEY_HEADER, max_length=128
    ),
    auth: AuthContext = Depends(get_current_auth_context),
    service: SavingsService = Depends(_get_savings_service),
) -> JSONResponse:
    """Record commitment contribution or execute linked core account transfer."""
    contrib, is_replay = await service.record_contribution(
        user_id=auth.user.id,
        goal_id=goal_id,
        payload=payload,
        idempotency_key=idempotency_key,
    )
    envelope: APIResponse[GoalContributionResponse] = APIResponse(
        data=contrib,
        message="Idempotent replay" if is_replay else "Contribution recorded successfully.",
    )
    return JSONResponse(
        status_code=status.HTTP_200_OK if is_replay else status.HTTP_201_CREATED,
        content=envelope.model_dump(mode="json"),
    )


@router.get(
    "/goals/{goal_id}/contributions",
    response_model=PaginatedResponse[GoalContributionResponse],
    summary="List contribution history for a savings goal",
)
async def list_contributions(
    goal_id: UUID,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    auth: AuthContext = Depends(get_current_auth_context),
    service: SavingsService = Depends(_get_savings_service),
) -> PaginatedResponse[GoalContributionResponse]:
    """List historical contributions for a savings goal."""
    items, total = await service.list_contributions(
        user_id=auth.user.id,
        goal_id=goal_id,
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
        ),
    )


@router.get(
    "/goals/{goal_id}/progress",
    response_model=APIResponse[GoalProgressResponse],
    summary="Get detailed savings goal progress and projections",
)
async def get_goal_progress(
    goal_id: UUID,
    auth: AuthContext = Depends(get_current_auth_context),
    service: SavingsService = Depends(_get_savings_service),
) -> APIResponse[GoalProgressResponse]:
    """Return remaining amount, required monthly contribution, and completion ETA."""
    progress = await service.get_progress(user_id=auth.user.id, goal_id=goal_id)
    return APIResponse(data=progress)
