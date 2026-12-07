"""Subscription lifecycle, renewal projection, and recurring occurrence service."""

from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import MONEY_QUANTIZE
from app.modules.accounts.repository import AccountRepository
from app.modules.analytics.cache import invalidate_analytics_for_user
from app.modules.audit.service import AuditService
from app.modules.categories.repository import CategoryRepository
from app.modules.subscriptions.exceptions import (
    SubscriptionNotFoundError,
    SubscriptionStateError,
    SubscriptionValidationError,
)
from app.modules.subscriptions.models import RecurringPayment, Subscription
from app.modules.subscriptions.recurrence import (
    advance_billing_date,
    generate_upcoming_dates,
    normalize_to_monthly_cost,
    normalize_to_yearly_cost,
)
from app.modules.subscriptions.repository import SubscriptionRepository
from app.modules.subscriptions.schemas import (
    BillingCycleLiteral,
    RecurringPaymentResponse,
    SubscriptionCreate,
    SubscriptionDetailResponse,
    SubscriptionResponse,
    SubscriptionsOverviewResponse,
    SubscriptionUpdate,
    UpcomingRenewalItem,
    UpcomingRenewalsResponse,
)

_ZERO = Decimal("0.00")


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _to_subscription_response(sub: Subscription) -> SubscriptionResponse:
    cycle: BillingCycleLiteral = sub.billing_cycle  # type: ignore[assignment]
    monthly = normalize_to_monthly_cost(
        amount=Decimal(sub.amount),
        billing_cycle=cycle,
        billing_interval=sub.billing_interval,
    )
    yearly = normalize_to_yearly_cost(
        amount=Decimal(sub.amount),
        billing_cycle=cycle,
        billing_interval=sub.billing_interval,
    )
    now = datetime.now(UTC)
    next_dt = _as_utc(sub.next_billing_date)
    days_until = max(0, (next_dt.date() - now.date()).days)

    return SubscriptionResponse(
        id=sub.id,
        user_id=sub.user_id,
        name=sub.name,
        description=sub.description,
        amount=sub.amount,
        currency=sub.currency,
        billing_cycle=cycle,
        billing_interval=sub.billing_interval,
        start_date=sub.start_date,
        next_billing_date=sub.next_billing_date,
        end_date=sub.end_date,
        category_id=sub.category_id,
        account_id=sub.account_id,
        status=sub.status,
        reminder_enabled=sub.reminder_enabled,
        monthly_equivalent=monthly,
        yearly_equivalent=yearly,
        days_until_renewal=days_until,
        created_at=sub.created_at,
        updated_at=sub.updated_at,
    )


