"""Connect-time SSRF checks (app/net.py): a stub resolver hands out addresses, a mock
network records where connections go and answers with canned HTTP responses."""

import asyncio
import socket
from typing import Any

import httpcore
import httpcore2
import httpx
import httpx2
import pytest

from app import net
from app.runtime.model import ModelUnavailable, UserMessage
from app.runtime.openai_model import OpenAIModelClient

OK = [b"HTTP/1.1 200 OK\r\n", b"Content-Length: 2\r\n", b"\r\n", b"ok"]
REDIRECT = [
    b"HTTP/1.1 302 Found\r\n",
    b"Location: http://127.0.0.1/admin\r\n",
    b"Content-Length: 0\r\n",
    b"\r\n",
]


class Recording:
    """httpcore(2)'s mock backend, remembering which addresses were dialled."""

    def __init__(self, core: Any, buffer: list[bytes], peer: str | None = None):
        self._inner = core.AsyncMockBackend(buffer)
        self.dialled: list[str] = []
        self._peer = peer

    async def connect_tcp(self, host: str, port: int, **kwargs: Any) -> Any:
        self.dialled.append(host)
        stream = await self._inner.connect_tcp(host, port, **kwargs)
        if self._peer is not None:
            stream.get_extra_info = lambda name: (
                (self._peer, port) if name == "server_addr" else None
            )
        return stream

    async def sleep(self, seconds: float) -> None:
        await asyncio.sleep(seconds)


@pytest.fixture
def dns(monkeypatch) -> dict[str, list[str]]:
    """host -> addresses the stub resolver returns."""
    table: dict[str, list[str]] = {}

    async def getaddrinfo(host: str, port: int, **_: Any) -> list[Any]:
        if host not in table:
            raise socket.gaierror(f"unknown host {host}")
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (a, port)) for a in table[host]]

    monkeypatch.setattr(net.anyio, "getaddrinfo", getaddrinfo)
    return table


def get(client: Any, url: str) -> Any:
    async def call() -> Any:
        async with client:
            return await client.get(url)

    return asyncio.run(call())


@pytest.mark.parametrize(
    ("address", "public"),
    [
        ("93.184.216.34", True),
        ("2606:4700::1111", True),
        ("127.0.0.1", False),
        ("10.1.2.3", False),
        ("172.16.0.1", False),
        ("192.168.1.1", False),
        ("169.254.169.254", False),
        ("100.64.0.1", False),
        ("0.0.0.0", False),
        ("::1", False),
        ("fe80::1%en0", False),
        ("fd00::1", False),
        ("::ffff:127.0.0.1", False),
        ("::ffff:93.184.216.34", True),
        ("224.0.0.1", False),
        ("not-an-ip", False),
    ],
)
def test_public_addresses(address, public):
    assert net.is_public_address(address) is public


def test_a_public_host_is_dialled_by_its_checked_address(dns):
    dns["api.example.com"] = ["93.184.216.34"]
    backend = Recording(httpcore, OK)
    res = get(
        net.safe_async_client(allow_private=False, network_backend=backend),
        "http://api.example.com/v1",
    )
    assert res.status_code == 200 and res.text == "ok"
    # The connection goes to the address that was checked, never a fresh lookup.
    assert backend.dialled == ["93.184.216.34"]


@pytest.mark.parametrize(
    "addresses",
    [["127.0.0.1"], ["169.254.169.254"], ["10.0.0.7"], ["93.184.216.34", "192.168.0.10"]],
)
def test_a_host_resolving_privately_is_refused_before_connecting(dns, addresses):
    """A base URL saved while public whose DNS now points inside (rebinding)."""
    dns["rebind.example.com"] = addresses
    backend = Recording(httpcore, OK)
    with pytest.raises(httpx.ConnectError) as caught:
        get(
            net.safe_async_client(allow_private=False, network_backend=backend),
            "https://rebind.example.com/",
        )
    assert backend.dialled == []
    reason = net.blocked_reason(caught.value)
    assert reason is not None and "private or local address" in reason


def test_private_ip_literals_and_unresolvable_hosts_fail(dns):
    backend = Recording(httpcore, OK)
    with pytest.raises(httpx.ConnectError) as caught:
        get(
            net.safe_async_client(allow_private=False, network_backend=backend),
            "http://127.0.0.1:8000/",
        )
    assert net.blocked_reason(caught.value) is not None and backend.dialled == []
    with pytest.raises(httpx.ConnectError) as caught:
        get(
            net.safe_async_client(allow_private=False, network_backend=backend),
            "http://nowhere.invalid/",
        )
    assert net.blocked_reason(caught.value) is None


def test_a_peer_that_turns_out_private_is_refused(dns):
    dns["sneaky.example.com"] = ["93.184.216.34"]
    backend = Recording(httpcore, OK, peer="127.0.0.1")
    with pytest.raises(httpx.ConnectError) as caught:
        get(
            net.safe_async_client(allow_private=False, network_backend=backend),
            "http://sneaky.example.com/",
        )
    assert "non-public" in (net.blocked_reason(caught.value) or "")


def test_the_operator_can_allow_private_endpoints(dns):
    dns["ollama.lan"] = ["192.168.1.20"]
    backend = Recording(httpcore, OK)
    res = get(
        net.safe_async_client(allow_private=True, network_backend=backend),
        "http://ollama.lan:11434/",
    )
    assert res.status_code == 200 and backend.dialled == ["192.168.1.20"]


def test_redirects_are_answered_not_followed(dns):
    dns["api.example.com"] = ["93.184.216.34"]
    backend = Recording(httpcore, REDIRECT)
    res = get(
        net.safe_async_client(allow_private=False, network_backend=backend),
        "http://api.example.com/",
    )
    assert res.status_code == 302 and backend.dialled == ["93.184.216.34"]


def test_environment_proxies_are_ignored(dns, monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:3128")
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:3128")
    dns["api.example.com"] = ["93.184.216.34"]
    backend = Recording(httpcore2, OK)
    res = get(
        net.safe_sdk_client(allow_private=False, network_backend=backend), "http://api.example.com/"
    )
    assert res.status_code == 200 and backend.dialled == ["93.184.216.34"]


def test_the_sdk_client_refuses_the_same_way(dns):
    dns["rebind.example.com"] = ["127.0.0.1"]
    backend = Recording(httpcore2, OK)
    client = net.safe_sdk_client(allow_private=False, network_backend=backend)
    assert isinstance(client, httpx2.AsyncClient)
    with pytest.raises(httpx2.ConnectError) as caught:
        get(client, "https://rebind.example.com/v1")
    assert net.blocked_reason(caught.value) is not None and backend.dialled == []


def test_a_model_call_to_a_rebound_base_url_fails_as_unavailable(dns):
    """The acceptance case: a saved base URL whose DNS later points at 127.0.0.1."""
    dns["llm.example.com"] = ["127.0.0.1"]
    client = OpenAIModelClient(
        "sk-test-key-123456", base_url="https://llm.example.com/v1", max_retries=0
    )

    async def call() -> None:
        await client.generate(
            model="some-model",
            system="hi",
            messages=[UserMessage("ping")],
            tools=[],
            remaining_tokens=256,
        )

    with pytest.raises(ModelUnavailable) as caught:
        asyncio.run(call())
    assert "private or local address" in str(caught.value)
    assert "sk-test" not in str(caught.value)
