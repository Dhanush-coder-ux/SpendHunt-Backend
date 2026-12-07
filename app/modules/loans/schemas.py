"""Pydantic v2 schemas for loans, installments, repayments, and EMI calculation."""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.constants import SUPPORTED_CURRENCIES

LoanTypeLiteral = Literal[
    "personal",
    "home",
    "vehicle",
    "education",
    "credit_card",
    "other",
]
InterestTypeLiteral = Literal["reducing_balance", "flat_rate"]
LoanStatusLiteral = Literal["active", "closed", "defaulted"]
InstallmentStatusLiteral = Literal["pending", "partial", "paid", "overdue"]


def _normalize_currency(value: str) -> str:
    code = value.strip().upper()
    if code not in SUPPORTED_CURRENCIES:
        raise ValueError(f"Unsupported currency code '{code}'")
    return code


class LoanCreate(BaseModel):
    """Payload to create a loan and generate its amortization schedule."""

    name: str = Field(..., min_length=1, max_length=150)
    loan_type: LoanTypeLiteral
    lender: str = Field(default="Bank", min_length=1, max_length=120)
    principal_amount: Decimal = Field(..., gt=Decimal("0"))
    outstanding_principal: Decimal | None = Field(default=None, gt=Decimal("0"))
    annual_interest_rate: Decimal = Field(..., ge=Decimal("0"), le=Decimal("100"))
    interest_type: InterestTypeLiteral = "reducing_balance"
    tenure_months: int = Field(..., ge=1, le=600)
    emi_amount: Decimal | None = Field(default=None, gt=Decimal("0"))
    start_date: datetime
    currency: str = Field(default="INR", min_length=3, max_length=3)

    @field_validator("currency")
    @classmethod
    def validate_currency(cls, value: str) -> str:
        return _normalize_currency(value)

    @field_validator("name", "lender")
    @classmethod
    def strip_text(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Field must not be blank")
        return stripped


class LoanUpdate(BaseModel):
    """Payload to update mutable loan metadata or status."""

    name: str | None = Field(default=None, min_length=1, max_length=150)
    lender: str | None = Field(default=None, min_length=1, max_length=120)
    status: LoanStatusLiteral | None = None

    @field_validator("name", "lender")
    @classmethod
    def strip_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("Field must not be blank")
        return stripped


class LoanPaymentCreate(BaseModel):
    """Payload to record a loan EMI or prepayment, optionally debiting a cash account."""

    amount: Decimal = Field(..., gt=Decimal("0"))
    payment_date: datetime = Field(default_factory=lambda: datetime.now(UTC))
    account_id: UUID | None = None
    category_id: UUID | None = None
    installment_id: UUID | None = None


class EMICalculationRequest(BaseModel):
    """Input for stateless EMI + schedule + prepayment calculation endpoint."""

    principal_amount: Decimal = Field(..., gt=Decimal("0"))
    annual_interest_rate: Decimal = Field(..., ge=Decimal("0"), le=Decimal("100"))
    tenure_months: int = Field(..., ge=1, le=600)
    interest_type: InterestTypeLiteral = "reducing_balance"
    start_date: datetime = Field(default_factory=lambda: datetime.now(UTC))
    extra_monthly_payment: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    lump_sum_prepayment: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    prepayment_month: int = Field(default=1, ge=1, le=600)
    include_schedule: bool = True


class AmortizationScheduleItem(BaseModel):
    """Single preview installment in an EMI calculation response."""

    installment_number: int
    due_date: datetime
    principal_component: Decimal
    interest_component: Decimal
    total_amount: Decimal
    remaining_principal: Decimal


class EMICalculationResponse(BaseModel):
    """Result returned by POST /api/v1/loans/calculate-emi."""

    principal_amount: Decimal
    annual_interest_rate: Decimal
    tenure_months: int
    interest_type: InterestTypeLiteral
    emi_amount: Decimal
    total_interest: Decimal
    total_payable: Decimal
    simulated_total_interest: Decimal | None = None
    interest_saved: Decimal | None = None
    simulated_tenure_months: int | None = None
    months_saved: int | None = None
    schedule: list[AmortizationScheduleItem] = Field(default_factory=list)


class LoanInstallmentResponse(BaseModel):
    """Serialized amortization installment."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    loan_id: UUID
    installment_number: int
    due_date: datetime
    principal_component: Decimal
    interest_component: Decimal
    total_amount: Decimal
    paid_amount: Decimal
    remaining_principal: Decimal
    status: InstallmentStatusLiteral


class LoanPaymentResponse(BaseModel):
    """Serialized loan payment entry."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    loan_id: UUID
    installment_id: UUID | None = None
    amount: Decimal
    principal_paid: Decimal
    interest_paid: Decimal
    payment_date: datetime
    payment_status: Literal["completed", "partial"]
    transaction_id: UUID | None = None
    created_at: datetime


class LoanResponse(BaseModel):
    """Serialized loan summary with progress fields."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    name: str
    loan_type: LoanTypeLiteral
    lender: str
    principal_amount: Decimal
    outstanding_principal: Decimal
    annual_interest_rate: Decimal
    interest_type: InterestTypeLiteral
    tenure_months: int
    emi_amount: Decimal
    start_date: datetime
    end_date: datetime
    next_payment_date: datetime | None = None
    currency: str
    status: LoanStatusLiteral
    paid_installments_count: int = 0
    overdue_installments_count: int = 0
    progress_percentage: Decimal = Decimal("0.00")
    created_at: datetime
    updated_at: datetime


class LoanDetailResponse(LoanResponse):
    """Loan response including schedule and payment history."""

    installments: list[LoanInstallmentResponse] = Field(default_factory=list)
    payments: list[LoanPaymentResponse] = Field(default_factory=list)


class LoansOverviewResponse(BaseModel):
    """Aggregated liability summary across user's active loans."""

    currency: str
    active_loans_count: int
    total_principal: Decimal
    total_outstanding_principal: Decimal
    total_monthly_emi: Decimal
    overdue_installments_count: int
    upcoming_installments_30d_amount: Decimal
