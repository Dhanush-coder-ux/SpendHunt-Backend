"""Forecasting REST endpoints (/api/v1/analytics/forecast*)."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.responses import APIResponse
from app.dependencies import AuthContext, get_current_auth_context, get_db
from app.modules.forecasting.schemas import (
    ExpenseForecastResponse,
    FinancialForecastResponse,
    ForecastMethodLiteral,
    SavingsForecastResponse,
    ScenarioSimulationRequest,
    ScenarioSimulationResponse,
)
from app.modules.forecasting.service import ForecastingService

router = APIRouter(prefix="/analytics/forecast", tags=["Analytics"])


def _get_forecast_service(db: AsyncSession = Depends(get_db)) -> ForecastingService:
    return ForecastingService(session=db)


@router.get(
    "",
    response_model=APIResponse[FinancialForecastResponse],
    summary="Get deterministic income, expense, savings, and obligation forecast",
)
async def get_financial_forecast(
    months_ahead: int = Query(default=3, ge=1, le=24),
    method: ForecastMethodLiteral = Query(default="exponential_smoothing"),
    currency: str = Query(default="INR", min_length=3, max_length=3),
    auth: AuthContext = Depends(get_current_auth_context),
    service: ForecastingService = Depends(_get_forecast_service),
) -> APIResponse[FinancialForecastResponse]:
    result = await service.get_financial_forecast(
        user_id=auth.user.id,
        currency=currency.strip().upper(),
        months_ahead=months_ahead,
        method=method,
    )
    return APIResponse(data=result)


@router.get(
    "/expenses",
    response_model=APIResponse[ExpenseForecastResponse],
    summary="Get monthly and category-level expense forecast",
)
async def get_expense_forecast(
    months_ahead: int = Query(default=3, ge=1, le=24),
    method: ForecastMethodLiteral = Query(default="exponential_smoothing"),
    currency: str = Query(default="INR", min_length=3, max_length=3),
    auth: AuthContext = Depends(get_current_auth_context),
    service: ForecastingService = Depends(_get_forecast_service),
) -> APIResponse[ExpenseForecastResponse]:
    result = await service.get_expense_forecast(
        user_id=auth.user.id,
        currency=currency.strip().upper(),
        months_ahead=months_ahead,
        method=method,
    )
    return APIResponse(data=result)


@router.get(
    "/savings",
    response_model=APIResponse[SavingsForecastResponse],
    summary="Get projected monthly savings capacity and goal completion estimates",
)
async def get_savings_forecast(
    currency: str = Query(default="INR", min_length=3, max_length=3),
    auth: AuthContext = Depends(get_current_auth_context),
    service: ForecastingService = Depends(_get_forecast_service),
) -> APIResponse[SavingsForecastResponse]:
    result = await service.get_savings_forecast(
        user_id=auth.user.id,
        currency=currency.strip().upper(),
    )
    return APIResponse(data=result)


@router.post(
    "/scenario",
    response_model=APIResponse[ScenarioSimulationResponse],
    summary="Simulate what-if spending cuts, income changes, and extra debt repayments",
)
async def simulate_forecast_scenario(
    payload: ScenarioSimulationRequest,
    auth: AuthContext = Depends(get_current_auth_context),
    service: ForecastingService = Depends(_get_forecast_service),
) -> APIResponse[ScenarioSimulationResponse]:
    result = await service.simulate_scenario(user_id=auth.user.id, payload=payload)
    return APIResponse(data=result)
