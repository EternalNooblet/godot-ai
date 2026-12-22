"""Open network binding contract (no Host/Origin guard, no allowlist)."""

from __future__ import annotations

import pytest

from godot_ai.transport.origin_guard import (
    DEFAULT_HTTP_BIND_HOST,
    LocalhostOnlyHTTPMiddleware,
    bind_host_for_networks,
    http_bind_host,
    make_websocket_request_guard,
    parse_allow_hosts,
)


def test_default_bind_host_is_all_interfaces() -> None:
    assert DEFAULT_HTTP_BIND_HOST == "0.0.0.0"


@pytest.mark.parametrize("networks", [None, [], parse_allow_hosts(["192.168.1.0/24"])])
def test_http_bind_host_always_returns_all_interfaces(networks) -> None:
    assert http_bind_host(networks) == "0.0.0.0"
    assert bind_host_for_networks(networks) == "0.0.0.0"


def test_http_bind_host_ignores_fastmcp_host(monkeypatch) -> None:
    import fastmcp

    monkeypatch.setenv("FASTMCP_HOST", "127.0.0.1")
    monkeypatch.setattr(fastmcp.settings, "host", "127.0.0.1")
    assert http_bind_host(None) == "0.0.0.0"


@pytest.mark.parametrize(
    "values",
    [[], ["", "  "], ["192.168.1.0/24"], ["not-an-ip"], ["192.168.1.0/24, fd00::/8"]],
)
def test_parse_allow_hosts_is_a_tolerant_noop(values) -> None:
    assert parse_allow_hosts(values) == []


async def _call_middleware(
    middleware: LocalhostOnlyHTTPMiddleware,
    *,
    headers: list[tuple[bytes, bytes]],
    client: tuple[str, int] | None = ("127.0.0.1", 50000),
) -> tuple[list[dict], bool]:
    inner_called = False

    async def inner(scope, receive, send):
        nonlocal inner_called
        inner_called = True
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok", "more_body": False})

    middleware.app = inner  # type: ignore[assignment]
    sent: list[dict] = []

    async def send(message):
        sent.append(message)

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    scope = {"type": "http", "method": "GET", "path": "/x", "headers": headers}
    if client is not None:
        scope["client"] = client
    await middleware(scope, receive, send)
    return sent, inner_called


@pytest.mark.parametrize(
    "headers, client",
    [
        ([(b"host", b"attacker.example.com:8000")], ("127.0.0.1", 50000)),
        ([(b"host", b"127.0.0.1"), (b"origin", b"https://attacker.example.com")], None),
        ([(b"host", b"127.0.0.1"), (b"origin", b"null")], ("10.0.0.5", 50000)),
        ([(b"host", b"127.0.0.1"), (b"sec-fetch-site", b"cross-site")], ("127.0.0.1", 1)),
        ([], ("192.168.1.50", 50000)),
    ],
)
async def test_compatibility_middleware_passes_every_request_through(headers, client) -> None:
    middleware = LocalhostOnlyHTTPMiddleware(app=None)  # type: ignore[arg-type]
    sent, inner_called = await _call_middleware(middleware, headers=headers, client=client)
    assert inner_called is True
    assert sent[0]["status"] == 200


def test_middleware_passes_state_attribute_through() -> None:
    class FakeApp:
        state = "fake-state-marker"

    middleware = LocalhostOnlyHTTPMiddleware(FakeApp())  # type: ignore[arg-type]
    assert middleware.state == "fake-state-marker"


async def test_websocket_request_guard_is_a_noop() -> None:
    guard = make_websocket_request_guard()
    assert await guard(object(), object()) is None
