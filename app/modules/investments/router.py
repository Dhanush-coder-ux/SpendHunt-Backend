"""Investment portfolio REST endpoints (/api/v1/investments/*)."""

from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE
from app.core.responses import APIResponse, PaginatedResponse, PaginationMeta
from app.dependencies import AuthContext, get_current_auth_context, get_db
from app.modules.authentication.schemas import MessageResponse
from app.modules.investments.schemas import (
    AssetTypeLiteral,
    InvestmentCreate,
    InvestmentDetailResponse,
    InvestmentResponse,
    InvestmentStatusLiteral,
    InvestmentTransactionCreate,
    InvestmentTransactionResponse,
    InvestmentUpdate,
    InvestmentValuationCreate,
    InvestmentValuationResponse,
    PortfolioAllocationResponse,
    PortfolioPerformanceResponse,
    PortfolioSummaryResponse,
)
from app.modules.investments.service import InvestmentService

router = APIRouter(prefix="/investments", tags=["Investments"])


def _get_investment_service(db: AsyncSession = Depends(get_db)) -> InvestmentService:
    return InvestmentService(session=db)


@router.get(
    "/portfolio",
    response_model=APIResponse[PortfolioSummaryResponse],
    summary="Get investment portfolio summary and unrealized/realized P&L",
)
async def get_portfolio_summary(
    currency: str = Query(default="INR", min_length=3, max_length=3),
    auth: AuthContext = Depends(get_current_auth_context),
    service: InvestmentService = Depends(_get_investment_service),
) -> APIResponse[PortfolioSummaryResponse]:
    summary = await service.get_portfolio_summary(
        user_id=auth.user.id,
        currency=currency.strip().upper(),
    )
    return APIResponse(data=summary)


@router.get(
    "/allocation",
    response_model=APIResponse[PortfolioAllocationResponse],
    summary="Get asset allocation breakdown across active holdings",
)
async def get_portfolio_allocation(
    currency: str = Query(default="INR", min_length=3, max_length=3),
    auth: AuthContext = Depends(get_current_auth_context),
    service: InvestmentService = Depends(_get_investment_service),
) -> APIResponse[PortfolioAllocationResponse]:
    allocation = await service.get_asset_allocation(
        user_id=auth.user.id,
        currency=currency.strip().upper(),
    )
    return APIResponse(data=allocation)


@router.get(
    "/performance",
    response_model=APIResponse[PortfolioPerformanceResponse],
    summary="Get portfolio historical valuation trajectory",
)
async def get_portfolio_performance(
    currency: str = Query(default="INR", min_length=3, max_length=3),
    auth: AuthContext = Depends(get_current_auth_context),
    service: InvestmentService = Depends(_get_investment_service),
) -> APIResponse[PortfolioPerformanceResponse]:
    performance = await service.get_portfolio_performance(
        user_id=auth.user.id,
        currency=currency.strip().upper(),
    )
    return APIResponse(data=performance)


@router.get(
    "",
    response_model=PaginatedResponse[InvestmentResponse],
    summary="List investment holdings",
)
async def list_investments(
    asset_type: AssetTypeLiteral | None = Query(default=None),
    inv_status: InvestmentStatusLiteral | None = Query(default=None, alias="status"),
    currency: str | None = Query(default=None, min_length=3, max_length=3),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    auth: AuthContext = Depends(get_current_auth_context),
    service: InvestmentService = Depends(_get_investment_service),
) -> PaginatedResponse[InvestmentResponse]:
    items, total = await service.list_investments(
        user_id=auth.user.id,
        asset_type=asset_type,
        status=inv_status,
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
    response_model=APIResponse[InvestmentResponse],
    status_code=status.HTTP_201_CREATED,
    summary="Create a new investment holding",
)
async def create_investment(
    payload: InvestmentCreate,
    auth: AuthContext = Depends(get_current_auth_context),
    service: InvestmentService = Depends(_get_investment_service),
) -> APIResponse[InvestmentResponse]:
    created = await service.create_investment(user_id=auth.user.id, payload=payload)
    return APIResponse(data=created, message="Investment created")


