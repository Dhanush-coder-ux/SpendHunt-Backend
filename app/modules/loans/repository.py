"""SQLAlchemy repository for Loan, LoanInstallment, and LoanPayment."""

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.modules.loans.models import Loan, LoanInstallment, LoanPayment


class LoanRepository:
    """User-scoped persistence repository for loans and amortization schedules."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(self, loan: Loan) -> Loan:
        self.session.add(loan)
        await self.session.flush()
        return loan

    async def add_installments(self, installments: list[LoanInstallment]) -> None:
        self.session.add_all(installments)
        await self.session.flush()

    async def get_by_id_for_user(
        self,
        *,
        loan_id: UUID,
        user_id: UUID,
        with_for_update: bool = False,
        include_children: bool = False,
    ) -> Loan | None:
        stmt = select(Loan).where(Loan.id == loan_id, Loan.user_id == user_id)
        if include_children:
            stmt = stmt.options(
                selectinload(Loan.installments),
                selectinload(Loan.payments),
            )
        if with_for_update:
            stmt = stmt.with_for_update()
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_for_user(
        self,
        *,
        user_id: UUID,
        status: str | None = None,
        loan_type: str | None = None,
        currency: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[Loan], int]:
        filters = [Loan.user_id == user_id]
        if status is not None:
            filters.append(Loan.status == status)
        if loan_type is not None:
            filters.append(Loan.loan_type == loan_type)
        if currency is not None:
            filters.append(Loan.currency == currency)

        total_stmt = select(func.count(Loan.id)).where(*filters)
        total = int((await self.session.execute(total_stmt)).scalar_one() or 0)

        stmt = (
            select(Loan)
            .where(*filters)
            .options(selectinload(Loan.installments))
            .order_by(Loan.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        items = list((await self.session.execute(stmt)).scalars().all())
        return items, total

    async def list_active_for_user(
        self,
        *,
        user_id: UUID,
        currency: str | None = None,
    ) -> list[Loan]:
        filters = [Loan.user_id == user_id, Loan.status == "active"]
        if currency is not None:
            filters.append(Loan.currency == currency)
        stmt = (
            select(Loan)
            .where(*filters)
            .options(selectinload(Loan.installments))
            .order_by(Loan.created_at.asc())
        )
        return list((await self.session.execute(stmt)).scalars().all())

    async def list_installments(self, *, loan_id: UUID) -> list[LoanInstallment]:
        stmt = (
            select(LoanInstallment)
            .where(LoanInstallment.loan_id == loan_id)
            .order_by(LoanInstallment.installment_number.asc())
        )
        return list((await self.session.execute(stmt)).scalars().all())

    async def list_payments(self, *, loan_id: UUID, user_id: UUID) -> list[LoanPayment]:
        stmt = (
            select(LoanPayment)
            .where(LoanPayment.loan_id == loan_id, LoanPayment.user_id == user_id)
            .order_by(LoanPayment.payment_date.desc(), LoanPayment.created_at.desc())
        )
        return list((await self.session.execute(stmt)).scalars().all())

    async def add_payment(self, payment: LoanPayment) -> LoanPayment:
        self.session.add(payment)
        await self.session.flush()
        return payment
