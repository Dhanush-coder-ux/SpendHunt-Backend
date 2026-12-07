"""Pydantic v2 schemas for Financial Insights."""

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict

InsightSeverityLiteral = Literal["info", "positive", "warning", "critical"]
InsightStatusLiteral = Literal["unread", "read", "dismissed"]


class InsightResponse(BaseModel):
    """Serialized rule-based financial insight."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    insight_type: str
    severity: InsightSeverityLiteral
    title: str
    description: str
    supporting_metrics: dict[str, Any]
    period_label: str
    period_start: datetime
    period_end: datetime
    status: InsightStatusLiteral
    read_at: datetime | None = None
    created_at: datetime
