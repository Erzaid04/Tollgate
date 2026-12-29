import logging

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.middleware.request_id import REQUEST_ID_HEADER, get_request_id

logger = logging.getLogger(__name__)

_STATUS_TO_ERROR_TYPE: dict[int, str] = {
    400: "invalid_request_error",
    401: "authentication_error",
    403: "permission_error",
    404: "not_found_error",
    422: "invalid_request_error",
    429: "rate_limit_error",
    502: "upstream_error",
    503: "service_unavailable",
    504: "timeout_error",
}


def _error_type_for_status(status_code: int) -> str:
    if status_code in _STATUS_TO_ERROR_TYPE:
        return _STATUS_TO_ERROR_TYPE[status_code]
    return "server_error" if status_code >= 500 else "invalid_request_error"


def build_error_response(
    status_code: int,
    message: str,
    *,
    error_type: str | None = None,
    code: str | None = None,
) -> JSONResponse:
    resolved_type = error_type or _error_type_for_status(status_code)
    resolved_code = code or resolved_type
    return JSONResponse(
        status_code=status_code,
        content={
            "error": {
                "message": message,
                "type": resolved_type,
                "code": resolved_code,
            }
        },
    )


def _format_validation_error(exc: RequestValidationError) -> str:
    parts: list[str] = []
    for err in exc.errors():
        loc = ".".join(str(item) for item in err.get("loc", ()))
        msg = err.get("msg", "Invalid value")
        parts.append(f"{loc}: {msg}" if loc else msg)
    return "; ".join(parts) or "Invalid request payload."


def register_exception_handlers(application: FastAPI) -> None:
    @application.exception_handler(HTTPException)
    async def http_exception_handler(
        request: Request, exc: HTTPException
    ) -> JSONResponse:
        message = exc.detail if isinstance(exc.detail, str) else str(exc.detail)
        response = build_error_response(exc.status_code, message)
        if exc.headers:
            for key, value in exc.headers.items():
                response.headers[key] = value
        return response

    @application.exception_handler(RequestValidationError)
    async def validation_exception_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        return build_error_response(
            422,
            _format_validation_error(exc),
            error_type="invalid_request_error",
            code="validation_error",
        )

    @application.exception_handler(Exception)
    async def unhandled_exception_handler(
        request: Request, exc: Exception
    ) -> JSONResponse:
        logger.exception("Unhandled server error: %s", exc.__class__.__name__)
        response = build_error_response(
            500,
            "Internal server error.",
            error_type="server_error",
            code="internal_error",
        )
        # ServerErrorMiddleware runs outside BaseHTTPMiddleware, so attach ID here.
        response.headers[REQUEST_ID_HEADER] = getattr(
            request.state, "request_id", get_request_id()
        )
        return response
