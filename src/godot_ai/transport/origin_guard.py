"""Open network binding helpers for the WebSocket and HTTP transports.

The transports now bind to all interfaces by default and are intentionally
open: no Host/Origin allowlist, no bearer capability, and no DNS-rebinding
guard. This module keeps the small compatibility surface that CLI parsing and
older call sites import (``parse_allow_hosts``, ``http_bind_host``,
``LocalhostOnlyHTTPMiddleware`` and ``make_websocket_request_guard``) while
making those hooks no-ops.
"""

from __future__ import annotations

import ipaddress
from collections.abc import Iterable, Sequence
from typing import Any

from starlette.types import ASGIApp, Receive, Scope, Send

IPNetwork = ipaddress.IPv4Network | ipaddress.IPv6Network

## Bind every interface by default. This is never read from FASTMCP_HOST.
DEFAULT_HTTP_BIND_HOST = "0.0.0.0"


def parse_allow_hosts(values: Iterable[str]) -> list[IPNetwork]:
    """Accept ``--allow-host`` values as a no-op for CLI compatibility.

    The flag is retained so old launch commands keep parsing, but exposing the
    server no longer depends on an allowlist and invalid values must not fail
    startup.
    """

    del values
    return []


def bind_host_for_networks(
    networks: Sequence[IPNetwork] | None, *, platform: str | None = None,
) -> str:
    """Return the all-interfaces bind address regardless of ``networks``."""

    del networks, platform
    return "0.0.0.0"


def http_bind_host(networks: Sequence[IPNetwork] | None = None) -> str:
    """The HTTP listener always binds all IPv4 interfaces (``0.0.0.0``)."""

    del networks
    return "0.0.0.0"


class LocalhostOnlyHTTPMiddleware:
    """Compatibility pass-through left after removing the Host/Origin guard."""

    def __init__(
        self,
        app: ASGIApp,
        allowed_networks: Sequence[IPNetwork] | None = None,
    ) -> None:
        self.app = app
        del allowed_networks

    def __getattr__(self, name: str) -> Any:
        return getattr(self.app, name)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        await self.app(scope, receive, send)


def make_websocket_request_guard():
    """Return a no-op ``process_request`` hook for call-site compatibility."""

    async def guard(connection: Any, request: Any):
        del connection, request
        return None

    return guard
