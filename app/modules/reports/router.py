"""Financial Reports & PDF/CSV Export endpoints (/api/v1/reports/*)."""

from typing import cast
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, Query, Response, status
from sqlalchemy.engine import Engine
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.config import Settings
from app.core.constants import DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE
from app.core.responses import APIResponse, PaginatedResponse, PaginationMeta
from app.dependencies import AuthContext, get_app_settings, get_current_auth_context, get_db
from app.modules.reports.schemas import ReportCreateRequest, ReportResponse
from app.modules.reports.service import FinancialReportService, run_report_generation_job

router = APIRouter(prefix="/reports", tags=["Financial Reports"])


def _get_report_service(
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> FinancialReportService:
    return FinancialReportService(session=db, settings=settings)


@router.post(
    "",
    response_model=APIResponse[ReportResponse],
    status_code=status.HTTP_202_ACCEPTED,
    summary="Queue asynchronous financial report generation (PDF/CSV/JSON)",
)
async def create_report(
    payload: ReportCreateRequest,
    background_tasks: BackgroundTasks,
    auth: AuthContext = Depends(get_current_auth_context),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
    service: FinancialReportService = Depends(_get_report_service),
) -> APIResponse[ReportResponse]:
    report = await service.create_report_request(user_id=auth.user.id, payload=payload)
    # Build an independent session factory bound to the active engine for background work.
    raw_bind = db.get_bind()
    async_bind = (
        AsyncEngine(raw_bind) if isinstance(raw_bind, Engine) else cast(AsyncEngine, raw_bind)
    )
    bg_factory = async_sessionmaker(bind=async_bind, class_=AsyncSession, expire_on_commit=False)
    background_tasks.add_task(
        run_report_generation_job,
        report_id=report.id,
        session_factory=bg_factory,
        settings=settings,
    )
    return APIResponse(data=report, message="Report generation queued")


@router.get(
    "",
    response_model=PaginatedResponse[ReportResponse],
    summary="List user-owned generated financial reports",
)
async def list_reports(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    auth: AuthContext = Depends(get_current_auth_context),
    service: FinancialReportService = Depends(_get_report_service),
) -> PaginatedResponse[ReportResponse]:
    items, total = await service.list_reports(
        user_id=auth.user.id,
        page=page,
        page_size=page_size,
    )
    total_pages = max(1, (total + page_size - 1) // page_size)
    return PaginatedResponse(
        data=items,
        meta=PaginationMeta(
            page=page,
            page_size=page_size,
            total_items=total,
            total_pages=total_pages,
            has_next=page < total_pages,
            has_prev=page > 1,
        ),
    )


@router.get(
    "/{report_id}",
    response_model=APIResponse[ReportResponse],
    summary="Get financial report status and summary metadata",
)
async def get_report(
    report_id: UUID,
    auth: AuthContext = Depends(get_current_auth_context),
    service: FinancialReportService = Depends(_get_report_service),
) -> APIResponse[ReportResponse]:
    row = await service.get_report(user_id=auth.user.id, report_id=report_id)
    return APIResponse(data=row)


@router.get(
    "/{report_id}/download",
    summary="Download completed PDF, CSV, or JSON report artifact",
)
async def download_report(
    report_id: UUID,
    auth: AuthContext = Depends(get_current_auth_context),
    service: FinancialReportService = Depends(_get_report_service),
) -> Response:
    content, media_type, filename = await service.read_report_artifact(
        user_id=auth.user.id,
        report_id=report_id,
    )
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
