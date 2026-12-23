"""Outbound HTTP that can't be pointed at this server's own network.

Checking a URL when it is saved isn't enough: its DNS can change afterwards (DNS
rebinding), so a base URL that resolved to a public address on Monday can resolve to
127.0.0.1 or 169.254.169.254 on Tuesday. These clients check at connect time instead.
Their transport resolves the host itself, refuses the connection if any address is
loopback, private, link-local, multicast, reserved or otherwise not global (unless
`allow_private`), and then connects to the address it checked, so nothing can change
between the check and the connection. TLS still verifies the certificate against the
URL's host name. Redirects are off: a 3xx to an internal address is answered, never
followed. Proxies from the environment are ignored for the same reason.

    safe_async_client(allow_private=False)   # httpx.AsyncClient (ConduitClient, W9)
    safe_sdk_client(allow_private=False)     # httpx2.AsyncClient: the OpenAI, Anthropic
                                             # and Gemini SDKs take this as http_client

`blocked_reason(exc)` finds a refusal anywhere in an SDK's exception chain, so the
model adapters can report it plainly instead of as a generic connection failure.
"""

import ipaddress
import socket
from collections.abc import Iterable
from types import ModuleType
from typing import Any

import anyio
import httpcore
import httpcore2
import httpx
import httpx2

__all__ = [
    "BlockedAddress",
    "blocked_reason",
    "is_public_address",
    "safe_async_client",
    "safe_sdk_client",
]

# The SDKs' default read timeout is long (streams); connecting is what we bound here.
DEFAULT_TIMEOUT = 600.0


class BlockedAddress(Exception):
    """The host resolved to an address this server doesn't call. Raised as a subclass
    that is also the HTTP library's ConnectError, so clients map it like one."""


class _HttpcoreBlocked(BlockedAddress, httpcore.ConnectError):
    pass


class _Httpcore2Blocked(BlockedAddress, httpcore2.ConnectError):
    pass


def is_public_address(value: str) -> bool:
    """Whether connecting to this IP address leaves the server's own networks."""
    try:
        address = ipaddress.ip_address(value.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    return address.is_global and not address.is_multicast


class _SafeBackend:
    """An httpcore network backend (duck-typed, so it serves httpcore and httpcore2)
    that resolves, checks, and connects to exactly the checked addresses."""

    def __init__(self, inner: Any, allow_private: bool, core: ModuleType, blocked: type[Exception]):
        self._inner = inner
        self._allow_private = allow_private
        self._connect_errors: tuple[type[Exception], ...] = (core.ConnectError, core.ConnectTimeout)
        self._connect_error: type[Exception] = core.ConnectError
        self._blocked = blocked

    async def _resolve(self, host: str, port: int) -> list[str]:
        try:
            ipaddress.ip_address(host.split("%", 1)[0])
            return [host]
        except ValueError:
            pass
        try:
            infos = await anyio.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except OSError as exc:
            raise self._connect_error(f"Can't resolve {host}: {exc}") from exc
        addresses: list[str] = []
        for info in infos:
            address = str(info[4][0])
            if address not in addresses:
                addresses.append(address)
        return addresses

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[Any] | None = None,
    ) -> Any:
        addresses = await self._resolve(host, port)
        if not self._allow_private:
            # All or nothing: a name that mixes public and private answers is suspect.
            private = [a for a in addresses if not is_public_address(a)]
            if private:
                raise self._blocked(
                    f"{host} resolves to a private or local address ({private[0]}), which this"
                    " server doesn't call. The operator can allow private endpoints."
                )
        last: Exception | None = None
        for address in addresses:
            try:
                stream = await self._inner.connect_tcp(
                    address,
                    port,
                    timeout=timeout,
                    local_address=local_address,
                    socket_options=socket_options,
                )
            except self._connect_errors as exc:
                last = exc
                continue
            peer = stream.get_extra_info("server_addr")
            peer_ip = str(peer[0]) if isinstance(peer, tuple) and peer else address
            if not self._allow_private and not is_public_address(peer_ip):
                await stream.aclose()
                raise self._blocked(f"{host} connected to a non-public address ({peer_ip}).")
            return stream
        if last is not None:
            raise last
        raise self._connect_error(f"{host} has no addresses")

    async def connect_unix_socket(
        self,
        path: str,
        timeout: float | None = None,
        socket_options: Iterable[Any] | None = None,
    ) -> Any:
        raise self._blocked("Unix sockets are not allowed for outbound calls.")

    async def sleep(self, seconds: float) -> None:
        await self._inner.sleep(seconds)


def _install(transport: Any, backend: _SafeBackend) -> None:
    pool = transport._pool
    if not hasattr(pool, "_network_backend"):
        # The library changed its internals: fail loudly rather than connect unchecked.
        raise RuntimeError(f"{type(pool).__name__} has no _network_backend to replace")
    pool._network_backend = backend


def safe_async_client(
    *,
    allow_private: bool,
    timeout: float | httpx.Timeout = DEFAULT_TIMEOUT,
    network_backend: Any = None,
) -> httpx.AsyncClient:
    """An httpx client whose every connection is checked as described above.
    `network_backend` stands in for the real network (tests)."""
    transport = httpx.AsyncHTTPTransport(trust_env=False, retries=0)
    inner = network_backend or httpcore.AnyIOBackend()
    _install(transport, _SafeBackend(inner, allow_private, httpcore, _HttpcoreBlocked))
    return httpx.AsyncClient(
        transport=transport, follow_redirects=False, timeout=timeout, trust_env=False
    )


def safe_sdk_client(
    *,
    allow_private: bool,
    timeout: float | httpx2.Timeout = DEFAULT_TIMEOUT,
    network_backend: Any = None,
) -> httpx2.AsyncClient:
    """The same for the provider SDKs, which are built on httpx2."""
    transport = httpx2.AsyncHTTPTransport(trust_env=False, retries=0)
    inner = network_backend or httpcore2.AnyIOBackend()
    _install(transport, _SafeBackend(inner, allow_private, httpcore2, _Httpcore2Blocked))
    return httpx2.AsyncClient(
        transport=transport, follow_redirects=False, timeout=timeout, trust_env=False
    )


def blocked_reason(exc: BaseException | None) -> str | None:
    """The refusal message if `exc`, or anything it was raised from, is a BlockedAddress."""
    seen: set[int] = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        if isinstance(exc, BlockedAddress):
            return str(exc)
        exc = exc.__cause__ or exc.__context__
    return None
