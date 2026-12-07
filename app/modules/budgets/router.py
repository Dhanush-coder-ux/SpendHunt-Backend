"""Budget management REST endpoints (/api/v1/budgets/*)."""

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE
from app.core.responses import APIResponse, PaginatedResponse, PaginationMeta
from app.dependencies import AuthContext, get_current_auth_context, get_db
from app.modules.authentication.schemas import MessageResponse
from app.modules.budgets.schemas import (
    BudgetAllocationCreate,
    BudgetAllocationUpdate,
    BudgetAnalyticsResponse,
    BudgetCreate,
    BudgetResponse,
    BudgetsOverviewResponse,
    BudgetStatusLiteral,
    BudgetUpdate,
)
from app.modules.budgets.service import BudgetService
from app.modules.transactions.repository import TransactionRepository
from app.modules.transactions.schemas import TransactionResponse

router = APIRouter(prefix="/budgets", tags=["Budgets"])


def _get_budget_service(db: AsyncSession = Depends(get_db)) -> BudgetService:
    return BudgetService(session=db)


@router.get(
    "/overview",
    response_model=APIResponse[BudgetsOverviewResponse],
    summary="Get deduplicated overview across active budgets",
)
async def get_budgets_overview(
    currency: str = Query(default="INR", min_length=3, max_length=3),
    auth: AuthContext = Depends(get_current_auth_context),
    service: BudgetService = Depends(_get_budget_service),
) -> APIResponse[BudgetsOverviewResponse]:
    """Return deduplicated utilization across all active user budgets."""
    overview = await service.get_overview(
        user_id=auth.user.id,
        currency=currency.strip().upper(),
    )
    return APIResponse(data=overview)


@router.get(
    "",
    response_model=PaginatedResponse[BudgetResponse],
    summary="List budgets with pagination and date filtering",
)
async def list_budgets(
    budget_status: BudgetStatusLiteral | None = Query(default=None, alias="status"),
    currency: str | None = Query(default=None, min_length=3, max_length=3),
    active_on: datetime | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    auth: AuthContext = Depends(get_current_auth_context),
    service: BudgetService = Depends(_get_budget_service),
) -> PaginatedResponse[BudgetResponse]:
    """List user-owned budgets with calculated spending from posted transactions."""
    items, total = await service.list_budgets(
        user_id=auth.user.id,
        status=budget_status,
        currency=currency.strip().upper() if currency else None,
        active_on=active_on,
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
    "",
    response_model=APIResponse[BudgetResponse],
    status_code=status.HTTP_201_CREATED,
    summary="Create a spending budget",
)
async def create_budget(
    payload: BudgetCreate,
    auth: AuthContext = Depends(get_current_auth_context),
    service: BudgetService = Depends(_get_budget_service),
) -> APIResponse[BudgetResponse]:
    """Create a budget with optional category allocations."""
    created = await service.create_budget(user_id=auth.user.id, payload=payload)
    return APIResponse(data=created)


@router.get(
    "/{budget_id}",
    response_model=APIResponse[BudgetResponse],
    summary="Get a single budget",
)
async def get_budget(
    budget_id: UUID,
    auth: AuthContext = Depends(get_current_auth_context),
    service: BudgetService = Depends(_get_budget_service),
) -> APIResponse[BudgetResponse]:
    """Retrieve a user-owned budget with live spending metrics."""
    budget = await service.get_budget(user_id=auth.user.id, budget_id=budget_id)
    return APIResponse(data=budget)


@router.patch(
    "/{budget_id}",
    response_model=APIResponse[BudgetResponse],
    summary="Update a budget",
)
async def update_budget(
    budget_id: UUID,
    payload: BudgetUpdate,
    auth: AuthContext = Depends(get_current_auth_context),
    service: BudgetService = Depends(_get_budget_service),
) -> APIResponse[BudgetResponse]:
    """Partially update budget settings."""
    updated = await service.update_budget(
        user_id=auth.user.id,
        budget_id=budget_id,
        payload=payload,
    )
    return APIResponse(data=updated)


