"""Logging for the API and the worker: one JSON object per line, with correlation ids.

    LOG_LEVEL=INFO LOG_FORMAT=json|text

Every record carries the ids of what the process was doing when it logged: the HTTP
request (`request_id`, from X-Request-ID or generated, and echoed back on the
response), and inside the worker the `job_id`, `run_id` and `eval_id`. A stuck-run
report can then be traced from the API log line to the worker's.
"""

import json
import logging
import re
import secrets
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

from starlette.types import ASGIApp, Message, Receive, Scope, Send

request_id: ContextVar[str | None] = ContextVar("request_id", default=None)
job_id: ContextVar[str | None] = ContextVar("job_id", default=None)
run_id: ContextVar[str | None] = ContextVar("run_id", default=None)
eval_id: ContextVar[str | None] = ContextVar("eval_id", default=None)

CONTEXT: dict[str, ContextVar[str | None]] = {
    "request_id": request_id,
    "job_id": job_id,
    "run_id": run_id,
    "eval_id": eval_id,
}

# A caller's request id is echoed into logs and headers, so only plain ones are kept.
_REQUEST_ID = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")
# Attributes every LogRecord has; anything else was passed through `extra`.
_STANDARD = set(vars(logging.makeLogRecord({}))) | {"message", "asctime", "taskName"}


class ContextFilter(logging.Filter):
    """Copies the current correlation ids onto each record."""

    def filter(self, record: logging.LogRecord) -> bool:
        for name, var in CONTEXT.items():
            if not hasattr(record, name):
                setattr(record, name, var.get())
        return True


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        out: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for name in CONTEXT:
            if (value := getattr(record, name, None)) is not None:
                out[name] = value
        for key, value in vars(record).items():
            if key not in _STANDARD and key not in CONTEXT and not key.startswith("_"):
                out[key] = value if isinstance(value, str | int | float | bool) else repr(value)
        if record.exc_info:
            out["exc"] = self.formatException(record.exc_info)
        return json.dumps(out, ensure_ascii=False)


class TextFormatter(logging.Formatter):
    def __init__(self) -> None:
        super().__init__("%(asctime)s %(levelname)s %(name)s%(ids)s %(message)s")

    def format(self, record: logging.LogRecord) -> str:
        ids = " ".join(
            f"{name}={value}" for name in CONTEXT if (value := getattr(record, name, None))
        )
        record.ids = f" [{ids}]" if ids else ""
        return super().format(record)


_HANDLER_NAME = "tracebase"


def configure(level: str = "INFO", fmt: str = "json") -> None:
    """Idempotent: replaces only the handler this function installed."""
    root = logging.getLogger()
    for handler in list(root.handlers):
        if handler.get_name() == _HANDLER_NAME:
            root.removeHandler(handler)
    handler = logging.StreamHandler(sys.stdout)
    handler.set_name(_HANDLER_NAME)
    handler.setFormatter(JsonFormatter() if fmt == "json" else TextFormatter())
    handler.addFilter(ContextFilter())
    root.addHandler(handler)
    root.setLevel(level.upper())
    # Uvicorn's access log duplicates the request line; keep its errors.
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logger = logging.getLogger(name)
        logger.handlers.clear()
        logger.propagate = True
    logging.getLogger("uvicorn.access").setLevel("WARNING")


@contextmanager
def bound(**ids: str | None) -> Iterator[None]:
    """Sets correlation ids for the duration of a block (and tasks it starts)."""
    tokens = [(CONTEXT[name], CONTEXT[name].set(value)) for name, value in ids.items()]
    try:
        yield
    finally:
        for var, token in reversed(tokens):
            var.reset(token)


class RequestIdMiddleware:
    """Pure ASGI, so it wraps streaming responses (SSE) without buffering them."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        given = next((v.decode("latin-1") for k, v in scope["headers"] if k == b"x-request-id"), "")
        rid = given if _REQUEST_ID.match(given) else secrets.token_hex(8)

        async def send_with_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                headers.append((b"x-request-id", rid.encode()))
                message = {**message, "headers": headers}
            await send(message)

        token = request_id.set(rid)
        try:
            await self.app(scope, receive, send_with_id)
        finally:
            request_id.reset(token)
