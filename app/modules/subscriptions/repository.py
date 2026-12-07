"""SQLAlchemy repository for Subscription and RecurringPayment."""

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.modules.subscriptions.models import RecurringPayment, Subscription


class SubscriptionRepository:
    """User-scoped persistence repository for subscriptions and recurring occurrences."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(self, subscription: Subscription) -> Subscription:
        self.session.add(subscription)
        await self.session.flush()
        return subscription

    async def get_by_id_for_user(
        self,
        *,
        subscription_id: UUID,
        user_id: UUID,
        with_for_update: bool = False,
        include_occurrences: bool = False,
    ) -> Subscription | None:
        stmt = select(Subscription).where(
            Subscription.id == subscription_id,
            Subscription.user_id == user_id,
        )
        if include_occurrences:
            stmt = stmt.options(selectinload(Subscription.occurrences))
        if with_for_update:
            stmt = stmt.with_for_update()
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_for_user(
        self,
        *,
        user_id: UUID,
        status: str | None = None,
        billing_cycle: str | None = None,
        currency: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[Subscription], int]:
        filters = [Subscription.user_id == user_id]
        if status is not None:
            filters.append(Subscription.status == status)
        if billing_cycle is not None:
            filters.append(Subscription.billing_cycle == billing_cycle)
        if currency is not None:
            filters.append(Subscription.currency == currency)

        total_stmt = select(func.count(Subscription.id)).where(*filters)
        total = int((await self.session.execute(total_stmt)).scalar_one() or 0)

        stmt = (
            select(Subscription)
            .where(*filters)
            .order_by(Subscription.next_billing_date.asc(), Subscription.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        items = list((await self.session.execute(stmt)).scalars().all())
        return items, total

    async def list_all_for_user(
        self,
        *,
        user_id: UUID,
        currency: str | None = None,
        status: str | None = None,
    ) -> list[Subscription]:
        filters = [Subscription.user_id == user_id]
        if currency is not None:
            filters.append(Subscription.currency == currency)
        if status is not None:
            filters.append(Subscription.status == status)
        stmt = select(Subscription).where(*filters).order_by(Subscription.next_billing_date.asc())
        return list((await self.session.execute(stmt)).scalars().all())

    async def add_occurrence(self, occurrence: RecurringPayment) -> RecurringPayment:
        self.session.add(occurrence)
        await self.session.flush()
        return occurrence

    async def get_occurrence_by_date(
        self,
        *,
        subscription_id: UUID,
        next_occurrence: object,
    ) -> RecurringPayment | None:
        stmt = select(RecurringPayment).where(
            RecurringPayment.subscription_id == subscription_id,
            RecurringPayment.next_occurrence == next_occurrence,
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()
