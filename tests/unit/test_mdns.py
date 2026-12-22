"""Zero-config mDNS/DNS-SD advertisement packet and lifecycle tests."""

from __future__ import annotations

import struct

import pytest

from godot_ai.transport.mdns import (
    DISABLE_ENV,
    DNS_TYPE_A,
    DNS_TYPE_PTR,
    DNS_TYPE_SRV,
    DNS_TYPE_TXT,
    SERVICE_TYPE,
    Advertisement,
    MDNSAdvertiser,
    build_response_packet,
    decode_name,
    encode_name,
    parse_query_packet,
)


def _query(name: str, qtype: int) -> bytes:
    header = struct.pack("!HHHHHH", 0x1234, 0, 1, 0, 0, 0)
    return header + encode_name(name) + struct.pack("!HH", qtype, 1)


def _records(data: bytes) -> list[tuple[str, int, int, bytes]]:
    _ident, flags, qd, an, ns, ar = struct.unpack("!HHHHHH", data[:12])
    assert flags & 0x8000
    assert qd == 0 and ns == 0
    offset = 12
    records: list[tuple[str, int, int, bytes]] = []
    for _ in range(an + ar):
        name, offset = decode_name(data, offset)
        rtype, _rclass, _ttl, rdlen = struct.unpack("!HHIH", data[offset : offset + 10])
        offset += 10
        rdata = data[offset : offset + rdlen]
        offset += rdlen
        records.append((name.lower(), rtype, rdlen, rdata))
    return records


def _advertisement() -> Advertisement:
    return Advertisement(
        instance_id="a" * 32,
        http_port=8642,
        ws_port=9500,
        version="4.6.2",
        addresses=("192.168.1.20",),
    )


def test_advertisement_records_srv_txt_and_a_metadata() -> None:
    advertisement = _advertisement()
    response = build_response_packet(advertisement, [(SERVICE_TYPE, DNS_TYPE_PTR)])
    assert response is not None
    records = _records(response)

    ptr = [record for record in records if record[1] == DNS_TYPE_PTR]
    assert len(ptr) == 1
    assert ptr[0][0] == SERVICE_TYPE
    assert decode_name(ptr[0][3], 0)[0] == advertisement.instance_name

    srv = [record for record in records if record[1] == DNS_TYPE_SRV]
    assert len(srv) == 1
    priority, weight, port = struct.unpack("!HHH", srv[0][3][:6])
    assert (priority, weight, port) == (0, 0, 8642)
    assert decode_name(srv[0][3], 6)[0] == advertisement.hostname

    txt = [record for record in records if record[1] == DNS_TYPE_TXT]
    assert len(txt) == 1
    entries = txt[0][3]
    strings: list[str] = []
    index = 0
    while index < len(entries):
        length = entries[index]
        strings.append(entries[index + 1 : index + 1 + length].decode())
        index += 1 + length
    assert strings == [
        "path=/mcp",
        "ws_port=9500",
        "version=4.6.2",
        f"instance_id={'a' * 32}",
    ]

    address = [record for record in records if record[1] == DNS_TYPE_A]
    assert len(address) == 1
    assert address[0][3] == bytes([192, 168, 1, 20])


@pytest.mark.parametrize(
    "name, qtype",
    [
        (SERVICE_TYPE, DNS_TYPE_PTR),
        (f"godot-ai-{'a' * 32}._godot-ai._tcp.local.", DNS_TYPE_SRV),
        (f"godot-ai-{'a' * 32}._godot-ai._tcp.local.", DNS_TYPE_TXT),
        (f"godot-ai-{'a' * 32}.local.", DNS_TYPE_A),
    ],
)
def test_matching_queries_get_answers(name: str, qtype: int) -> None:
    packet = _query(name, qtype)
    assert parse_query_packet(packet) == [(name.lower(), qtype)]
    response = build_response_packet(_advertisement(), parse_query_packet(packet))
    assert response is not None
    assert _records(response)


def test_unrelated_query_gets_no_response() -> None:
    assert build_response_packet(_advertisement(), [("_other._tcp.local.", DNS_TYPE_PTR)]) is None
    assert build_response_packet(_advertisement(), []) is None


def test_query_parser_handles_compression_pointers() -> None:
    service = encode_name(SERVICE_TYPE)
    header = struct.pack("!HHHHHH", 1, 0, 2, 0, 0, 0)
    first = service + struct.pack("!HH", DNS_TYPE_PTR, 1)
    second = b"\xc0\x0c" + struct.pack("!HH", DNS_TYPE_TXT, 1)
    assert parse_query_packet(header + first + second) == [
        (SERVICE_TYPE.lower(), DNS_TYPE_PTR),
        (SERVICE_TYPE.lower(), DNS_TYPE_TXT),
    ]
    assert decode_name(service + b"\xc0\x00", len(service)) == (
        SERVICE_TYPE.lower(),
        len(service) + 2,
    )


def test_disabled_advertiser_starts_no_thread(monkeypatch) -> None:
    monkeypatch.setenv(DISABLE_ENV, "1")
    advertiser = MDNSAdvertiser(
        http_port=8642,
        ws_port=9500,
        instance_id="b" * 32,
        version="4.6.2",
        addresses=("127.0.0.1",),
    )
    advertiser.start()
    assert advertiser._thread is None
    advertiser.stop()


def test_bind_failure_is_a_graceful_noop(monkeypatch) -> None:
    monkeypatch.delenv(DISABLE_ENV, raising=False)
    monkeypatch.setattr(MDNSAdvertiser, "_open_socket", lambda self: None)
    advertiser = MDNSAdvertiser(
        http_port=8642,
        ws_port=9500,
        instance_id="c" * 32,
        version="4.6.2",
        addresses=("127.0.0.1",),
    )
    advertiser.start()
    thread = advertiser._thread
    assert thread is not None and thread.daemon
    thread.join(timeout=1.0)
    assert not thread.is_alive()
    advertiser.stop()


def test_advertiser_handles_packet_in_memory() -> None:
    advertiser = MDNSAdvertiser(
        http_port=8642,
        ws_port=9500,
        instance_id="d" * 32,
        version="4.6.2",
        addresses=("10.0.0.8",),
    )
    response = advertiser.handle_packet(_query(SERVICE_TYPE, DNS_TYPE_PTR))
    assert response is not None
    assert any(record[1] == DNS_TYPE_SRV for record in _records(response))
    assert advertiser.handle_packet(b"short") is None