@router.get(
    "/{investment_id}",
    response_model=APIResponse[InvestmentDetailResponse],
    summary="Get investment detail with transactions and valuation history",
)
async def get_investment(
    investment_id: UUID,
    auth: AuthContext = Depends(get_current_auth_context),
    service: InvestmentService = Depends(_get_investment_service),
) -> APIResponse[InvestmentDetailResponse]:
    detail = await service.get_investment_detail(
        user_id=auth.user.id,
        investment_id=investment_id,
    )
    return APIResponse(data=detail)


@router.patch(
    "/{investment_id}",
    response_model=APIResponse[InvestmentResponse],
    summary="Update investment holding metadata or status",
)
async def update_investment(
    investment_id: UUID,
    payload: InvestmentUpdate,
    auth: AuthContext = Depends(get_current_auth_context),
    service: InvestmentService = Depends(_get_investment_service),
) -> APIResponse[InvestmentResponse]:
    updated = await service.update_investment(
        user_id=auth.user.id,
        investment_id=investment_id,
        payload=payload,
    )
    return APIResponse(data=updated, message="Investment updated")


@router.delete(
    "/{investment_id}",
    response_model=APIResponse[MessageResponse],
    summary="Archive an investment holding",
)
async def delete_investment(
    investment_id: UUID,
    auth: AuthContext = Depends(get_current_auth_context),
    service: InvestmentService = Depends(_get_investment_service),
) -> APIResponse[MessageResponse]:
    await service.delete_investment(user_id=auth.user.id, investment_id=investment_id)
    return APIResponse(data=MessageResponse(message="Investment archived"))


@router.post(
    "/{investment_id}/transactions",
    response_model=APIResponse[InvestmentTransactionResponse],
    status_code=status.HTTP_201_CREATED,
    summary="Record a buy, sell, SIP, dividend, split, or adjustment event",
)
async def add_investment_transaction(
    investment_id: UUID,
    payload: InvestmentTransactionCreate,
    auth: AuthContext = Depends(get_current_auth_context),
    service: InvestmentService = Depends(_get_investment_service),
) -> APIResponse[InvestmentTransactionResponse]:
    tx = await service.record_transaction(
        user_id=auth.user.id,
        investment_id=investment_id,
        payload=payload,
    )
    return APIResponse(data=tx, message="Investment transaction recorded")


@router.get(
    "/{investment_id}/transactions",
    response_model=APIResponse[list[InvestmentTransactionResponse]],
    summary="List transactions for an investment holding",
)
async def list_investment_transactions(
    investment_id: UUID,
    auth: AuthContext = Depends(get_current_auth_context),
    service: InvestmentService = Depends(_get_investment_service),
) -> APIResponse[list[InvestmentTransactionResponse]]:
    rows = await service.list_transactions(
        user_id=auth.user.id,
        investment_id=investment_id,
    )
    return APIResponse(data=rows)


@router.post(
    "/{investment_id}/valuations",
    response_model=APIResponse[InvestmentValuationResponse],
    status_code=status.HTTP_201_CREATED,
    summary="Record a manual or market-provider valuation snapshot",
)
async def add_investment_valuation(
    investment_id: UUID,
    payload: InvestmentValuationCreate,
    auth: AuthContext = Depends(get_current_auth_context),
    service: InvestmentService = Depends(_get_investment_service),
) -> APIResponse[InvestmentValuationResponse]:
    valuation = await service.record_valuation(
        user_id=auth.user.id,
        investment_id=investment_id,
        payload=payload,
    )
    return APIResponse(data=valuation, message="Investment valuation recorded")


@router.get(
    "/{investment_id}/valuations",
    response_model=APIResponse[list[InvestmentValuationResponse]],
    summary="List historical valuation snapshots for an investment holding",
)
async def list_investment_valuations(
    investment_id: UUID,
    auth: AuthContext = Depends(get_current_auth_context),
    service: InvestmentService = Depends(_get_investment_service),
) -> APIResponse[list[InvestmentValuationResponse]]:
    rows = await service.list_valuations(
        user_id=auth.user.id,
        investment_id=investment_id,
    )
    return APIResponse(data=rows)
