"""Financial Insights REST endpoints (/api/v1/insights/*)."""

from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE
from app.core.responses import APIResponse, PaginatedResponse, PaginationMeta
from app.dependencies import AuthContext, get_current_auth_context, get_db
from app.modules.insights.schemas import InsightResponse, InsightStatusLiteral
from app.modules.insights.service import FinancialInsightsService

router = APIRouter(prefix="/insights", tags=["Financial Insights"])


def _get_insights_service(db: AsyncSession = Depends(get_db)) -> FinancialInsightsService:
    return FinancialInsightsService(session=db)


@router.get(
    "",
    response_model=PaginatedResponse[InsightResponse],
    summary="List evidence-backed financial insights",
)
async def list_insights(
    insight_status: InsightStatusLiteral | None = Query(default=None, alias="status"),
    insight_type: str | None = Query(default=None, max_length=64),
    currency: str = Query(default="INR", min_length=3, max_length=3),
    refresh: bool = Query(default=True),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    auth: AuthContext = Depends(get_current_auth_context),
    service: FinancialInsightsService = Depends(_get_insights_service),
) -> PaginatedResponse[InsightResponse]:
    items, total = await service.list_insights(
        user_id=auth.user.id,
        currency=currency.strip().upper(),
        status=insight_status,
        insight_type=insight_type,
        refresh=refresh,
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


@router.get(
    "/{insight_id}",
    response_model=APIResponse[InsightResponse],
    summary="Get a single financial insight",
)
async def get_insight(
    insight_id: UUID,
    auth: AuthContext = Depends(get_current_auth_context),
    service: FinancialInsightsService = Depends(_get_insights_service),
) -> APIResponse[InsightResponse]:
    row = await service.get_insight(user_id=auth.user.id, insight_id=insight_id)
    return APIResponse(data=row)


@router.patch(
    "/{insight_id}/read",
    response_model=APIResponse[InsightResponse],
    summary="Mark a financial insight as read",
)
async def mark_insight_read(
    insight_id: UUID,
    auth: AuthContext = Depends(get_current_auth_context),
    service: FinancialInsightsService = Depends(_get_insights_service),
) -> APIResponse[InsightResponse]:
    row = await service.mark_read(user_id=auth.user.id, insight_id=insight_id)
    return APIResponse(data=row, message="Insight marked as read")
