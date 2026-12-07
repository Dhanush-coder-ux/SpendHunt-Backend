"""Loan management, amortization generation, schedule lookup, and overview service."""

from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import MONEY_QUANTIZE
from app.modules.analytics.cache import invalidate_analytics_for_user
from app.modules.audit.service import AuditService
from app.modules.loans.emi_calculator import (
    add_months,
    generate_amortization_schedule,
    simulate_prepayment,
)
from app.modules.loans.exceptions import LoanNotFoundError, LoanValidationError
from app.modules.loans.models import Loan, LoanInstallment
from app.modules.loans.repository import LoanRepository
from app.modules.loans.schemas import (
    AmortizationScheduleItem,
    EMICalculationRequest,
    EMICalculationResponse,
    LoanCreate,
    LoanDetailResponse,
    LoanInstallmentResponse,
    LoanPaymentResponse,
    LoanResponse,
    LoansOverviewResponse,
    LoanUpdate,
)

_ZERO = Decimal("0.00")


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _to_loan_response(loan: Loan) -> LoanResponse:
    now = datetime.now(UTC)
    paid_count = sum(1 for inst in loan.installments if inst.status == "paid")
    overdue_count = sum(
        1
        for inst in loan.installments
        if inst.status == "overdue"
        or (inst.status in ("pending", "partial") and _as_utc(inst.due_date) < now)
    )
    principal = Decimal(loan.principal_amount)
    outstanding = Decimal(loan.outstanding_principal)
    progress = (
        (((principal - outstanding) / principal) * Decimal("100")).quantize(
            MONEY_QUANTIZE, rounding=ROUND_HALF_UP
        )
        if principal > _ZERO
        else _ZERO
    )
    return LoanResponse(
        id=loan.id,
        user_id=loan.user_id,
        name=loan.name,
        loan_type=loan.loan_type,
        lender=loan.lender,
        principal_amount=loan.principal_amount,
        outstanding_principal=loan.outstanding_principal,
        annual_interest_rate=loan.annual_interest_rate,
        interest_type=loan.interest_type,
        tenure_months=loan.tenure_months,
        emi_amount=loan.emi_amount,
        start_date=loan.start_date,
        end_date=loan.end_date,
        next_payment_date=loan.next_payment_date,
        currency=loan.currency,
        status=loan.status,
        paid_installments_count=paid_count,
        overdue_installments_count=overdue_count,
        progress_percentage=max(_ZERO, progress),
        created_at=loan.created_at,
        updated_at=loan.updated_at,
    )


