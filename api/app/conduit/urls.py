"""Conduit addresses as people paste them, made into what the client calls.

The gateway URL is an origin: Tracebase adds `/oauth/token` and `/mcp` itself. People
often paste one of those, so a trailing `/mcp` or `/oauth/token` is removed (with a
notice saying so). Any other path, a query or a fragment is refused, because it
can't be what was meant and would otherwise fail later with a bare 404.

The web URL is only ever used for links, so it is checked for shape, not reachability.
"""

from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

# Suffixes people paste that are the client's job to add.
CLIENT_PATHS = ("/oauth/token", "/mcp")
LOOPBACK = frozenset({"localhost", "127.0.0.1", "::1", "0.0.0.0"})


class UrlProblem(ValueError):
    """A URL that can't be used, with the form field it belongs to."""

    def __init__(self, field: str, message: str):
        super().__init__(message)
        self.field = field
        self.message = message


@dataclass(frozen=True)
class Normalised:
    url: str
    # Set when the pasted value was changed, to say how.
    notice: str | None = None


def gateway_url(raw: str, *, field: str = "url") -> Normalised:
    value = raw.strip()
    parts = urlsplit(value)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise UrlProblem(
            field,
            "Enter the gateway URL with http:// or https://, like https://conduit.example.com.",
        )
    if parts.username or parts.password:
        raise UrlProblem(field, "Remove the user name and password from the gateway URL.")
    if parts.query or parts.fragment or value.endswith(("?", "#")):
        raise UrlProblem(field, "Remove the ? or # part from the gateway URL.")
    path = parts.path.rstrip("/")
    notice = None
    for suffix in CLIENT_PATHS:
        if path.endswith(suffix):
            path = path[: -len(suffix)].rstrip("/")
            notice = f"Removed {suffix} from the gateway URL: Tracebase adds it itself."
            break
    if path:
        raise UrlProblem(
            field,
            f"The gateway URL is just the address, without a path ({path}). Use something"
            " like https://conduit.example.com.",
        )
    origin = f"{parts.scheme}://{parts.netloc}"
    return Normalised(origin, notice)


def web_url(raw: str | None, *, field: str = "web_url") -> str | None:
    """Conduit's web app, for links. Empty means none."""
    value = (raw or "").strip()
    if not value:
        return None
    parts = urlsplit(value)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise UrlProblem(field, "The web URL must start with http:// or https://.")
    if parts.username or parts.password:
        raise UrlProblem(field, "Remove the user name and password from the web URL.")
    if parts.query or parts.fragment:
        raise UrlProblem(field, "Remove the ? or # part from the web URL.")
    path = parts.path.rstrip("/")
    for suffix in ("/app", "/login"):
        if path.endswith(suffix):
            path = path[: -len(suffix)].rstrip("/")
    return f"{parts.scheme}://{parts.netloc}{path}"


def in_docker() -> bool:
    return Path("/.dockerenv").exists()


def loopback_hint(url: str) -> str | None:
    """When the API runs in a container, localhost is that container, not the host."""
    host = (urlsplit(url).hostname or "").lower()
    if host in LOOPBACK and in_docker():
        return (
            " This Tracebase server runs in Docker, where localhost means the Tracebase"
            " server itself. Use http://host.docker.internal:<port> (or the gateway's"
            " service name) instead."
        )
    return None
