"""Financial Health Score REST endpoints (/api/v1/analytics/financial-health*)."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.responses import APIResponse
from app.dependencies import AuthContext, get_current_auth_context, get_db
from app.modules.financial_health.schemas import (
    FinancialHealthHistoryResponse,
    FinancialHealthResponse,
)
from app.modules.financial_health.service import FinancialHealthService

router = APIRouter(prefix="/analytics/financial-health", tags=["Analytics"])


def _get_health_service(db: AsyncSession = Depends(get_db)) -> FinancialHealthService:
    return FinancialHealthService(session=db)


@router.get(
    "",
    response_model=APIResponse[FinancialHealthResponse],
    summary="Compute transparent rule-based Financial Health Score",
)
async def get_financial_health(
    currency: str = Query(default="INR", min_length=3, max_length=3),
    auth: AuthContext = Depends(get_current_auth_context),
    service: FinancialHealthService = Depends(_get_health_service),
) -> APIResponse[FinancialHealthResponse]:
    result = await service.get_financial_health(
        user_id=auth.user.id,
        currency=currency.strip().upper(),
    )
    return APIResponse(data=result)


@router.get(
    "/history",
    response_model=APIResponse[FinancialHealthHistoryResponse],
    summary="Get historical monthly Financial Health Score snapshots",
)
async def get_financial_health_history(
    months: int = Query(default=6, ge=1, le=36),
    currency: str = Query(default="INR", min_length=3, max_length=3),
    auth: AuthContext = Depends(get_current_auth_context),
    service: FinancialHealthService = Depends(_get_health_service),
) -> APIResponse[FinancialHealthHistoryResponse]:
    result = await service.get_financial_health_history(
        user_id=auth.user.id,
        currency=currency.strip().upper(),
        months=months,
    )
    return APIResponse(data=result)
