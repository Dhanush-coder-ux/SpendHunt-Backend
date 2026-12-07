"""Asynchronous financial reporting aggregation, PDF/CSV serialization, and secure storage."""

import json
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings, get_settings
from app.core.logging import get_logger
from app.integrations.storage import get_report_storage_provider
from app.modules.analytics.service import FinancialSummaryService
from app.modules.reports.csv_exporter import build_financial_report_csv
from app.modules.reports.exceptions import (
    ReportNotFoundError,
    ReportNotReadyError,
)
from app.modules.reports.models import FinancialReport
from app.modules.reports.pdf_exporter import build_financial_report_pdf
from app.modules.reports.repository import FinancialReportRepository
from app.modules.reports.schemas import ReportCreateRequest, ReportResponse, ReportTypeLiteral

logger = get_logger(__name__)


def resolve_report_window(
    *,
    report_type: ReportTypeLiteral,
    as_of: datetime | None = None,
) -> tuple[datetime, datetime]:
    """Compute UTC `[period_start, period_end]` for weekly/monthly/quarterly/yearly reports."""
    ref = as_of or datetime.now(UTC)
    end = ref.replace(tzinfo=UTC) if ref.tzinfo is None else ref.astimezone(UTC)

    if report_type == "weekly":
        start = (end - timedelta(days=6)).replace(hour=0, minute=0, second=0, microsecond=0)
    elif report_type == "monthly":
        start = end.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    elif report_type == "quarterly":
        quarter_start_month = ((end.month - 1) // 3) * 3 + 1
        start = end.replace(
            month=quarter_start_month, day=1, hour=0, minute=0, second=0, microsecond=0
        )
    else:  # yearly
        start = end.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0)

    return start, end


def resolve_reports_base_dir(settings: Settings | None = None) -> Path:
    """Resolve and ensure root directory for generated report artifacts."""
    cfg = settings or get_settings()
    base = (
        Path(cfg.REPORTS_STORAGE_DIR)
        if cfg.REPORTS_STORAGE_DIR.strip()
        else Path(tempfile.gettempdir()) / "finpilot_reports"
    )
    resolved = base.resolve()
    resolved.mkdir(parents=True, exist_ok=True)
    return resolved


