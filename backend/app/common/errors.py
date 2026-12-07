"""Unified error types and response envelope."""

from __future__ import annotations

from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse


class AppError(Exception):
    code = "internal_error"
    status_code = 500
    default_message = "Internal server error"

    def __init__(
        self,
        message: str | None = None,
        *,
        details: Any = None,
        code: str | None = None,
        status_code: int | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.message = message or self.default_message
        self.details = details
        if code is not None:
            self.code = code
        if status_code is not None:
            self.status_code = status_code
        self.headers = headers or {}
        super().__init__(self.message)


class ValidationError(AppError):
    code = "validation_error"
    status_code = 400
    default_message = "Request validation failed"


class Unauthorized(AppError):
    code = "invalid_token"
    status_code = 401
    default_message = "Invalid or missing credentials"


class InvalidCredentials(AppError):
    code = "invalid_credentials"
    status_code = 401
    default_message = "Invalid username or password"


class Forbidden(AppError):
    code = "insufficient_scope"
    status_code = 403
    default_message = "Insufficient permissions"


class NotFound(AppError):
    code = "not_found"
    status_code = 404
    default_message = "Resource not found"


class Conflict(AppError):
    code = "conflict"
    status_code = 409
    default_message = "Resource conflict"


class VersionConflict(Conflict):
    code = "version_conflict"
    default_message = "Resource was modified; refresh and retry"


class IdempotencyInProgress(Conflict):
    code = "idempotency_in_progress"
    default_message = "A request with this Idempotency-Key is still in progress"


class LeaseLost(Conflict):
    code = "lease_lost"
    default_message = "Task lease was lost or the task is no longer running"


class RateLimited(AppError):
    code = "rate_limited"
    status_code = 429
    default_message = "Too many requests"


class PayloadTooLarge(AppError):
    code = "file_too_large"
    status_code = 413
    default_message = "Uploaded file is too large"


class ServiceUnavailable(AppError):
    code = "service_unavailable"
    status_code = 503
    default_message = "Service temporarily unavailable"


class UpstreamError(AppError):
    code = "upstream_error"
    status_code = 502
    default_message = "Upstream service error"


class UpstreamTimeout(AppError):
    code = "upstream_timeout"
    status_code = 504
    default_message = "Upstream service timed out"


def error_body(
    code: str,
    message: str,
    details: Any,
    trace_id: str | None,
) -> dict[str, Any]:
    return {
        "code": code,
        "message": message,
        "details": details,
        "trace_id": trace_id,
    }


def get_trace_id(request: Request) -> str | None:
    return getattr(request.state, "trace_id", None)


async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content=error_body(exc.code, exc.message, exc.details, get_trace_id(request)),
        headers=exc.headers or None,
    )
