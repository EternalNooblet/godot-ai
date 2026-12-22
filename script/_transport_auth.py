"""Read the public HTTP discovery record for repository smoke clients."""

from __future__ import annotations

from urllib.parse import urlsplit

from godot_ai.transport.capability import CapabilityRecord, read_capabilities


def discovery_record(url: str) -> CapabilityRecord:
    """Resolve the non-secret discovery record for a target HTTP URL."""

    parsed = urlsplit(url)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
    ):
        raise ValueError("discovery target must be HTTP or HTTPS without userinfo")
    try:
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
    except ValueError as exc:
        raise ValueError(f"invalid discovery target port: {exc}") from None
    record = read_capabilities(port)
    if record is None:
        raise RuntimeError(f"missing Godot AI discovery record for port {port}")
    return record


def discovery_instance(url: str) -> str:
    """Return the public instance identity from the discovery record."""

    return discovery_record(url).instance_nonce