class FinancialReportService:
    """Orchestrates async report queuing, content aggregation, storage upload, and download."""

    def __init__(self, session: AsyncSession, settings: Settings | None = None) -> None:
        self._session = session
        self._repo = FinancialReportRepository(session)
        self._settings = settings or get_settings()
        self._storage = get_report_storage_provider(self._settings)

    async def create_report_request(
        self,
        *,
        user_id: UUID,
        payload: ReportCreateRequest,
    ) -> ReportResponse:
        period_start, period_end = resolve_report_window(
            report_type=payload.report_type, as_of=payload.as_of
        )
        report = FinancialReport(
            user_id=user_id,
            report_type=payload.report_type,
            export_format=payload.export_format,
            currency=payload.currency,
            period_start=period_start,
            period_end=period_end,
            status="pending",
        )
        await self._repo.create(report)
        await self._session.commit()
        await self._session.refresh(report)
        return ReportResponse.model_validate(report)

    async def build_report_summary(
        self,
        *,
        user_id: UUID,
        currency: str,
        report_type: ReportTypeLiteral,
        period_start: datetime,
        period_end: datetime,
    ) -> dict[str, Any]:
        """Collect authoritative metrics across all core & M4/M5 analytics engines."""
        analytics = FinancialSummaryService(self._session)
        income_sum = await analytics.get_flow_summary(
            user_id=user_id,
            flow_type="income",
            currency=currency,
            period="custom",
            start_date=period_start,
            end_date=period_end,
        )
        expense_sum = await analytics.get_flow_summary(
            user_id=user_id,
            flow_type="expense",
            currency=currency,
            period="custom",
            start_date=period_start,
            end_date=period_end,
        )
        cat_break = await analytics.get_category_breakdown(
            user_id=user_id,
            transaction_type="expense",
            currency=currency,
            period="custom",
            start_date=period_start,
            end_date=period_end,
        )
        cash_flow = await analytics.get_cashflow(
            user_id=user_id,
            currency=currency,
            period="custom",
            start_date=period_start,
            end_date=period_end,
        )
        budgets_perf = await analytics.get_budget_performance(user_id=user_id, currency=currency)
        savings_prog = await analytics.get_savings_progress(user_id=user_id, currency=currency)
        net_worth = await analytics.get_net_worth(user_id=user_id, currency=currency)
        obligations = await analytics.get_financial_obligations(user_id=user_id, currency=currency)

        raw: dict[str, Any] = {
            "report_type": report_type,
            "currency": currency,
            "period_start": period_start.isoformat(),
            "period_end": period_end.isoformat(),
            "income_summary": income_sum.model_dump(mode="json"),
            "expense_summary": expense_sum.model_dump(mode="json"),
            "category_breakdown": [item.model_dump(mode="json") for item in cat_break.items],
            "cash_flow": cash_flow.model_dump(mode="json"),
            "savings_progress": savings_prog.model_dump(mode="json"),
            "budget_performance": budgets_perf.model_dump(mode="json"),
            "net_worth": net_worth.model_dump(mode="json"),
            "financial_obligations": obligations.model_dump(mode="json"),
        }
        return json.loads(json.dumps(raw, default=str))  # type: ignore[no-any-return]

    async def process_report(self, *, report_id: UUID) -> None:
        """Execute full report aggregation, file generation, and atomic completion update."""
        report = await self._repo.get_by_id(report_id)
        if report is None:
            return
        report.status = "processing"
        await self._session.commit()

        try:
            r_type: ReportTypeLiteral = report.report_type  # type: ignore[assignment]
            summary = await self.build_report_summary(
                user_id=report.user_id,
                currency=report.currency,
                report_type=r_type,
                period_start=report.period_start,
                period_end=report.period_end,
            )

            if report.export_format == "pdf":
                content = build_financial_report_pdf(summary)
                ext = "pdf"
                content_type = "application/pdf"
            elif report.export_format == "csv":
                content = build_financial_report_csv(summary)
                ext = "csv"
                content_type = "text/csv; charset=utf-8"
            else:
                content = json.dumps(summary, indent=2, default=str).encode("utf-8")
                ext = "json"
                content_type = "application/json"

            file_name = f"finpilot_{report.report_type}_{report.id}.{ext}"
            stored = await self._storage.save_artifact(
                user_id=report.user_id,
                file_name=file_name,
                content=content,
                content_type=content_type,
            )

            report.summary_json = summary
            report.file_name = stored.file_name
            report.file_path = stored.storage_uri
            report.file_size_bytes = stored.size_bytes
            report.status = "completed"
            report.completed_at = datetime.now(UTC)
            await self._session.commit()
        except Exception as exc:
            logger.exception(
                "Financial report generation failed", extra={"report_id": str(report_id)}
            )
            report.status = "failed"
            report.error_message = str(exc)[:500]
            await self._session.commit()

    async def list_reports(
        self, *, user_id: UUID, page: int = 1, page_size: int = 20
    ) -> tuple[list[ReportResponse], int]:
        rows, total = await self._repo.list_for_user(
            user_id=user_id, page=page, page_size=page_size
        )
        return [ReportResponse.model_validate(r) for r in rows], total

    async def get_report(self, *, user_id: UUID, report_id: UUID) -> ReportResponse:
        report = await self._repo.get_by_id_for_user(report_id=report_id, user_id=user_id)
        if report is None:
            raise ReportNotFoundError(message="Financial report not found.")
        return ReportResponse.model_validate(report)

    async def read_report_artifact(
        self, *, user_id: UUID, report_id: UUID
    ) -> tuple[bytes, str, str]:
        """Validate strict ownership & path safety and return (bytes, media_type, filename)."""
        report = await self._repo.get_by_id_for_user(report_id=report_id, user_id=user_id)
        if report is None:
            raise ReportNotFoundError(message="Financial report not found.")
        if report.status != "completed" or not report.file_path or not report.file_name:
            raise ReportNotReadyError(
                message=f"Report is currently '{report.status}' and not ready for download."
            )

        data_bytes = await self._storage.read_artifact(
            user_id=user_id,
            storage_uri=report.file_path,
            file_name=report.file_name,
        )
        if data_bytes is None:
            raise ReportNotFoundError(message="Report artifact file not found.")

        media_map = {
            "pdf": "application/pdf",
            "csv": "text/csv; charset=utf-8",
            "json": "application/json",
        }
        media_type = media_map.get(report.export_format, "application/octet-stream")
        return data_bytes, media_type, report.file_name


async def run_report_generation_job(
    *,
    report_id: UUID,
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    """Standalone background coroutine generating a queued report safely."""
    async with session_factory() as session:
        service = FinancialReportService(session=session, settings=settings)
        await service.process_report(report_id=report_id)
