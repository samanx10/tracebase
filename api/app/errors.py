"""Errors with a machine-readable code: {"detail": message, "code": code}.

`field` names the request field the error is about, so a form can put the message
next to it. `extra` carries structured detail a client can act on (for example the
missing Conduit grants); its keys never override detail, code or field.
"""

from typing import Any

from fastapi import Request, Response
from fastapi.responses import JSONResponse


class ApiError(Exception):
    """An error the web app can branch on by `code`, with a message it can show as is."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        *,
        field: str | None = None,
        extra: dict[str, Any] | None = None,
    ):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.field = field
        self.extra = extra or {}


async def api_error_handler(_: Request, exc: Exception) -> Response:
    assert isinstance(exc, ApiError)
    body: dict[str, Any] = {**exc.extra, "detail": exc.message, "code": exc.code}
    if exc.field:
        body["field"] = exc.field
    return JSONResponse(body, status_code=exc.status_code)
