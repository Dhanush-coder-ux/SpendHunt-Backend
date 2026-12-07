"""Transactions and Transfers REST endpoints (/api/v1/transactions/*)."""

from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, status
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import DEFAULT_PAGE_SIZE, IDEMPOTENCY_KEY_HEADER, MAX_PAGE_SIZE
from app.core.responses import APIResponse, PaginatedResponse, PaginationMeta
from app.dependencies import AuthContext, get_current_auth_context, get_db, rate_limit
from app.modules.categories.schemas import CategoryResponse
from app.modules.categories.service import CategoryService
from app.modules.transactions.schemas import (
    TransactionCreate,
    TransactionResponse,
    TransactionStatisticsResponse,
    TransactionSummaryResponse,
    TransactionUpdate,
    TransferCreate,
    TransferResponse,
)
from app.modules.transactions.service import TransactionService, TransferService

router = APIRouter(prefix="/transactions", tags=["Transactions"])


def _get_tx_service(db: AsyncSession = Depends(get_db)) -> TransactionService:
    return TransactionService(session=db)


def _get_transfer_service(db: AsyncSession = Depends(get_db)) -> TransferService:
    return TransferService(session=db)


def _get_category_service(db: AsyncSession = Depends(get_db)) -> CategoryService:
    return CategoryService(session=db)


@router.get(
    "",
    response_model=PaginatedResponse[TransactionResponse],
    summary="List transactions with filters, search, sorting, and pagination",
)
async def list_transactions(
    transaction_type: Literal["income", "expense", "transfer"] | None = Query(default=None),
    account_id: UUID | None = Query(default=None),
    category_id: UUID | None = Query(default=None),
    tx_status: Literal["posted", "reversed"] | None = Query(default=None, alias="status"),
    start_date: datetime | None = Query(default=None),
    end_date: datetime | None = Query(default=None),
    min_amount: Decimal | None = Query(default=None, ge=0.0),
    max_amount: Decimal | None = Query(default=None, ge=0.0),
    search: str | None = Query(default=None, max_length=100),
    sort_by: Literal["transaction_date", "amount", "created_at"] = Query(
        default="transaction_date"
    ),
    sort_order: Literal["asc", "desc"] = Query(default="desc"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    auth: AuthContext = Depends(get_current_auth_context),
    service: TransactionService = Depends(_get_tx_service),
) -> PaginatedResponse[TransactionResponse]:
    """List transactions belonging strictly to the authenticated user."""
    items, total = await service.list_transactions(
        user_id=auth.user.id,
        transaction_type=transaction_type,
        account_id=account_id,
        category_id=category_id,
        status=tx_status,
        start_date=start_date,
        end_date=end_date,
        min_amount=min_amount,
        max_amount=max_amount,
        search=search,
        sort_by=sort_by,
        sort_order=sort_order,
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
    response_model=APIResponse[TransactionResponse],
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(rate_limit(scope="tx_create", limit=60, window_seconds=60))],
    summary="Create an income or expense transaction",
)
async def create_transaction(
    payload: TransactionCreate,
    idempotency_key: str | None = Header(
        default=None, alias=IDEMPOTENCY_KEY_HEADER, max_length=128
    ),
    auth: AuthContext = Depends(get_current_auth_context),
    service: TransactionService = Depends(_get_tx_service),
) -> JSONResponse:
    """Create a validated income/expense transaction and post balanced ledger entries."""
    tx, is_replay = await service.create_transaction(
        user_id=auth.user.id,
        payload=payload,
        idempotency_key=idempotency_key,
    )
    envelope: APIResponse[TransactionResponse] = APIResponse(
        data=tx,
        message="Idempotent replay" if is_replay else "Transaction posted successfully.",
    )
    return JSONResponse(
        status_code=status.HTTP_200_OK if is_replay else status.HTTP_201_CREATED,
        content=envelope.model_dump(mode="json"),
    )


@router.post(
    "/transfer",
    response_model=APIResponse[TransferResponse],
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(rate_limit(scope="tx_transfer", limit=30, window_seconds=60))],
    summary="Execute atomic inter-account transfer",
)
async def create_transfer(
    payload: TransferCreate,
    idempotency_key: str | None = Header(
        default=None, alias=IDEMPOTENCY_KEY_HEADER, max_length=128
    ),
    auth: AuthContext = Depends(get_current_auth_context),
    service: TransferService = Depends(_get_transfer_service),
) -> JSONResponse:
    """Atomically debit source, credit destination, and post balanced double-entry transfer."""
    transfer, is_replay = await service.execute_transfer(
        user_id=auth.user.id,
        payload=payload,
        idempotency_key=idempotency_key,
    )
    envelope: APIResponse[TransferResponse] = APIResponse(
        data=transfer,
        message="Idempotent replay" if is_replay else "Transfer completed successfully.",
    )
    return JSONResponse(
        status_code=status.HTTP_200_OK if is_replay else status.HTTP_201_CREATED,
        content=envelope.model_dump(mode="json"),
    )


