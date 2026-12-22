from __future__ import annotations

import runpy
import urllib.request
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "script" / "local-game-capture-diag"
MODULE = runpy.run_path(str(SCRIPT))


@pytest.mark.parametrize(
    "url",
    (
        "http://127.0.0.1:8000/mcp",
        "http://localhost:8000/mcp",
        "http://[::1]:8000/mcp",
        "https://127.0.0.1:8000/mcp",
        "http://example.com:8000/mcp",
    ),
)
def test_diagnostic_accepts_credential_free_urls(url: str) -> None:
    assert MODULE["_validated_url"](url) == url
    assert MODULE["_validated_loopback_url"](url) == url


@pytest.mark.parametrize(
    "url",
    (
        "ftp://127.0.0.1:8000/mcp",
        "http://user:pass@127.0.0.1:8000/mcp",
        "http://127.0.0.1:not-a-port/mcp",
        "https:///mcp",
    ),
)
def test_diagnostic_rejects_malformed_or_credentialed_urls(url: str) -> None:
    with pytest.raises(ValueError):
        MODULE["_validated_url"](url)


def test_diagnostic_headers_require_no_authorization() -> None:
    assert "Authorization" not in MODULE["HEADERS"]
    assert "Bearer" not in repr(MODULE["HEADERS"])


def test_diagnostic_disables_redirect_following() -> None:
    handler = MODULE["_NoRedirectHandler"]()
    assert handler.redirect_request(None, None, 302, "Found", {}, "http://example.com") is None


def test_diagnostic_disables_environment_proxies(monkeypatch: pytest.MonkeyPatch) -> None:
    configured_proxies = []
    proxy_handler = urllib.request.ProxyHandler

    class TrackingProxyHandler(proxy_handler):
        def __init__(self, proxies=None):
            configured_proxies.append(proxies)
            super().__init__(proxies)

    monkeypatch.setenv("http_proxy", "http://proxy.invalid:8080")
    monkeypatch.setattr(urllib.request, "ProxyHandler", TrackingProxyHandler)

    runpy.run_path(str(SCRIPT))

    assert configured_proxies == [{}]