@router.delete(
    "/{budget_id}",
    response_model=APIResponse[MessageResponse],
    summary="Delete a budget",
)
async def delete_budget(
    budget_id: UUID,
    auth: AuthContext = Depends(get_current_auth_context),
    service: BudgetService = Depends(_get_budget_service),
) -> APIResponse[MessageResponse]:
    """Delete a user-owned budget."""
    await service.delete_budget(user_id=auth.user.id, budget_id=budget_id)
    return APIResponse(data=MessageResponse(message="Budget deleted successfully."))


@router.get(
    "/{budget_id}/analytics",
    response_model=APIResponse[BudgetAnalyticsResponse],
    summary="Get budget analytics and previous-period comparison",
)
async def get_budget_analytics(
    budget_id: UUID,
    auth: AuthContext = Depends(get_current_auth_context),
    service: BudgetService = Depends(_get_budget_service),
) -> APIResponse[BudgetAnalyticsResponse]:
    """Compare current budget spending against the prior equal-length period."""
    analytics = await service.get_budget_analytics(
        user_id=auth.user.id,
        budget_id=budget_id,
    )
    return APIResponse(data=analytics)


@router.get(
    "/{budget_id}/transactions",
    response_model=PaginatedResponse[TransactionResponse],
    summary="List eligible transactions for a budget",
)
async def get_budget_transactions(
    budget_id: UUID,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    auth: AuthContext = Depends(get_current_auth_context),
    db: AsyncSession = Depends(get_db),
    service: BudgetService = Depends(_get_budget_service),
) -> PaginatedResponse[TransactionResponse]:
    """List posted expense transactions counted under this budget."""
    rows, total = await service.list_budget_transactions(
        user_id=auth.user.id,
        budget_id=budget_id,
        page=page,
        page_size=page_size,
    )
    tx_repo = TransactionRepository(db)
    dtos: list[TransactionResponse] = []
    for tx in rows:
        enriched = await tx_repo.get_enriched_by_id(transaction_id=tx.id, user_id=auth.user.id)
        if enriched is not None:
            dtos.append(enriched)
    total_pages = max(1, (total + page_size - 1) // page_size)
    return PaginatedResponse(
        data=dtos,
        meta=PaginationMeta(
            page=page,
            page_size=page_size,
            total_items=total,
            total_pages=total_pages,
        ),
    )


@router.post(
    "/{budget_id}/categories",
    response_model=APIResponse[BudgetResponse],
    status_code=status.HTTP_201_CREATED,
    summary="Add category allocation to a budget",
)
async def add_budget_category(
    budget_id: UUID,
    payload: BudgetAllocationCreate,
    auth: AuthContext = Depends(get_current_auth_context),
    service: BudgetService = Depends(_get_budget_service),
) -> APIResponse[BudgetResponse]:
    """Add a category spending limit to an existing budget."""
    updated = await service.add_category_allocation(
        user_id=auth.user.id,
        budget_id=budget_id,
        payload=payload,
    )
    return APIResponse(data=updated)


@router.patch(
    "/{budget_id}/categories/{allocation_id}",
    response_model=APIResponse[BudgetResponse],
    summary="Update category allocation inside a budget",
)
async def update_budget_category(
    budget_id: UUID,
    allocation_id: UUID,
    payload: BudgetAllocationUpdate,
    auth: AuthContext = Depends(get_current_auth_context),
    service: BudgetService = Depends(_get_budget_service),
) -> APIResponse[BudgetResponse]:
    """Update allocated amount for a category within a budget."""
    updated = await service.update_category_allocation(
        user_id=auth.user.id,
        budget_id=budget_id,
        allocation_id=allocation_id,
        payload=payload,
    )
    return APIResponse(data=updated)


@router.delete(
    "/{budget_id}/categories/{allocation_id}",
    response_model=APIResponse[BudgetResponse],
    summary="Remove category allocation from a budget",
)
async def delete_budget_category(
    budget_id: UUID,
    allocation_id: UUID,
    auth: AuthContext = Depends(get_current_auth_context),
    service: BudgetService = Depends(_get_budget_service),
) -> APIResponse[BudgetResponse]:
    """Remove a category allocation from a budget."""
    updated = await service.delete_category_allocation(
        user_id=auth.user.id,
        budget_id=budget_id,
        allocation_id=allocation_id,
    )
    return APIResponse(data=updated)
