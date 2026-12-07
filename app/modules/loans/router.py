"""Loan and EMI REST endpoints (/api/v1/loans/*)."""

from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, status
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import DEFAULT_PAGE_SIZE, IDEMPOTENCY_KEY_HEADER, MAX_PAGE_SIZE
from app.core.responses import APIResponse, PaginatedResponse, PaginationMeta
from app.dependencies import AuthContext, get_current_auth_context, get_db
from app.modules.authentication.schemas import MessageResponse
from app.modules.loans.repayment_service import LoanRepaymentService
from app.modules.loans.schemas import (
    EMICalculationRequest,
    EMICalculationResponse,
    LoanCreate,
    LoanDetailResponse,
    LoanInstallmentResponse,
    LoanPaymentCreate,
    LoanPaymentResponse,
    LoanResponse,
    LoansOverviewResponse,
    LoanStatusLiteral,
    LoanTypeLiteral,
    LoanUpdate,
)
from app.modules.loans.service import LoanService

router = APIRouter(prefix="/loans", tags=["Loans & EMI"])


def _get_loan_service(db: AsyncSession = Depends(get_db)) -> LoanService:
    return LoanService(session=db)


def _get_repayment_service(db: AsyncSession = Depends(get_db)) -> LoanRepaymentService:
    return LoanRepaymentService(session=db)


@router.get(
    "/overview",
    response_model=APIResponse[LoansOverviewResponse],
    summary="Get active loans and monthly EMI overview",
)
async def get_loans_overview(
    currency: str = Query(default="INR", min_length=3, max_length=3),
    auth: AuthContext = Depends(get_current_auth_context),
    service: LoanService = Depends(_get_loan_service),
) -> APIResponse[LoansOverviewResponse]:
    overview = await service.get_overview(
        user_id=auth.user.id,
        currency=currency.strip().upper(),
    )
    return APIResponse(data=overview)


@router.post(
    "/calculate-emi",
    response_model=APIResponse[EMICalculationResponse],
    summary="Calculate EMI, amortization schedule, and optional prepayment savings",
)
async def calculate_emi_endpoint(
    payload: EMICalculationRequest,
    auth: AuthContext = Depends(get_current_auth_context),
) -> APIResponse[EMICalculationResponse]:
    _ = auth
    result = LoanService.calculate_emi_preview(payload)
    return APIResponse(data=result)


@router.get(
    "",
    response_model=PaginatedResponse[LoanResponse],
    summary="List loans with pagination and filters",
)
async def list_loans(
    loan_status: LoanStatusLiteral | None = Query(default=None, alias="status"),
    loan_type: LoanTypeLiteral | None = Query(default=None),
    currency: str | None = Query(default=None, min_length=3, max_length=3),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    auth: AuthContext = Depends(get_current_auth_context),
    service: LoanService = Depends(_get_loan_service),
) -> PaginatedResponse[LoanResponse]:
    items, total = await service.list_loans(
        user_id=auth.user.id,
        status=loan_status,
        loan_type=loan_type,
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
    response_model=APIResponse[LoanDetailResponse],
    status_code=status.HTTP_201_CREATED,
    summary="Create a new loan and generate its amortization schedule",
)
async def create_loan(
    payload: LoanCreate,
    auth: AuthContext = Depends(get_current_auth_context),
    service: LoanService = Depends(_get_loan_service),
) -> APIResponse[LoanDetailResponse]:
    created = await service.create_loan(user_id=auth.user.id, payload=payload)
    return APIResponse(data=created, message="Loan created")


@router.get(
    "/{loan_id}",
    response_model=APIResponse[LoanDetailResponse],
    summary="Get loan detail with amortization schedule and payments",
)
async def get_loan(
    loan_id: UUID,
    auth: AuthContext = Depends(get_current_auth_context),
    service: LoanService = Depends(_get_loan_service),
) -> APIResponse[LoanDetailResponse]:
    detail = await service.get_loan_detail(user_id=auth.user.id, loan_id=loan_id)
    return APIResponse(data=detail)


@router.patch(
    "/{loan_id}",
    response_model=APIResponse[LoanResponse],
    summary="Update loan metadata or status",
)
async def update_loan(
    loan_id: UUID,
    payload: LoanUpdate,
    auth: AuthContext = Depends(get_current_auth_context),
    service: LoanService = Depends(_get_loan_service),
) -> APIResponse[LoanResponse]:
    updated = await service.update_loan(user_id=auth.user.id, loan_id=loan_id, payload=payload)
    return APIResponse(data=updated, message="Loan updated")


@router.delete(
    "/{loan_id}",
    response_model=APIResponse[MessageResponse],
    summary="Delete a loan",
)
async def delete_loan(
    loan_id: UUID,
    auth: AuthContext = Depends(get_current_auth_context),
    service: LoanService = Depends(_get_loan_service),
) -> APIResponse[MessageResponse]:
    await service.delete_loan(user_id=auth.user.id, loan_id=loan_id)
    return APIResponse(data=MessageResponse(message="Loan deleted"))


@router.get(
    "/{loan_id}/schedule",
    response_model=APIResponse[list[LoanInstallmentResponse]],
    summary="Get full amortization schedule for a loan",
)
async def get_loan_schedule(
    loan_id: UUID,
    auth: AuthContext = Depends(get_current_auth_context),
    service: LoanService = Depends(_get_loan_service),
) -> APIResponse[list[LoanInstallmentResponse]]:
    rows = await service.get_schedule(user_id=auth.user.id, loan_id=loan_id)
    return APIResponse(data=rows)


@router.post(
    "/{loan_id}/payments",
    response_model=APIResponse[LoanPaymentResponse],
    status_code=status.HTTP_201_CREATED,
    summary="Record a loan EMI or prepayment (supports Idempotency-Key & optional cash debit)",
)
async def record_loan_payment(
    loan_id: UUID,
    payload: LoanPaymentCreate,
    idempotency_key: str | None = Header(default=None, alias=IDEMPOTENCY_KEY_HEADER),
    auth: AuthContext = Depends(get_current_auth_context),
    service: LoanRepaymentService = Depends(_get_repayment_service),
) -> JSONResponse:
    payment, is_replay = await service.record_payment(
        user_id=auth.user.id,
        loan_id=loan_id,
        payload=payload,
        idempotency_key=idempotency_key,
    )
    envelope: APIResponse[LoanPaymentResponse] = APIResponse(
        data=payment,
        message="Idempotent replay" if is_replay else "Loan payment recorded",
    )
    return JSONResponse(
        status_code=status.HTTP_200_OK if is_replay else status.HTTP_201_CREATED,
        content=envelope.model_dump(mode="json"),
    )


@router.get(
    "/{loan_id}/payments",
    response_model=APIResponse[list[LoanPaymentResponse]],
    summary="List recorded repayments for a loan",
)
async def list_loan_payments(
    loan_id: UUID,
    auth: AuthContext = Depends(get_current_auth_context),
    service: LoanService = Depends(_get_loan_service),
) -> APIResponse[list[LoanPaymentResponse]]:
    rows = await service.list_payments(user_id=auth.user.id, loan_id=loan_id)
    return APIResponse(data=rows)
