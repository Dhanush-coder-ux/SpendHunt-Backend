"""Financial accounts REST endpoints (/api/v1/accounts/*)."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, status
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import DEFAULT_PAGE_SIZE, IDEMPOTENCY_KEY_HEADER, MAX_PAGE_SIZE
from app.core.responses import APIResponse, PaginatedResponse, PaginationMeta
from app.dependencies import AuthContext, get_current_auth_context, get_db, rate_limit
from app.modules.accounts.schemas import (
    AccountBalanceResponse,
    AccountCreate,
    AccountResponse,
    AccountStatusLiteral,
    AccountTypeLiteral,
    AccountUpdate,
)
from app.modules.accounts.service import AccountService, BalanceService
from app.modules.authentication.schemas import MessageResponse
from app.modules.transactions.schemas import TransactionResponse
from app.modules.transactions.service import TransactionService

router = APIRouter(prefix="/accounts", tags=["Accounts"])


def _get_account_service(db: AsyncSession = Depends(get_db)) -> AccountService:
    return AccountService(session=db)


def _get_balance_service(db: AsyncSession = Depends(get_db)) -> BalanceService:
    return BalanceService(session=db)


def _get_tx_service(db: AsyncSession = Depends(get_db)) -> TransactionService:
    return TransactionService(session=db)


@router.get(
    "",
    response_model=PaginatedResponse[AccountResponse],
    summary="List authenticated user's financial accounts",
)
async def list_accounts(
    account_status: AccountStatusLiteral | None = Query(default=None, alias="status"),
    account_type: AccountTypeLiteral | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    auth: AuthContext = Depends(get_current_auth_context),
    service: AccountService = Depends(_get_account_service),
) -> PaginatedResponse[AccountResponse]:
    """List accounts belonging strictly to the authenticated user."""
    items, total = await service.list_accounts(
        user_id=auth.user.id,
        status=account_status,
        account_type=account_type,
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
    response_model=APIResponse[AccountResponse],
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(rate_limit(scope="account_create", limit=30, window_seconds=60))],
    summary="Create a financial account",
)
async def create_account(
    payload: AccountCreate,
    idempotency_key: str | None = Header(
        default=None, alias=IDEMPOTENCY_KEY_HEADER, max_length=128
    ),
    auth: AuthContext = Depends(get_current_auth_context),
    service: AccountService = Depends(_get_account_service),
) -> JSONResponse:
    """Create account, ledger account, and opening balance entry atomically."""
    account, is_replay = await service.create_account(
        user_id=auth.user.id,
        payload=payload,
        idempotency_key=idempotency_key,
    )
    envelope: APIResponse[AccountResponse] = APIResponse(
        data=account,
        message="Idempotent replay" if is_replay else "Account created successfully.",
    )
    return JSONResponse(
        status_code=status.HTTP_200_OK if is_replay else status.HTTP_201_CREATED,
        content=envelope.model_dump(mode="json"),
    )


@router.get(
    "/{account_id}",
    response_model=APIResponse[AccountResponse],
    summary="Get financial account details",
)
async def get_account(
    account_id: UUID,
    auth: AuthContext = Depends(get_current_auth_context),
    service: AccountService = Depends(_get_account_service),
) -> APIResponse[AccountResponse]:
    """Fetch a financial account owned by the authenticated user."""
    account = await service.get_account(user_id=auth.user.id, account_id=account_id)
    return APIResponse(data=account)


@router.patch(
    "/{account_id}",
    response_model=APIResponse[AccountResponse],
    summary="Update or archive a financial account",
)
async def update_account(
    account_id: UUID,
    payload: AccountUpdate,
    auth: AuthContext = Depends(get_current_auth_context),
    service: AccountService = Depends(_get_account_service),
) -> APIResponse[AccountResponse]:
    """Update account metadata or transition account status (active/archived/closed)."""
    account = await service.update_account(
        user_id=auth.user.id,
        account_id=account_id,
        payload=payload,
    )
    return APIResponse(data=account)


@router.delete(
    "/{account_id}",
    response_model=APIResponse[MessageResponse],
    summary="Delete an unused financial account",
)
async def delete_account(
    account_id: UUID,
    auth: AuthContext = Depends(get_current_auth_context),
    service: AccountService = Depends(_get_account_service),
) -> APIResponse[MessageResponse]:
    """Delete account if unused; rejects deletion when financial history exists."""
    await service.delete_account(user_id=auth.user.id, account_id=account_id)
    return APIResponse(data=MessageResponse(message="Account deleted successfully."))


@router.get(
    "/{account_id}/balance",
    response_model=APIResponse[AccountBalanceResponse],
    summary="Get reconciled account balance against double-entry ledger",
)
async def get_account_balance(
    account_id: UUID,
    auth: AuthContext = Depends(get_current_auth_context),
    service: BalanceService = Depends(_get_balance_service),
) -> APIResponse[AccountBalanceResponse]:
    """Return transactional balance projection, liability, and ledger reconciliation status."""
    balance = await service.get_reconciled_balance(user_id=auth.user.id, account_id=account_id)
    return APIResponse(data=balance)


@router.get(
    "/{account_id}/transactions",
    response_model=PaginatedResponse[TransactionResponse],
    summary="Get paginated transactions for an account",
)
async def get_account_transactions(
    account_id: UUID,
    transaction_type: Literal["income", "expense", "transfer"] | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    auth: AuthContext = Depends(get_current_auth_context),
    tx_service: TransactionService = Depends(_get_tx_service),
) -> PaginatedResponse[TransactionResponse]:
    """Return transactions involving account_id belonging to the authenticated user."""
    items, total = await tx_service.list_transactions(
        user_id=auth.user.id,
        account_id=account_id,
        transaction_type=transaction_type,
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
