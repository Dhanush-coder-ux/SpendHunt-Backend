"""Loan repayment allocation, ledger outflow linkage, and idempotency handling."""

from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import MONEY_QUANTIZE
from app.modules.analytics.cache import invalidate_analytics_for_user
from app.modules.audit.service import AuditService
from app.modules.loans.exceptions import (
    LoanNotFoundError,
    LoanStateError,
    LoanValidationError,
)
from app.modules.loans.models import LoanInstallment, LoanPayment
from app.modules.loans.repository import LoanRepository
from app.modules.loans.schemas import LoanPaymentCreate, LoanPaymentResponse
from app.modules.transactions.idempotency import IdempotencyService, compute_request_hash
from app.modules.transactions.schemas import TransactionCreate
from app.modules.transactions.service import TransactionService

_ZERO = Decimal("0.00")


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


class LoanRepaymentService:
    """Executes atomic loan EMI repayments and optional double-entry account outflows."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo = LoanRepository(session)
        self.idempotency = IdempotencyService(session)
        self.audit = AuditService(session)

    async def record_payment(
        self,
        *,
        user_id: UUID,
        loan_id: UUID,
        payload: LoanPaymentCreate,
        idempotency_key: str | None = None,
    ) -> tuple[LoanPaymentResponse, bool]:
        """Record an EMI/partial/prepayment on a loan, returning (response, is_replay)."""
        operation = f"loan_payment:{loan_id}"
        request_hash = compute_request_hash(payload.model_dump(mode="json", exclude_unset=True))
        if idempotency_key:
            replay = await self.idempotency.get_replay_record(
                user_id=user_id,
                operation=operation,
                idempotency_key=idempotency_key,
                request_hash=request_hash,
            )
            if replay is not None:
                return LoanPaymentResponse.model_validate(replay.response_body), True

        loan = await self.repo.get_by_id_for_user(
            loan_id=loan_id,
            user_id=user_id,
            with_for_update=True,
            include_children=True,
        )
        if loan is None:
            raise LoanNotFoundError(message="Loan not found.")
        if loan.status == "closed":
            raise LoanStateError(message="Cannot record a payment on an already closed loan.")

        payment_amount = Decimal(payload.amount).quantize(MONEY_QUANTIZE, rounding=ROUND_HALF_UP)
        outstanding = Decimal(loan.outstanding_principal).quantize(
            MONEY_QUANTIZE, rounding=ROUND_HALF_UP
        )
        if outstanding <= _ZERO:
            raise LoanStateError(message="Loan has no remaining outstanding principal.")

        open_installments = [
            inst for inst in loan.installments if inst.status in ("pending", "partial", "overdue")
        ]
        target_inst: LoanInstallment | None = None
        if payload.installment_id is not None:
            target_inst = next(
                (inst for inst in open_installments if inst.id == payload.installment_id),
                None,
            )
            if target_inst is None:
                raise LoanNotFoundError(
                    message="Specified open loan installment not found on this loan.",
                )
        elif open_installments:
            target_inst = open_installments[0]

        remaining_cash = payment_amount
        interest_paid = _ZERO
        principal_paid = _ZERO
        payment_status = "completed"

        if target_inst is not None:
            inst_remaining = max(
                _ZERO,
                (Decimal(target_inst.total_amount) - Decimal(target_inst.paid_amount)).quantize(
                    MONEY_QUANTIZE, rounding=ROUND_HALF_UP
                ),
            )
            # Determine unpaid interest portion first, then principal portion on target installment.
            already_paid = Decimal(target_inst.paid_amount)
            unpaid_interest = max(
                _ZERO,
                (Decimal(target_inst.interest_component) - already_paid).quantize(
                    MONEY_QUANTIZE, rounding=ROUND_HALF_UP
                ),
            )
            inst_interest = min(remaining_cash, unpaid_interest)
            remaining_after_interest = (remaining_cash - inst_interest).quantize(
                MONEY_QUANTIZE, rounding=ROUND_HALF_UP
            )
            unpaid_principal = max(
                _ZERO,
                (inst_remaining - unpaid_interest).quantize(MONEY_QUANTIZE, rounding=ROUND_HALF_UP),
            )
            inst_principal = min(remaining_after_interest, unpaid_principal, outstanding)

            applied_to_inst = (inst_interest + inst_principal).quantize(
                MONEY_QUANTIZE, rounding=ROUND_HALF_UP
            )
            target_inst.paid_amount = (Decimal(target_inst.paid_amount) + applied_to_inst).quantize(
                MONEY_QUANTIZE, rounding=ROUND_HALF_UP
            )
            if target_inst.paid_amount >= Decimal(target_inst.total_amount):
                target_inst.status = "paid"
            else:
                target_inst.status = "partial"
                payment_status = "partial"

            interest_paid = (interest_paid + inst_interest).quantize(
                MONEY_QUANTIZE, rounding=ROUND_HALF_UP
            )
            principal_paid = (principal_paid + inst_principal).quantize(
                MONEY_QUANTIZE, rounding=ROUND_HALF_UP
            )
            remaining_cash = (remaining_cash - applied_to_inst).quantize(
                MONEY_QUANTIZE, rounding=ROUND_HALF_UP
            )

            # Apply any extra payment above the installment directly toward principal prepayment.
            if remaining_cash > _ZERO:
                remaining_principal_cap = max(_ZERO, outstanding - principal_paid)
                if remaining_cash > remaining_principal_cap:
                    payoff_cap = outstanding + interest_paid
                    raise LoanValidationError(
                        message=f"Payment exceeds remaining loan payoff ({payoff_cap}).",
                    )
                principal_paid = (principal_paid + remaining_cash).quantize(
                    MONEY_QUANTIZE, rounding=ROUND_HALF_UP
                )
        else:
            if payment_amount > outstanding:
                raise LoanValidationError(
                    message=f"Payment exceeds remaining outstanding principal ({outstanding}).",
                )
            principal_paid = payment_amount

        new_outstanding = max(
            _ZERO,
            (outstanding - principal_paid).quantize(MONEY_QUANTIZE, rounding=ROUND_HALF_UP),
        )
        loan.outstanding_principal = new_outstanding

        if new_outstanding == _ZERO:
            loan.status = "closed"
            loan.next_payment_date = None
            for inst in loan.installments:
                if inst.status != "paid":
                    inst.status = "paid"
                    inst.remaining_principal = _ZERO
        else:
            remaining_open = [
                inst
                for inst in loan.installments
                if inst.status in ("pending", "partial", "overdue")
            ]
            loan.next_payment_date = remaining_open[0].due_date if remaining_open else None

        tx_id: UUID | None = None
        payment_dt = _as_utc(payload.payment_date)
        if payload.account_id is not None:
            tx_service = TransactionService(self.session)
            tx_resp, _ = await tx_service.create_transaction(
                user_id=user_id,
                payload=TransactionCreate(
                    account_id=payload.account_id,
                    transaction_type="expense",
                    amount=payment_amount,
                    currency=loan.currency,
                    description=f"Loan repayment: {loan.name}",
                    merchant=loan.lender,
                    category_id=payload.category_id,
                    transaction_date=payment_dt,
                    notes=f"Principal: {principal_paid}, Interest: {interest_paid}",
                ),
                auto_commit=False,
            )
            tx_id = tx_resp.id

        payment = LoanPayment(
            loan_id=loan.id,
            installment_id=target_inst.id if target_inst is not None else None,
            user_id=user_id,
            amount=payment_amount,
            principal_paid=principal_paid,
            interest_paid=interest_paid,
            payment_date=payment_dt,
            payment_status=payment_status,
            transaction_id=tx_id,
        )
        await self.repo.add_payment(payment)

        response = LoanPaymentResponse.model_validate(payment)
        if idempotency_key:
            await self.idempotency.save_record(
                user_id=user_id,
                operation=operation,
                idempotency_key=idempotency_key,
                request_hash=request_hash,
                status_code=201,
                response_body=response.model_dump(mode="json"),
                resource_id=payment.id,
            )

        await self.audit.record(
            user_id=user_id,
            action="loan.payment",
            entity_type="loan",
            entity_id=loan.id,
            metadata={
                "payment_id": str(payment.id),
                "amount": str(payment_amount),
                "principal_paid": str(principal_paid),
                "interest_paid": str(interest_paid),
                "outstanding_principal": str(new_outstanding),
                "transaction_id": str(tx_id) if tx_id else None,
            },
        )
        await self.session.commit()
        await invalidate_analytics_for_user(user_id)
        await self.session.refresh(payment)
        return LoanPaymentResponse.model_validate(payment), False
