"""Application errors and the stable error envelope (docs/API_CONTRACTS.md, M0-AT3).

Envelope: {"error": {"code", "message", "correlation_id", "details"}}. Messages are human-readable
and never contain internals. Unhandled exceptions become `internal_error` with no traceback.
"""

from __future__ import annotations

from collections.abc import Mapping
from http import HTTPStatus
from typing import Any, ClassVar

import structlog
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse

from financial_docs_copilot.core.correlation import CORRELATION_HEADER, correlation_id_from

log = structlog.get_logger(__name__)


class AppError(Exception):
    """Base for every error the API reports deliberately."""

    status_code: ClassVar[int] = 500
    code: ClassVar[str] = "internal_error"
    default_message: ClassVar[str] = "An internal error occurred."

    def __init__(
        self,
        message: str | None = None,
        *,
        details: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> None:
        self.message = message or self.default_message
        self.details: dict[str, Any] = dict(details or {})
        self.headers: dict[str, str] = dict(headers or {})
        super().__init__(self.message)


class BadRequest(AppError):
    status_code = 400
    code = "bad_request"
    default_message = "The request is malformed."


class ValidationFailed(AppError):
    status_code = 422
    code = "validation_error"
    default_message = "The request is invalid."


class Unauthenticated(AppError):
    status_code = 401
    code = "unauthenticated"
    default_message = "Authentication is required."

    def __init__(self, message: str | None = None, **kwargs: Any) -> None:
        kwargs.setdefault("headers", {"WWW-Authenticate": "Bearer"})
        super().__init__(message, **kwargs)


class Forbidden(AppError):
    status_code = 403
    code = "forbidden"
    default_message = "You do not have permission to perform this action."


class NotFound(AppError):
    status_code = 404
    code = "not_found"
    default_message = "The requested resource was not found."


class Conflict(AppError):
    status_code = 409
    code = "conflict"
    default_message = "The request conflicts with the current state of the resource."


class IdempotencyConflict(AppError):
    status_code = 409
    code = "idempotency_conflict"
    default_message = "This idempotency key was already used with a different request."


class PayloadTooLarge(AppError):
    status_code = 413
    code = "payload_too_large"
    default_message = "The uploaded payload is too large."


class UnsupportedMediaType(AppError):
    status_code = 415
    code = "unsupported_media_type"
    default_message = "This media type is not supported."


class RateLimited(AppError):
    status_code = 429
    code = "rate_limited"
    default_message = "Too many requests. Try again later."


class BudgetExceeded(AppError):
    status_code = 422
    code = "budget_exceeded"
    default_message = "The run exceeded its step, token, or time budget."


class InternalError(AppError):
    pass


class DependencyUnavailable(AppError):
    status_code = 503
    code = "dependency_unavailable"
    default_message = "A required dependency is unavailable."


# Framework-raised HTTP errors (unknown route, wrong method, ...) mapped onto envelope codes.
_HTTP_STATUS_CODES: dict[int, str] = {
    401: Unauthenticated.code,
    403: Forbidden.code,
    404: NotFound.code,
    405: "method_not_allowed",
    409: Conflict.code,
    413: PayloadTooLarge.code,
    415: UnsupportedMediaType.code,
    422: ValidationFailed.code,
    429: RateLimited.code,
    503: DependencyUnavailable.code,
}


def _envelope(
    request: Request,
    *,
    status_code: int,
    code: str,
    message: str,
    details: Mapping[str, Any] | None = None,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    correlation_id = correlation_id_from(request)
    response_headers = dict(headers or {})
    if correlation_id:
        # Needed for 500s, which are rendered outside the correlation middleware.
        response_headers[CORRELATION_HEADER] = correlation_id
    return JSONResponse(
        status_code=status_code,
        content={
            "error": {
                "code": code,
                "message": message,
                "correlation_id": correlation_id,
                "details": dict(details or {}),
            }
        },
        headers=response_headers,
    )


async def _handle_app_error(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, AppError)  # noqa: S101 - registered for AppError only
    if exc.status_code >= 500:
        log.error("app_error", code=exc.code, status=exc.status_code)
    return _envelope(
        request,
        status_code=exc.status_code,
        code=exc.code,
        message=exc.message,
        details=exc.details,
        headers=exc.headers,
    )


async def _handle_validation_error(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)  # noqa: S101
    # Only location, message and type: never echo the submitted input back (it may be policy text).
    errors = [
        {"loc": list(err.get("loc", ())), "msg": err.get("msg", ""), "type": err.get("type", "")}
        for err in exc.errors()
    ]
    return _envelope(
        request,
        status_code=ValidationFailed.status_code,
        code=ValidationFailed.code,
        message=ValidationFailed.default_message,
        details={"errors": errors},
    )


async def _handle_http_exception(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)  # noqa: S101
    status = exc.status_code
    code = _HTTP_STATUS_CODES.get(status, "internal_error" if status >= 500 else "bad_request")
    return _envelope(
        request,
        status_code=status,
        code=code,
        message=HTTPStatus(status).phrase,
        headers=exc.headers,
    )


async def _handle_unexpected(request: Request, exc: Exception) -> JSONResponse:
    # Log only the exception type: messages can contain document text or connection strings.
    log.error(
        "unhandled_exception",
        error_type=type(exc).__name__,
        correlation_id=correlation_id_from(request),
        path=request.url.path,
    )
    return _envelope(
        request,
        status_code=InternalError.status_code,
        code=InternalError.code,
        message=InternalError.default_message,
    )


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, _handle_app_error)
    app.add_exception_handler(RequestValidationError, _handle_validation_error)
    app.add_exception_handler(StarletteHTTPException, _handle_http_exception)
    app.add_exception_handler(Exception, _handle_unexpected)