class LoanService:
    """Service layer orchestrating loan lifecycle, amortization, and analytics."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo = LoanRepository(session)
        self.audit = AuditService(session)

    async def create_loan(self, *, user_id: UUID, payload: LoanCreate) -> LoanDetailResponse:
        principal = Decimal(payload.principal_amount).quantize(
            MONEY_QUANTIZE, rounding=ROUND_HALF_UP
        )
        outstanding = (
            Decimal(payload.outstanding_principal).quantize(MONEY_QUANTIZE, rounding=ROUND_HALF_UP)
            if payload.outstanding_principal is not None
            else principal
        )
        if outstanding > principal:
            raise LoanValidationError(
                message="outstanding_principal cannot exceed principal_amount.",
            )

        start_dt = _as_utc(payload.start_date)
        emi, schedule_entries = generate_amortization_schedule(
            principal_amount=outstanding,
            annual_interest_rate=payload.annual_interest_rate,
            tenure_months=payload.tenure_months,
            start_date=start_dt,
            interest_type=payload.interest_type,
            emi_override=payload.emi_amount,
        )
        end_dt = (
            schedule_entries[-1].due_date
            if schedule_entries
            else add_months(start_dt, payload.tenure_months)
        )
        next_payment_dt = schedule_entries[0].due_date if schedule_entries else None

        loan = Loan(
            user_id=user_id,
            name=payload.name,
            loan_type=payload.loan_type,
            lender=payload.lender,
            principal_amount=principal,
            outstanding_principal=outstanding,
            annual_interest_rate=Decimal(payload.annual_interest_rate).quantize(
                Decimal("0.0001"), rounding=ROUND_HALF_UP
            ),
            interest_type=payload.interest_type,
            tenure_months=len(schedule_entries) or payload.tenure_months,
            emi_amount=emi,
            start_date=start_dt,
            end_date=end_dt,
            next_payment_date=next_payment_dt,
            currency=payload.currency,
            status="active",
        )
        await self.repo.create(loan)

        installments = [
            LoanInstallment(
                loan_id=loan.id,
                installment_number=entry.installment_number,
                due_date=entry.due_date,
                principal_component=entry.principal_component,
                interest_component=entry.interest_component,
                total_amount=entry.total_amount,
                paid_amount=_ZERO,
                remaining_principal=entry.remaining_principal,
                status="pending",
            )
            for entry in schedule_entries
        ]
        await self.repo.add_installments(installments)

        await self.audit.record(
            user_id=user_id,
            action="loan.create",
            entity_type="loan",
            entity_id=loan.id,
            metadata={
                "loan_type": loan.loan_type,
                "principal_amount": str(principal),
                "emi_amount": str(emi),
                "installments": len(installments),
            },
        )
        await self.session.commit()
        await invalidate_analytics_for_user(user_id)
        created = await self.repo.get_by_id_for_user(
            loan_id=loan.id,
            user_id=user_id,
            include_children=True,
        )
        assert created is not None
        return self._to_detail_response(created)

    async def list_loans(
        self,
        *,
        user_id: UUID,
        status: str | None = None,
        loan_type: str | None = None,
        currency: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[LoanResponse], int]:
        items, total = await self.repo.list_for_user(
            user_id=user_id,
            status=status,
            loan_type=loan_type,
            currency=currency,
            page=page,
            page_size=page_size,
        )
        return [_to_loan_response(item) for item in items], total

    async def get_loan_detail(self, *, user_id: UUID, loan_id: UUID) -> LoanDetailResponse:
        loan = await self.repo.get_by_id_for_user(
            loan_id=loan_id,
            user_id=user_id,
            include_children=True,
        )
        if loan is None:
            raise LoanNotFoundError(message="Loan not found.")
        return self._to_detail_response(loan)

    async def update_loan(
        self,
        *,
        user_id: UUID,
        loan_id: UUID,
        payload: LoanUpdate,
    ) -> LoanResponse:
        loan = await self.repo.get_by_id_for_user(
            loan_id=loan_id,
            user_id=user_id,
            with_for_update=True,
            include_children=True,
        )
        if loan is None:
            raise LoanNotFoundError(message="Loan not found.")

        if payload.name is not None:
            loan.name = payload.name
        if payload.lender is not None:
            loan.lender = payload.lender
        if payload.status is not None:
            loan.status = payload.status

        await self.audit.record(
            user_id=user_id,
            action="loan.update",
            entity_type="loan",
            entity_id=loan.id,
            metadata=payload.model_dump(mode="json", exclude_none=True),
        )
        await self.session.commit()
        await invalidate_analytics_for_user(user_id)
        await self.session.refresh(loan)
        return _to_loan_response(loan)

    async def delete_loan(self, *, user_id: UUID, loan_id: UUID) -> None:
        loan = await self.repo.get_by_id_for_user(
            loan_id=loan_id,
            user_id=user_id,
            with_for_update=True,
        )
        if loan is None:
            raise LoanNotFoundError(message="Loan not found.")
        await self.session.delete(loan)
        await self.audit.record(
            user_id=user_id,
            action="loan.delete",
            entity_type="loan",
            entity_id=loan.id,
        )
        await self.session.commit()
        await invalidate_analytics_for_user(user_id)

    async def get_schedule(
        self,
        *,
        user_id: UUID,
        loan_id: UUID,
    ) -> list[LoanInstallmentResponse]:
        loan = await self.repo.get_by_id_for_user(loan_id=loan_id, user_id=user_id)
        if loan is None:
            raise LoanNotFoundError(message="Loan not found.")
        rows = await self.repo.list_installments(loan_id=loan.id)
        return [LoanInstallmentResponse.model_validate(row) for row in rows]

    async def list_payments(
        self,
        *,
        user_id: UUID,
        loan_id: UUID,
    ) -> list[LoanPaymentResponse]:
        loan = await self.repo.get_by_id_for_user(loan_id=loan_id, user_id=user_id)
        if loan is None:
            raise LoanNotFoundError(message="Loan not found.")
        rows = await self.repo.list_payments(loan_id=loan.id, user_id=user_id)
        return [LoanPaymentResponse.model_validate(row) for row in rows]

    async def get_overview(
        self,
        *,
        user_id: UUID,
        currency: str = "INR",
    ) -> LoansOverviewResponse:
        loans = await self.repo.list_active_for_user(user_id=user_id, currency=currency)
        now = datetime.now(UTC)
        horizon = now + timedelta(days=30)

        total_principal = sum((Decimal(loan.principal_amount) for loan in loans), _ZERO).quantize(
            MONEY_QUANTIZE, rounding=ROUND_HALF_UP
        )
        total_outstanding = sum(
            (Decimal(loan.outstanding_principal) for loan in loans), _ZERO
        ).quantize(MONEY_QUANTIZE, rounding=ROUND_HALF_UP)
        total_emi = sum((Decimal(loan.emi_amount) for loan in loans), _ZERO).quantize(
            MONEY_QUANTIZE, rounding=ROUND_HALF_UP
        )

        overdue_count = 0
        upcoming_30d = _ZERO
        for loan in loans:
            for inst in loan.installments:
                due_dt = _as_utc(inst.due_date)
                remaining_inst = max(_ZERO, Decimal(inst.total_amount) - Decimal(inst.paid_amount))
                if inst.status == "overdue" or (
                    inst.status in ("pending", "partial") and due_dt < now
                ):
                    overdue_count += 1
                elif inst.status in ("pending", "partial") and now <= due_dt <= horizon:
                    upcoming_30d += remaining_inst

        return LoansOverviewResponse(
            currency=currency,
            active_loans_count=len(loans),
            total_principal=total_principal,
            total_outstanding_principal=total_outstanding,
            total_monthly_emi=total_emi,
            overdue_installments_count=overdue_count,
            upcoming_installments_30d_amount=upcoming_30d.quantize(
                MONEY_QUANTIZE, rounding=ROUND_HALF_UP
            ),
        )

    @staticmethod
    def calculate_emi_preview(payload: EMICalculationRequest) -> EMICalculationResponse:
        emi, entries = generate_amortization_schedule(
            principal_amount=payload.principal_amount,
            annual_interest_rate=payload.annual_interest_rate,
            tenure_months=payload.tenure_months,
            start_date=_as_utc(payload.start_date),
            interest_type=payload.interest_type,
        )
        total_interest = sum((e.interest_component for e in entries), _ZERO).quantize(
            MONEY_QUANTIZE, rounding=ROUND_HALF_UP
        )
        total_payable = (Decimal(payload.principal_amount) + total_interest).quantize(
            MONEY_QUANTIZE, rounding=ROUND_HALF_UP
        )

        sim_total_interest: Decimal | None = None
        interest_saved: Decimal | None = None
        sim_tenure: int | None = None
        months_saved: int | None = None
        if payload.interest_type == "reducing_balance" and (
            payload.extra_monthly_payment > _ZERO or payload.lump_sum_prepayment > _ZERO
        ):
            sim = simulate_prepayment(
                principal_amount=payload.principal_amount,
                annual_interest_rate=payload.annual_interest_rate,
                tenure_months=payload.tenure_months,
                extra_monthly_payment=payload.extra_monthly_payment,
                lump_sum_prepayment=payload.lump_sum_prepayment,
                prepayment_month=payload.prepayment_month,
            )
            sim_total_interest = sim.simulated_total_interest
            interest_saved = sim.interest_saved
            sim_tenure = sim.simulated_tenure_months
            months_saved = sim.months_saved

        schedule_items = (
            [
                AmortizationScheduleItem(
                    installment_number=e.installment_number,
                    due_date=e.due_date,
                    principal_component=e.principal_component,
                    interest_component=e.interest_component,
                    total_amount=e.total_amount,
                    remaining_principal=e.remaining_principal,
                )
                for e in entries
            ]
            if payload.include_schedule
            else []
        )

        return EMICalculationResponse(
            principal_amount=Decimal(payload.principal_amount).quantize(
                MONEY_QUANTIZE, rounding=ROUND_HALF_UP
            ),
            annual_interest_rate=payload.annual_interest_rate,
            tenure_months=payload.tenure_months,
            interest_type=payload.interest_type,
            emi_amount=emi,
            total_interest=total_interest,
            total_payable=total_payable,
            simulated_total_interest=sim_total_interest,
            interest_saved=interest_saved,
            simulated_tenure_months=sim_tenure,
            months_saved=months_saved,
            schedule=schedule_items,
        )

    @staticmethod
    def _to_detail_response(loan: Loan) -> LoanDetailResponse:
        base = _to_loan_response(loan)
        return LoanDetailResponse(
            **base.model_dump(),
            installments=[
                LoanInstallmentResponse.model_validate(inst) for inst in loan.installments
            ],
            payments=[LoanPaymentResponse.model_validate(pay) for pay in loan.payments],
        )
