"""Investment portfolio business logic, cost-basis accounting, and analytics."""

from collections import defaultdict
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import MONEY_QUANTIZE
from app.core.logging import get_logger
from app.integrations.market_data.base import MarketDataProvider
from app.integrations.market_data.providers import get_market_data_provider
from app.modules.analytics.cache import invalidate_analytics_for_user
from app.modules.audit.service import AuditService
from app.modules.investments.exceptions import (
    InvestmentNotFoundError,
    InvestmentQuantityError,
    InvestmentValidationError,
)
from app.modules.investments.models import (
    Investment,
    InvestmentTransaction,
    InvestmentValuation,
)
from app.modules.investments.repository import InvestmentRepository
from app.modules.investments.schemas import (
    AssetAllocationItem,
    AssetTypeLiteral,
    InvestmentCreate,
    InvestmentDetailResponse,
    InvestmentResponse,
    InvestmentTransactionCreate,
    InvestmentTransactionResponse,
    InvestmentUpdate,
    InvestmentValuationCreate,
    InvestmentValuationResponse,
    PortfolioAllocationResponse,
    PortfolioCurrencyBreakdown,
    PortfolioPerformancePoint,
    PortfolioPerformanceResponse,
    PortfolioSummaryResponse,
)
from app.modules.investments.valuation_service import (
    record_valuation_snapshot,
    refresh_investment_from_market_provider,
)

logger = get_logger(__name__)

_QTY_QUANTIZE = Decimal("0.000001")
_PRICE_QUANTIZE = Decimal("0.0001")
_ZERO_MONEY = Decimal("0.00")


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def compute_investment_metrics(investment: Investment) -> dict[str, Decimal]:
    """Compute unrealized P&L, return percentage, total P&L, and current unit price."""
    invested = Decimal(investment.invested_amount).quantize(MONEY_QUANTIZE, rounding=ROUND_HALF_UP)
    current = Decimal(investment.current_value).quantize(MONEY_QUANTIZE, rounding=ROUND_HALF_UP)
    realized = Decimal(investment.realized_pnl).quantize(MONEY_QUANTIZE, rounding=ROUND_HALF_UP)
    qty = Decimal(investment.quantity)

    unrealized = (current - invested).quantize(MONEY_QUANTIZE, rounding=ROUND_HALF_UP)
    unrealized_pct = (
        ((unrealized / invested) * Decimal("100")).quantize(MONEY_QUANTIZE, rounding=ROUND_HALF_UP)
        if invested > _ZERO_MONEY
        else _ZERO_MONEY
    )
    total_pnl = (unrealized + realized).quantize(MONEY_QUANTIZE, rounding=ROUND_HALF_UP)
    current_unit_price = (
        (current / qty).quantize(_PRICE_QUANTIZE, rounding=ROUND_HALF_UP)
        if qty > Decimal("0")
        else Decimal("0.0000")
    )
    return {
        "unrealized_pnl": unrealized,
        "unrealized_pnl_pct": unrealized_pct,
        "total_pnl": total_pnl,
        "current_unit_price": current_unit_price,
    }


def _to_investment_response(investment: Investment) -> InvestmentResponse:
    metrics = compute_investment_metrics(investment)
    return InvestmentResponse(
        id=investment.id,
        user_id=investment.user_id,
        name=investment.name,
        asset_type=investment.asset_type,
        symbol=investment.symbol,
        quantity=investment.quantity,
        average_purchase_price=investment.average_purchase_price,
        invested_amount=investment.invested_amount,
        current_value=investment.current_value,
        current_unit_price=metrics["current_unit_price"],
        unrealized_pnl=metrics["unrealized_pnl"],
        unrealized_pnl_pct=metrics["unrealized_pnl_pct"],
        realized_pnl=investment.realized_pnl,
        total_pnl=metrics["total_pnl"],
        currency=investment.currency,
        purchase_date=investment.purchase_date,
        notes=investment.notes,
        status=investment.status,
        created_at=investment.created_at,
        updated_at=investment.updated_at,
    )


