"""Standardized API response envelopes and error handlers."""

from datetime import UTC, datetime
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.core.exceptions import FinPilotError
from app.core.logging import get_logger, request_id_ctx

logger = get_logger(__name__)


class ErrorDetail(BaseModel):
    """Standardized error payload returned by all endpoints."""

    code: str
    message: str
    details: dict[str, Any] | list[Any] | None = None
    request_id: str | None = None
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ErrorResponse(BaseModel):
    """Envelope for error responses."""

    success: bool = False
    error: ErrorDetail


class APIResponse[T](BaseModel):
    """Consistent success envelope for API responses."""

    success: bool = True
    data: T
    message: str | None = None
    request_id: str | None = Field(default_factory=lambda: request_id_ctx.get())


class PaginationMeta(BaseModel):
    """Pagination metadata for list endpoints."""

    page: int
    page_size: int
    total_items: int
    total_pages: int


class PaginatedResponse[T](BaseModel):
    """Consistent paginated list response envelope."""

    success: bool = True
    data: list[T]
    meta: PaginationMeta
    request_id: str | None = Field(default_factory=lambda: request_id_ctx.get())


def register_exception_handlers(app: FastAPI) -> None:
    """Register global exception handlers so internal stack traces never leak."""

    @app.exception_handler(FinPilotError)
    async def finpilot_error_handler(request: Request, exc: FinPilotError) -> JSONResponse:
        req_id = request_id_ctx.get()
        logger.warning(
            "Domain error handled",
            extra={
                "error_code": exc.error_code,
                "status_code": exc.status_code,
                "path": request.url.path,
            },
        )
        payload = ErrorResponse(
            error=ErrorDetail(
                code=exc.error_code,
                message=exc.message,
                details=exc.details,
                request_id=req_id,
            )
        )
        return JSONResponse(status_code=exc.status_code, content=payload.model_dump(mode="json"))

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        req_id = request_id_ctx.get()
        sanitized_errors = [
            {
                "loc": [str(part) for part in err.get("loc", ())],
                "msg": str(err.get("msg", "Invalid value")),
                "type": str(err.get("type", "value_error")),
            }
            for err in exc.errors()
        ]
        payload = ErrorResponse(
            error=ErrorDetail(
                code="request_validation_error",
                message="Request validation failed.",
                details=sanitized_errors,
                request_id=req_id,
            )
        )
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content=payload.model_dump(mode="json"),
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        req_id = request_id_ctx.get()
        logger.exception(
            "Unhandled application error",
            extra={"path": request.url.path, "method": request.method},
            exc_info=exc,
        )
        payload = ErrorResponse(
            error=ErrorDetail(
                code="internal_server_error",
                message="An unexpected internal error occurred.",
                request_id=req_id,
            )
        )
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=payload.model_dump(mode="json"),
        )
