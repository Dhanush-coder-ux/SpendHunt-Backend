"""Pydantic v2 schemas for weekly, monthly, quarterly, and yearly financial reports."""

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.constants import SUPPORTED_CURRENCIES

ReportTypeLiteral = Literal["weekly", "monthly", "quarterly", "yearly"]
ReportFormatLiteral = Literal["pdf", "csv", "json"]
ReportStatusLiteral = Literal["pending", "processing", "completed", "failed"]


class ReportCreateRequest(BaseModel):
    """Request payload to queue asynchronous generation of a financial report."""

    report_type: ReportTypeLiteral = "monthly"
    export_format: ReportFormatLiteral = "pdf"
    currency: str = Field(default="INR", min_length=3, max_length=3)
    as_of: datetime | None = None

    @field_validator("currency")
    @classmethod
    def normalize_currency(cls, value: str) -> str:
        code = value.strip().upper()
        if code not in SUPPORTED_CURRENCIES:
            raise ValueError(f"Unsupported currency code '{code}'")
        return code


class ReportResponse(BaseModel):
    """Serialized metadata and status of a generated financial report."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    report_type: ReportTypeLiteral
    export_format: ReportFormatLiteral
    currency: str
    period_start: datetime
    period_end: datetime
    status: ReportStatusLiteral
    file_name: str | None = None
    file_size_bytes: int | None = None
    summary_json: dict[str, Any] | None = None
    error_message: str | None = None
    completed_at: datetime | None = None
    created_at: datetime