class InvestmentService:
    """Coordinates portfolio holdings, buy/sell/SIP accounting, valuations, and P&L."""

    def __init__(
        self,
        session: AsyncSession,
        market_provider: MarketDataProvider | None = None,
    ) -> None:
        self.session = session
        self.repo = InvestmentRepository(session)
        self.audit = AuditService(session)
        self.market_provider = market_provider or get_market_data_provider()

    async def create_investment(
        self,
        *,
        user_id: UUID,
        payload: InvestmentCreate,
    ) -> InvestmentResponse:
        qty = Decimal(payload.quantity).quantize(_QTY_QUANTIZE, rounding=ROUND_HALF_UP)
        avg_price = Decimal(payload.average_purchase_price).quantize(
            _PRICE_QUANTIZE, rounding=ROUND_HALF_UP
        )
        invested_amount = (qty * avg_price).quantize(MONEY_QUANTIZE, rounding=ROUND_HALF_UP)
        curr_price = (
            Decimal(payload.current_unit_price).quantize(_PRICE_QUANTIZE, rounding=ROUND_HALF_UP)
            if payload.current_unit_price is not None
            else avg_price
        )
        current_value = (qty * curr_price).quantize(MONEY_QUANTIZE, rounding=ROUND_HALF_UP)
        purchase_date = _as_utc(payload.purchase_date)

        investment = Investment(
            user_id=user_id,
            name=payload.name,
            asset_type=payload.asset_type,
            symbol=payload.symbol,
            quantity=qty,
            average_purchase_price=avg_price,
            invested_amount=invested_amount,
            current_value=current_value,
            realized_pnl=_ZERO_MONEY,
            currency=payload.currency,
            purchase_date=purchase_date,
            notes=payload.notes,
            status="active",
        )
        await self.repo.create(investment)

        initial_tx = InvestmentTransaction(
            investment_id=investment.id,
            user_id=user_id,
            transaction_type="sip" if payload.asset_type == "sip" else "buy",
            quantity=qty,
            unit_price=avg_price,
            amount=invested_amount,
            realized_pnl=None,
            transaction_date=purchase_date,
            notes="Initial holding entry",
        )
        await self.repo.add_transaction(initial_tx)

        await record_valuation_snapshot(
            repo=self.repo,
            investment=investment,
            unit_price=curr_price,
            total_value=current_value,
            valuation_date=purchase_date,
            source="initial",
        )

        await self.audit.record(
            user_id=user_id,
            action="investment.create",
            entity_type="investment",
            entity_id=investment.id,
            metadata={
                "asset_type": investment.asset_type,
                "currency": investment.currency,
                "invested_amount": str(invested_amount),
            },
        )
        await self.session.commit()
        await invalidate_analytics_for_user(user_id)
        await self.session.refresh(investment)
        logger.info(
            "investment_created",
            extra={"investment_id": str(investment.id), "user_id": str(user_id)},
        )
        return _to_investment_response(investment)

    async def list_investments(
        self,
        *,
        user_id: UUID,
        asset_type: str | None = None,
        status: str | None = None,
        currency: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[InvestmentResponse], int]:
        items, total = await self.repo.list_for_user(
            user_id=user_id,
            asset_type=asset_type,
            status=status,
            currency=currency,
            page=page,
            page_size=page_size,
        )
        return [_to_investment_response(item) for item in items], total

    async def get_investment_detail(
        self,
        *,
        user_id: UUID,
        investment_id: UUID,
    ) -> InvestmentDetailResponse:
        investment = await self.repo.get_detail_for_user(
            investment_id=investment_id,
            user_id=user_id,
        )
        if investment is None:
            raise InvestmentNotFoundError(message="Investment holding not found.")

        base = _to_investment_response(investment)
        return InvestmentDetailResponse(
            **base.model_dump(),
            transactions=[
                InvestmentTransactionResponse.model_validate(tx) for tx in investment.transactions
            ],
            valuations=[
                InvestmentValuationResponse.model_validate(val) for val in investment.valuations
            ],
        )

    async def update_investment(
        self,
        *,
        user_id: UUID,
        investment_id: UUID,
        payload: InvestmentUpdate,
    ) -> InvestmentResponse:
        investment = await self.repo.get_by_id_for_user(
            investment_id=investment_id,
            user_id=user_id,
            with_for_update=True,
        )
        if investment is None:
            raise InvestmentNotFoundError(message="Investment holding not found.")

        if payload.name is not None:
            investment.name = payload.name
        if payload.symbol is not None:
            investment.symbol = payload.symbol
        if payload.notes is not None:
            investment.notes = payload.notes
        if payload.status is not None:
            investment.status = payload.status

        await self.audit.record(
            user_id=user_id,
            action="investment.update",
            entity_type="investment",
            entity_id=investment.id,
            metadata=payload.model_dump(mode="json", exclude_none=True),
        )
        await self.session.commit()
        await invalidate_analytics_for_user(user_id)
        await self.session.refresh(investment)
        return _to_investment_response(investment)

    async def delete_investment(
        self,
        *,
        user_id: UUID,
        investment_id: UUID,
    ) -> None:
        investment = await self.repo.get_by_id_for_user(
            investment_id=investment_id,
            user_id=user_id,
            with_for_update=True,
        )
        if investment is None:
            raise InvestmentNotFoundError(message="Investment holding not found.")

        investment.status = "archived"
        await self.audit.record(
            user_id=user_id,
            action="investment.archive",
            entity_type="investment",
            entity_id=investment.id,
        )
        await self.session.commit()
        await invalidate_analytics_for_user(user_id)

    async def record_transaction(
        self,
        *,
        user_id: UUID,
        investment_id: UUID,
        payload: InvestmentTransactionCreate,
    ) -> InvestmentTransactionResponse:
        investment = await self.repo.get_by_id_for_user(
            investment_id=investment_id,
            user_id=user_id,
            with_for_update=True,
        )
        if investment is None:
            raise InvestmentNotFoundError(message="Investment holding not found.")

        tx_type = payload.transaction_type
        tx_qty = Decimal(payload.quantity).quantize(_QTY_QUANTIZE, rounding=ROUND_HALF_UP)
        tx_price = Decimal(payload.unit_price).quantize(_PRICE_QUANTIZE, rounding=ROUND_HALF_UP)
        tx_amount = (
            Decimal(payload.amount).quantize(MONEY_QUANTIZE, rounding=ROUND_HALF_UP)
            if payload.amount is not None
            else (tx_qty * tx_price).quantize(MONEY_QUANTIZE, rounding=ROUND_HALF_UP)
        )
        tx_date = _as_utc(payload.transaction_date)

        old_qty = Decimal(investment.quantity)
        old_invested = Decimal(investment.invested_amount)
        old_current = Decimal(investment.current_value)
        old_avg = Decimal(investment.average_purchase_price)
        realized: Decimal | None = None

        if tx_type in ("buy", "sip"):
            if tx_qty <= Decimal("0") or tx_amount <= _ZERO_MONEY:
                raise InvestmentValidationError(
                    message=f"{tx_type} transaction requires positive quantity and amount.",
                )
            new_qty = (old_qty + tx_qty).quantize(_QTY_QUANTIZE, rounding=ROUND_HALF_UP)
            new_invested = (old_invested + tx_amount).quantize(
                MONEY_QUANTIZE, rounding=ROUND_HALF_UP
            )
            new_avg = (new_invested / new_qty).quantize(_PRICE_QUANTIZE, rounding=ROUND_HALF_UP)
            market_price = tx_price if tx_price > Decimal("0") else new_avg
            new_current = (new_qty * market_price).quantize(MONEY_QUANTIZE, rounding=ROUND_HALF_UP)

            investment.quantity = new_qty
            investment.invested_amount = new_invested
            investment.average_purchase_price = new_avg
            investment.current_value = new_current
        elif tx_type == "sell":
            if tx_qty <= Decimal("0"):
                raise InvestmentValidationError(message="Sell quantity must be greater than zero.")
            if tx_qty > old_qty:
                raise InvestmentQuantityError(
                    message=f"Cannot sell {tx_qty} units; only {old_qty} units available.",
                )
            if tx_qty == old_qty:
                cost_basis = old_invested
                new_qty = Decimal("0.000000")
                new_invested = _ZERO_MONEY
                new_avg = Decimal("0.0000")
                new_current = _ZERO_MONEY
            else:
                cost_basis = (old_avg * tx_qty).quantize(MONEY_QUANTIZE, rounding=ROUND_HALF_UP)
                if cost_basis > old_invested:
                    cost_basis = old_invested
                new_qty = (old_qty - tx_qty).quantize(_QTY_QUANTIZE, rounding=ROUND_HALF_UP)
                new_invested = (old_invested - cost_basis).quantize(
                    MONEY_QUANTIZE, rounding=ROUND_HALF_UP
                )
                new_avg = old_avg
                new_current = (
                    (new_qty * tx_price).quantize(MONEY_QUANTIZE, rounding=ROUND_HALF_UP)
                    if tx_price > Decimal("0")
                    else (old_current * (new_qty / old_qty)).quantize(
                        MONEY_QUANTIZE, rounding=ROUND_HALF_UP
                    )
                )

            realized = (tx_amount - cost_basis).quantize(MONEY_QUANTIZE, rounding=ROUND_HALF_UP)
            investment.quantity = new_qty
            investment.invested_amount = new_invested
            investment.average_purchase_price = new_avg
            investment.current_value = new_current
            investment.realized_pnl = (Decimal(investment.realized_pnl) + realized).quantize(
                MONEY_QUANTIZE, rounding=ROUND_HALF_UP
            )
        elif tx_type == "dividend":
            if tx_amount <= _ZERO_MONEY:
                raise InvestmentValidationError(message="Dividend amount must be positive.")
            realized = tx_amount
            investment.realized_pnl = (Decimal(investment.realized_pnl) + tx_amount).quantize(
                MONEY_QUANTIZE, rounding=ROUND_HALF_UP
            )
        elif tx_type == "split":
            if tx_qty <= Decimal("0"):
                raise InvestmentValidationError(
                    message="Split transaction requires resulting or added positive quantity.",
                )
            new_qty = (old_qty + tx_qty).quantize(_QTY_QUANTIZE, rounding=ROUND_HALF_UP)
            investment.quantity = new_qty
            investment.average_purchase_price = (
                (old_invested / new_qty).quantize(_PRICE_QUANTIZE, rounding=ROUND_HALF_UP)
                if new_qty > Decimal("0")
                else Decimal("0.0000")
            )
        else:  # adjustment
            investment.quantity = tx_qty
            if tx_amount > _ZERO_MONEY:
                investment.current_value = tx_amount

        tx = InvestmentTransaction(
            investment_id=investment.id,
            user_id=user_id,
            transaction_type=tx_type,
            quantity=tx_qty,
            unit_price=tx_price,
            amount=tx_amount,
            realized_pnl=realized,
            transaction_date=tx_date,
            notes=payload.notes,
        )
        await self.repo.add_transaction(tx)

        await self.audit.record(
            user_id=user_id,
            action="investment.transaction",
            entity_type="investment",
            entity_id=investment.id,
            metadata={
                "transaction_type": tx_type,
                "quantity": str(tx_qty),
                "amount": str(tx_amount),
                "realized_pnl": str(realized) if realized is not None else None,
            },
        )
        await self.session.commit()
        await self.session.refresh(tx)
        return InvestmentTransactionResponse.model_validate(tx)

    async def list_transactions(
        self,
        *,
        user_id: UUID,
        investment_id: UUID,
    ) -> list[InvestmentTransactionResponse]:
        investment = await self.repo.get_by_id_for_user(
            investment_id=investment_id,
            user_id=user_id,
        )
        if investment is None:
            raise InvestmentNotFoundError(message="Investment holding not found.")
        rows = await self.repo.list_transactions(investment_id=investment.id, user_id=user_id)
        return [InvestmentTransactionResponse.model_validate(row) for row in rows]

    async def record_valuation(
        self,
        *,
        user_id: UUID,
        investment_id: UUID,
        payload: InvestmentValuationCreate,
    ) -> InvestmentValuationResponse:
        investment = await self.repo.get_by_id_for_user(
            investment_id=investment_id,
            user_id=user_id,
            with_for_update=True,
        )
        if investment is None:
            raise InvestmentNotFoundError(message="Investment holding not found.")

        if (
            payload.source == "market_provider"
            and payload.unit_price is None
            and payload.total_value is None
        ):
            valuation = await refresh_investment_from_market_provider(
                repo=self.repo,
                investment=investment,
                provider=self.market_provider,
            )
        else:
            val_date = _as_utc(payload.valuation_date or datetime.now(UTC))
            valuation = await record_valuation_snapshot(
                repo=self.repo,
                investment=investment,
                unit_price=payload.unit_price,
                total_value=payload.total_value,
                valuation_date=val_date,
                source=payload.source,
            )

        await self.audit.record(
            user_id=user_id,
            action="investment.valuation",
            entity_type="investment",
            entity_id=investment.id,
            metadata={
                "source": valuation.source,
                "total_value": str(valuation.total_value),
            },
        )
        await self.session.commit()
        await invalidate_analytics_for_user(user_id)
        await self.session.refresh(valuation)
        return InvestmentValuationResponse.model_validate(valuation)

    async def list_valuations(
        self,
        *,
        user_id: UUID,
        investment_id: UUID,
    ) -> list[InvestmentValuationResponse]:
        investment = await self.repo.get_by_id_for_user(
            investment_id=investment_id,
            user_id=user_id,
        )
        if investment is None:
            raise InvestmentNotFoundError(message="Investment holding not found.")
        rows = await self.repo.list_valuations(investment_id=investment.id)
        return [InvestmentValuationResponse.model_validate(row) for row in rows]

    async def get_portfolio_summary(
        self,
        *,
        user_id: UUID,
        currency: str = "INR",
    ) -> PortfolioSummaryResponse:
        all_active = await self.repo.list_active_for_user(user_id=user_id)
        by_currency: dict[str, list[Investment]] = defaultdict(list)
        for item in all_active:
            by_currency[item.currency].append(item)

        breakdown: list[PortfolioCurrencyBreakdown] = []
        for curr, group in sorted(by_currency.items()):
            invested = sum((Decimal(i.invested_amount) for i in group), _ZERO_MONEY).quantize(
                MONEY_QUANTIZE, rounding=ROUND_HALF_UP
            )
            current = sum((Decimal(i.current_value) for i in group), _ZERO_MONEY).quantize(
                MONEY_QUANTIZE, rounding=ROUND_HALF_UP
            )
            realized = sum((Decimal(i.realized_pnl) for i in group), _ZERO_MONEY).quantize(
                MONEY_QUANTIZE, rounding=ROUND_HALF_UP
            )
            unrealized = (current - invested).quantize(MONEY_QUANTIZE, rounding=ROUND_HALF_UP)
            total_pnl = (unrealized + realized).quantize(MONEY_QUANTIZE, rounding=ROUND_HALF_UP)
            ret_pct = (
                ((total_pnl / invested) * Decimal("100")).quantize(
                    MONEY_QUANTIZE, rounding=ROUND_HALF_UP
                )
                if invested > _ZERO_MONEY
                else _ZERO_MONEY
            )
            breakdown.append(
                PortfolioCurrencyBreakdown(
                    currency=curr,
                    holdings_count=len(group),
                    total_invested=invested,
                    total_current_value=current,
                    total_unrealized_pnl=unrealized,
                    total_realized_pnl=realized,
                    total_pnl=total_pnl,
                    return_percentage=ret_pct,
                )
            )

        selected = next((b for b in breakdown if b.currency == currency), None)
        if selected is None:
            return PortfolioSummaryResponse(
                currency=currency,
                holdings_count=0,
                total_invested=_ZERO_MONEY,
                total_current_value=_ZERO_MONEY,
                total_unrealized_pnl=_ZERO_MONEY,
                total_realized_pnl=_ZERO_MONEY,
                total_pnl=_ZERO_MONEY,
                return_percentage=_ZERO_MONEY,
                currency_breakdown=breakdown,
            )
        return PortfolioSummaryResponse(
            currency=selected.currency,
            holdings_count=selected.holdings_count,
            total_invested=selected.total_invested,
            total_current_value=selected.total_current_value,
            total_unrealized_pnl=selected.total_unrealized_pnl,
            total_realized_pnl=selected.total_realized_pnl,
            total_pnl=selected.total_pnl,
            return_percentage=selected.return_percentage,
            currency_breakdown=breakdown,
        )

    async def get_asset_allocation(
        self,
        *,
        user_id: UUID,
        currency: str = "INR",
    ) -> PortfolioAllocationResponse:
        items = await self.repo.list_active_for_user(user_id=user_id, currency=currency)
        grouped: dict[str, list[Investment]] = defaultdict(list)
        for item in items:
            grouped[item.asset_type].append(item)

        total_current = sum((Decimal(i.current_value) for i in items), _ZERO_MONEY).quantize(
            MONEY_QUANTIZE, rounding=ROUND_HALF_UP
        )

        allocations: list[AssetAllocationItem] = []
        for asset_type, group in sorted(grouped.items()):
            invested = sum((Decimal(i.invested_amount) for i in group), _ZERO_MONEY).quantize(
                MONEY_QUANTIZE, rounding=ROUND_HALF_UP
            )
            current = sum((Decimal(i.current_value) for i in group), _ZERO_MONEY).quantize(
                MONEY_QUANTIZE, rounding=ROUND_HALF_UP
            )
            unrealized = (current - invested).quantize(MONEY_QUANTIZE, rounding=ROUND_HALF_UP)
            share = (
                ((current / total_current) * Decimal("100")).quantize(
                    MONEY_QUANTIZE, rounding=ROUND_HALF_UP
                )
                if total_current > _ZERO_MONEY
                else _ZERO_MONEY
            )
            typed_asset: AssetTypeLiteral = asset_type  # type: ignore[assignment]
            allocations.append(
                AssetAllocationItem(
                    asset_type=typed_asset,
                    holdings_count=len(group),
                    invested_amount=invested,
                    current_value=current,
                    unrealized_pnl=unrealized,
                    percentage_share=share,
                )
            )
        allocations.sort(key=lambda x: x.current_value, reverse=True)
        return PortfolioAllocationResponse(
            currency=currency,
            total_current_value=total_current,
            allocations=allocations,
        )

    async def get_portfolio_performance(
        self,
        *,
        user_id: UUID,
        currency: str = "INR",
    ) -> PortfolioPerformanceResponse:
        rows = await self.repo.list_valuations_for_user(user_id=user_id, currency=currency)
        latest_by_holding: dict[UUID, tuple[Decimal, Decimal]] = {}
        points: list[PortfolioPerformancePoint] = []

        # Walk valuations chronologically so each timestamp reflects latest known value per holding.
        snapshots_by_ts: dict[datetime, list[tuple[InvestmentValuation, Investment]]] = defaultdict(
            list
        )
        for valuation, inv in rows:
            ts = _as_utc(valuation.valuation_date)
            snapshots_by_ts[ts].append((valuation, inv))

        for ts in sorted(snapshots_by_ts.keys()):
            for valuation, inv in snapshots_by_ts[ts]:
                latest_by_holding[inv.id] = (
                    Decimal(valuation.total_value),
                    Decimal(inv.invested_amount),
                )
            total_val = sum((pair[0] for pair in latest_by_holding.values()), _ZERO_MONEY).quantize(
                MONEY_QUANTIZE, rounding=ROUND_HALF_UP
            )
            total_inv = sum((pair[1] for pair in latest_by_holding.values()), _ZERO_MONEY).quantize(
                MONEY_QUANTIZE, rounding=ROUND_HALF_UP
            )
            points.append(
                PortfolioPerformancePoint(
                    valuation_date=ts,
                    total_value=total_val,
                    invested_amount=total_inv,
                    unrealized_pnl=(total_val - total_inv).quantize(
                        MONEY_QUANTIZE, rounding=ROUND_HALF_UP
                    ),
                )
            )

        return PortfolioPerformanceResponse(currency=currency, points=points)
