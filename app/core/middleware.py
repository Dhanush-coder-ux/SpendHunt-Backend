"""HTTP middleware for request/correlation IDs, timing, security headers, and OTel spans."""

import time
import uuid
from collections.abc import Awaitable, Callable

from fastapi import Request, Response
from opentelemetry import trace
from starlette.middleware.base import BaseHTTPMiddleware

from app.core.constants import CORRELATION_ID_HEADER, REQUEST_ID_HEADER
from app.core.logging import correlation_id_ctx, get_logger, request_id_ctx, user_id_ctx

logger = get_logger(__name__)
tracer = trace.get_tracer("finpilot.http")


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Attaches request_id, correlation_id, security headers, and structured access logs."""

    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        req_id = request.headers.get(REQUEST_ID_HEADER) or str(uuid.uuid4())
        corr_id = request.headers.get(CORRELATION_ID_HEADER) or req_id

        req_token = request_id_ctx.set(req_id)
        corr_token = correlation_id_ctx.set(corr_id)
        user_token = user_id_ctx.set(None)

        start = time.perf_counter()
        try:
            with tracer.start_as_current_span(f"{request.method} {request.url.path}") as span:
                span.set_attribute("http.method", request.method)
                span.set_attribute("http.target", request.url.path)
                span.set_attribute("request.id", req_id)

                response = await call_next(request)
                duration_ms = round((time.perf_counter() - start) * 1000, 2)
                span.set_attribute("http.status_code", response.status_code)

                response.headers[REQUEST_ID_HEADER] = req_id
                response.headers[CORRELATION_ID_HEADER] = corr_id
                response.headers["X-Content-Type-Options"] = "nosniff"
                response.headers["X-Frame-Options"] = "DENY"
                response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"

                logger.info(
                    "HTTP request completed",
                    extra={
                        "method": request.method,
                        "path": request.url.path,
                        "status_code": response.status_code,
                        "duration_ms": duration_ms,
                    },
                )
                return response
        finally:
            request_id_ctx.reset(req_token)
            correlation_id_ctx.reset(corr_token)
            user_id_ctx.reset(user_token)