class SubscriptionService:
    """Manages recurring subscriptions without auto-debiting bank accounts."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo = SubscriptionRepository(session)
        self.accounts = AccountRepository(session)
        self.categories = CategoryRepository(session)
        self.audit = AuditService(session)

    async def _validate_references(
        self,
        *,
        user_id: UUID,
        account_id: UUID | None,
        category_id: UUID | None,
        currency: str,
    ) -> None:
        if account_id is not None:
            account = await self.accounts.get_by_id_for_user(account_id=account_id, user_id=user_id)
            if account is None:
                raise SubscriptionValidationError(message="Referenced financial account not found.")
            if account.currency != currency:
                raise SubscriptionValidationError(
                    message=(
                        f"Subscription currency ({currency}) must match "
                        f"account currency ({account.currency})."
                    ),
                )
        if category_id is not None:
            category = await self.categories.get_accessible_by_id(
                category_id=category_id, user_id=user_id
            )
            if category is None:
                raise SubscriptionValidationError(message="Referenced category not found.")

    async def create_subscription(
        self,
        *,
        user_id: UUID,
        payload: SubscriptionCreate,
    ) -> SubscriptionResponse:
        await self._validate_references(
            user_id=user_id,
            account_id=payload.account_id,
            category_id=payload.category_id,
            currency=payload.currency,
        )

        start_dt = _as_utc(payload.start_date)
        next_dt = (
            _as_utc(payload.next_billing_date)
            if payload.next_billing_date is not None
            else advance_billing_date(
                current=start_dt,
                billing_cycle=payload.billing_cycle,
                billing_interval=payload.billing_interval,
                anchor_day=start_dt.day,
            )
        )
        end_dt = _as_utc(payload.end_date) if payload.end_date is not None else None
        amt = Decimal(payload.amount).quantize(MONEY_QUANTIZE, rounding=ROUND_HALF_UP)

        subscription = Subscription(
            user_id=user_id,
            name=payload.name,
            description=payload.description,
            amount=amt,
            currency=payload.currency,
            billing_cycle=payload.billing_cycle,
            billing_interval=payload.billing_interval,
            start_date=start_dt,
            next_billing_date=next_dt,
            end_date=end_dt,
            category_id=payload.category_id,
            account_id=payload.account_id,
            status="active",
            reminder_enabled=payload.reminder_enabled,
        )
        await self.repo.create(subscription)

        occurrence = RecurringPayment(
            user_id=user_id,
            subscription_id=subscription.id,
            name=subscription.name,
            amount=amt,
            currency=subscription.currency,
            recurrence_rule=f"{subscription.billing_cycle}:{subscription.billing_interval}",
            next_occurrence=next_dt,
            last_occurrence=None,
            status="pending",
        )
        await self.repo.add_occurrence(occurrence)

        await self.audit.record(
            user_id=user_id,
            action="subscription.create",
            entity_type="subscription",
            entity_id=subscription.id,
            metadata={
                "billing_cycle": subscription.billing_cycle,
                "amount": str(amt),
                "currency": subscription.currency,
            },
        )
        await self.session.commit()
        await invalidate_analytics_for_user(user_id)
        await self.session.refresh(subscription)
        return _to_subscription_response(subscription)

    async def list_subscriptions(
        self,
        *,
        user_id: UUID,
        status: str | None = None,
        billing_cycle: str | None = None,
        currency: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[SubscriptionResponse], int]:
        items, total = await self.repo.list_for_user(
            user_id=user_id,
            status=status,
            billing_cycle=billing_cycle,
            currency=currency,
            page=page,
            page_size=page_size,
        )
        return [_to_subscription_response(item) for item in items], total

    async def get_subscription_detail(
        self,
        *,
        user_id: UUID,
        subscription_id: UUID,
    ) -> SubscriptionDetailResponse:
        sub = await self.repo.get_by_id_for_user(
            subscription_id=subscription_id,
            user_id=user_id,
            include_occurrences=True,
        )
        if sub is None:
            raise SubscriptionNotFoundError(message="Subscription not found.")
        base = _to_subscription_response(sub)
        return SubscriptionDetailResponse(
            **base.model_dump(),
            occurrences=[RecurringPaymentResponse.model_validate(occ) for occ in sub.occurrences],
        )

    async def update_subscription(
        self,
        *,
        user_id: UUID,
        subscription_id: UUID,
        payload: SubscriptionUpdate,
    ) -> SubscriptionResponse:
        sub = await self.repo.get_by_id_for_user(
            subscription_id=subscription_id,
            user_id=user_id,
            with_for_update=True,
        )
        if sub is None:
            raise SubscriptionNotFoundError(message="Subscription not found.")

        await self._validate_references(
            user_id=user_id,
            account_id=payload.account_id,
            category_id=payload.category_id,
            currency=sub.currency,
        )

        if payload.name is not None:
            sub.name = payload.name
        if payload.description is not None:
            sub.description = payload.description
        if payload.amount is not None:
            sub.amount = Decimal(payload.amount).quantize(MONEY_QUANTIZE, rounding=ROUND_HALF_UP)
        if payload.billing_cycle is not None:
            sub.billing_cycle = payload.billing_cycle
        if payload.billing_interval is not None:
            sub.billing_interval = payload.billing_interval
        if payload.next_billing_date is not None:
            sub.next_billing_date = _as_utc(payload.next_billing_date)
        if payload.end_date is not None:
            sub.end_date = _as_utc(payload.end_date)
        if payload.category_id is not None:
            sub.category_id = payload.category_id
        if payload.account_id is not None:
            sub.account_id = payload.account_id
        if payload.reminder_enabled is not None:
            sub.reminder_enabled = payload.reminder_enabled
        if payload.status is not None:
            sub.status = payload.status

        if sub.end_date is not None and _as_utc(sub.end_date) <= _as_utc(sub.start_date):
            raise SubscriptionValidationError(message="end_date must be after start_date.")

        await self.audit.record(
            user_id=user_id,
            action="subscription.update",
            entity_type="subscription",
            entity_id=sub.id,
            metadata=payload.model_dump(mode="json", exclude_none=True),
        )
        await self.session.commit()
        await invalidate_analytics_for_user(user_id)
        await self.session.refresh(sub)
        return _to_subscription_response(sub)

    async def transition_status(
        self,
        *,
        user_id: UUID,
        subscription_id: UUID,
        target_status: str,
    ) -> SubscriptionResponse:
        sub = await self.repo.get_by_id_for_user(
            subscription_id=subscription_id,
            user_id=user_id,
            with_for_update=True,
        )
        if sub is None:
            raise SubscriptionNotFoundError(message="Subscription not found.")

        if target_status == "paused" and sub.status == "cancelled":
            raise SubscriptionStateError(message="Cancelled subscription cannot be paused.")
        if target_status == "active" and sub.status == "cancelled":
            raise SubscriptionStateError(message="Cancelled subscription cannot be resumed.")

        if target_status == "active":
            now = datetime.now(UTC)
            cycle: BillingCycleLiteral = sub.billing_cycle  # type: ignore[assignment]
            anchor = _as_utc(sub.start_date).day
            while _as_utc(sub.next_billing_date) < now:
                sub.next_billing_date = advance_billing_date(
                    current=sub.next_billing_date,
                    billing_cycle=cycle,
                    billing_interval=sub.billing_interval,
                    anchor_day=anchor,
                )

        sub.status = target_status
        await self.audit.record(
            user_id=user_id,
            action=f"subscription.{target_status}",
            entity_type="subscription",
            entity_id=sub.id,
        )
        await self.session.commit()
        await invalidate_analytics_for_user(user_id)
        await self.session.refresh(sub)
        return _to_subscription_response(sub)

    async def delete_subscription(self, *, user_id: UUID, subscription_id: UUID) -> None:
        sub = await self.repo.get_by_id_for_user(
            subscription_id=subscription_id,
            user_id=user_id,
            with_for_update=True,
        )
        if sub is None:
            raise SubscriptionNotFoundError(message="Subscription not found.")
        await self.session.delete(sub)
        await self.audit.record(
            user_id=user_id,
            action="subscription.delete",
            entity_type="subscription",
            entity_id=sub.id,
        )
        await self.session.commit()
        await invalidate_analytics_for_user(user_id)

    async def get_upcoming_renewals(
        self,
        *,
        user_id: UUID,
        days_ahead: int = 30,
        currency: str = "INR",
    ) -> UpcomingRenewalsResponse:
        subs = await self.repo.list_all_for_user(
            user_id=user_id,
            currency=currency,
            status="active",
        )
        now = datetime.now(UTC)
        horizon = now + timedelta(days=days_ahead)
        items: list[UpcomingRenewalItem] = []

        for sub in subs:
            cycle: BillingCycleLiteral = sub.billing_cycle  # type: ignore[assignment]
            dates = generate_upcoming_dates(
                next_billing_date=sub.next_billing_date,
                billing_cycle=cycle,
                billing_interval=sub.billing_interval,
                horizon_end=horizon,
                start_anchor_day=_as_utc(sub.start_date).day,
                end_date=sub.end_date,
            )
            for due_dt in dates:
                if due_dt >= now - timedelta(days=1):
                    items.append(
                        UpcomingRenewalItem(
                            subscription_id=sub.id,
                            name=sub.name,
                            amount=Decimal(sub.amount).quantize(
                                MONEY_QUANTIZE, rounding=ROUND_HALF_UP
                            ),
                            currency=sub.currency,
                            billing_cycle=cycle,
                            due_date=due_dt,
                            days_until_due=max(0, (due_dt.date() - now.date()).days),
                            reminder_enabled=sub.reminder_enabled,
                        )
                    )

        items.sort(key=lambda x: x.due_date)
        total_due = sum((item.amount for item in items), _ZERO).quantize(
            MONEY_QUANTIZE, rounding=ROUND_HALF_UP
        )
        return UpcomingRenewalsResponse(
            currency=currency,
            days_ahead=days_ahead,
            total_due_amount=total_due,
            renewals=items,
        )

    async def get_overview(
        self,
        *,
        user_id: UUID,
        currency: str = "INR",
    ) -> SubscriptionsOverviewResponse:
        all_subs = await self.repo.list_all_for_user(user_id=user_id, currency=currency)
        active = [s for s in all_subs if s.status == "active"]
        paused = [s for s in all_subs if s.status == "paused"]
        cancelled = [s for s in all_subs if s.status == "cancelled"]

        monthly_total = sum(
            (
                normalize_to_monthly_cost(
                    amount=Decimal(s.amount),
                    billing_cycle=s.billing_cycle,  # type: ignore[arg-type]
                    billing_interval=s.billing_interval,
                )
                for s in active
            ),
            _ZERO,
        ).quantize(MONEY_QUANTIZE, rounding=ROUND_HALF_UP)

        yearly_total = sum(
            (
                normalize_to_yearly_cost(
                    amount=Decimal(s.amount),
                    billing_cycle=s.billing_cycle,  # type: ignore[arg-type]
                    billing_interval=s.billing_interval,
                )
                for s in active
            ),
            _ZERO,
        ).quantize(MONEY_QUANTIZE, rounding=ROUND_HALF_UP)

        upcoming_7 = await self.get_upcoming_renewals(
            user_id=user_id, days_ahead=7, currency=currency
        )
        upcoming_30 = await self.get_upcoming_renewals(
            user_id=user_id, days_ahead=30, currency=currency
        )

        return SubscriptionsOverviewResponse(
            currency=currency,
            active_count=len(active),
            paused_count=len(paused),
            cancelled_count=len(cancelled),
            monthly_recurring_total=monthly_total,
            yearly_recurring_total=yearly_total,
            upcoming_7d_total=upcoming_7.total_due_amount,
            upcoming_30d_total=upcoming_30.total_due_amount,
        )