@router.get(
    "/summary",
    response_model=APIResponse[TransactionSummaryResponse],
    summary="Get transaction income/expense/cashflow summary",
)
async def get_transaction_summary(
    currency: str = Query(default="INR", min_length=3, max_length=3),
    start_date: datetime | None = Query(default=None),
    end_date: datetime | None = Query(default=None),
    account_id: UUID | None = Query(default=None),
    auth: AuthContext = Depends(get_current_auth_context),
    service: TransactionService = Depends(_get_tx_service),
) -> APIResponse[TransactionSummaryResponse]:
    """Compute income, expense, and net cash flow totals excluding internal transfers."""
    summary = await service.get_summary(
        user_id=auth.user.id,
        currency=currency.strip().upper(),
        start_date=start_date,
        end_date=end_date,
        account_id=account_id,
    )
    return APIResponse(data=summary)


@router.get(
    "/categories",
    response_model=APIResponse[list[CategoryResponse]],
    summary="List transaction categories",
)
async def list_transaction_categories(
    category_type: Literal["income", "expense"] | None = Query(default=None),
    auth: AuthContext = Depends(get_current_auth_context),
    cat_service: CategoryService = Depends(_get_category_service),
) -> APIResponse[list[CategoryResponse]]:
    """List accessible transaction categories."""
    categories = await cat_service.list_categories(
        user_id=auth.user.id,
        category_type=category_type,
    )
    return APIResponse(data=categories)


@router.get(
    "/statistics",
    response_model=APIResponse[TransactionStatisticsResponse],
    summary="Get transaction averages, maximums, and category statistics",
)
async def get_transaction_statistics(
    currency: str = Query(default="INR", min_length=3, max_length=3),
    start_date: datetime | None = Query(default=None),
    end_date: datetime | None = Query(default=None),
    auth: AuthContext = Depends(get_current_auth_context),
    service: TransactionService = Depends(_get_tx_service),
) -> APIResponse[TransactionStatisticsResponse]:
    """Compute averages, largest entries, and category spending/income breakdowns."""
    stats = await service.get_statistics(
        user_id=auth.user.id,
        currency=currency.strip().upper(),
        start_date=start_date,
        end_date=end_date,
    )
    return APIResponse(data=stats)


@router.get(
    "/{transaction_id}",
    response_model=APIResponse[TransactionResponse],
    summary="Get transaction by ID",
)
async def get_transaction(
    transaction_id: UUID,
    auth: AuthContext = Depends(get_current_auth_context),
    service: TransactionService = Depends(_get_tx_service),
) -> APIResponse[TransactionResponse]:
    """Fetch a single transaction owned by the authenticated user."""
    tx = await service.get_transaction(user_id=auth.user.id, transaction_id=transaction_id)
    return APIResponse(data=tx)


@router.patch(
    "/{transaction_id}",
    response_model=APIResponse[TransactionResponse],
    summary="Update transaction (with reversal + reposting on amount changes)",
)
async def update_transaction(
    transaction_id: UUID,
    payload: TransactionUpdate,
    auth: AuthContext = Depends(get_current_auth_context),
    service: TransactionService = Depends(_get_tx_service),
) -> APIResponse[TransactionResponse]:
    """Update transaction details; amount edits create immutable reversal + fresh posting."""
    tx = await service.update_transaction(
        user_id=auth.user.id,
        transaction_id=transaction_id,
        payload=payload,
    )
    return APIResponse(data=tx)


@router.delete(
    "/{transaction_id}",
    response_model=APIResponse[TransactionResponse],
    summary="Reverse a posted transaction",
)
async def delete_or_reverse_transaction(
    transaction_id: UUID,
    auth: AuthContext = Depends(get_current_auth_context),
    service: TransactionService = Depends(_get_tx_service),
) -> APIResponse[TransactionResponse]:
    """Reverse a posted transaction via balanced reversal journal entry."""
    tx = await service.reverse_transaction(user_id=auth.user.id, transaction_id=transaction_id)
    return APIResponse(data=tx, message="Transaction reversed successfully.")
