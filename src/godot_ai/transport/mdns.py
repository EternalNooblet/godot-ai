"""Lightweight best-effort mDNS/DNS-SD advertiser for Godot AI.

Advertises ``_godot-ai._tcp.local.`` with an SRV record pointing at the HTTP
port, TXT metadata (``path=/mcp``, ``ws_port``, ``version``, ``instance_id``)
and an A record for the host. Uses only the Python standard library and runs
in a daemon thread so startup never blocks and multicast/bind failures are
silent no-ops. Set ``GODOT_AI_DISABLE_MDNS=1`` to skip advertising entirely.
"""

from __future__ import annotations

import contextlib
import os
import socket
import struct
import threading
from collections.abc import Iterable
from dataclasses import dataclass, field

from godot_ai import __version__ as _DEFAULT_VERSION

SERVICE_TYPE = "_godot-ai._tcp.local."
MULTICAST_GROUP = "224.0.0.251"
MULTICAST_PORT = 5353
DISABLE_ENV = "GODOT_AI_DISABLE_MDNS"

DNS_TYPE_A = 1
DNS_TYPE_PTR = 12
DNS_TYPE_TXT = 16
DNS_TYPE_AAAA = 28
DNS_TYPE_SRV = 33
DNS_TYPE_ANY = 255

DNS_CLASS_IN = 1
DNS_CLASS_IN_FLUSH = 0x8001
TTL_SECONDS = 120


class DNSFormatError(ValueError):
    """Malformed DNS packet."""


def mdns_disabled() -> bool:
    return os.environ.get(DISABLE_ENV, "").strip().lower() in {"1", "true", "yes", "on"}


def encode_name(name: str) -> bytes:
    """Encode a dotted DNS name into length-prefixed labels (no compression)."""

    trimmed = name.strip().rstrip(".")
    if not trimmed:
        return b"\x00"
    encoded = bytearray()
    for label in trimmed.split("."):
        raw = label.encode("utf-8")
        if not raw or len(raw) > 63:
            raise ValueError(f"invalid DNS label: {label!r}")
        encoded.append(len(raw))
        encoded.extend(raw)
    encoded.append(0)
    return bytes(encoded)


def decode_name(data: bytes, offset: int) -> tuple[str, int]:
    """Decode a DNS name starting at ``offset``, following pointers safely."""

    labels: list[str] = []
    jumped = False
    next_offset = offset
    seen: set[int] = set()
    hops = 0
    while True:
        if offset >= len(data):
            raise DNSFormatError("truncated DNS name")
        length = data[offset]
        if length == 0:
            if not jumped:
                next_offset = offset + 1
            break
        if length & 0xC0 == 0xC0:
            if offset + 1 >= len(data):
                raise DNSFormatError("truncated DNS pointer")
            pointer = ((length & 0x3F) << 8) | data[offset + 1]
            if not jumped:
                next_offset = offset + 2
                jumped = True
            if pointer in seen or hops > 32:
                raise DNSFormatError("DNS compression pointer loop")
            seen.add(pointer)
            hops += 1
            offset = pointer
            continue
        if length & 0xC0:
            raise DNSFormatError("invalid DNS label header")
        end = offset + 1 + length
        if end > len(data):
            raise DNSFormatError("truncated DNS label")
        labels.append(data[offset + 1 : end].decode("utf-8", errors="replace"))
        offset = end
    name = ".".join(labels) + "." if labels else "."
    return name, next_offset


def parse_query_packet(data: bytes) -> list[tuple[str, int]]:
    """Return ``(name, qtype)`` questions from a DNS query packet."""

    if len(data) < 12:
        raise DNSFormatError("truncated DNS header")
    _ident, _flags, qdcount, _ancount, _nscount, _arcount = struct.unpack("!HHHHHH", data[:12])
    offset = 12
    questions: list[tuple[str, int]] = []
    for _ in range(qdcount):
        name, offset = decode_name(data, offset)
        if offset + 4 > len(data):
            raise DNSFormatError("truncated question")
        qtype, _qclass = struct.unpack("!HH", data[offset : offset + 4])
        offset += 4
        questions.append((name.lower(), qtype))
    return questions


@dataclass(frozen=True)
class DNSRecord:
    """One resource record ready for wire encoding."""

    name: str
    rtype: int
    rclass: int
    ttl: int
    rdata: bytes

    def encode(self) -> bytes:
        return (
            encode_name(self.name)
            + struct.pack("!HHIH", self.rtype, self.rclass, self.ttl, len(self.rdata))
            + self.rdata
        )


def _ptr_rdata(instance_name: str) -> bytes:
    return encode_name(instance_name)


def _srv_rdata(port: int, hostname: str) -> bytes:
    return struct.pack("!HHH", 0, 0, int(port)) + encode_name(hostname)


def _txt_rdata(entries: Iterable[str]) -> bytes:
    encoded = bytearray()
    for entry in entries:
        raw = entry.encode("utf-8")
        if len(raw) > 255:
            raw = raw[:255]
        encoded.append(len(raw))
        encoded.extend(raw)
    if not encoded:
        encoded.append(0)
    return bytes(encoded)


def _a_rdata(address: str) -> bytes:
    return socket.inet_aton(address)


@dataclass
class Advertisement:
    """All records advertised for one backend instance."""

    instance_id: str
    http_port: int
    ws_port: int
    version: str
    instance_name: str | None = None
    hostname: str | None = None
    addresses: tuple[str, ...] = ("127.0.0.1",)
    ttl: int = TTL_SECONDS

    def __post_init__(self) -> None:
        if self.instance_name is None:
            self.instance_name = f"godot-ai-{self.instance_id}._godot-ai._tcp.local."
        if self.hostname is None:
            self.hostname = f"godot-ai-{self.instance_id}.local."

    @property
    def service_type(self) -> str:
        return SERVICE_TYPE

    def txt_entries(self) -> tuple[str, ...]:
        return (
            "path=/mcp",
            f"ws_port={int(self.ws_port)}",
            f"version={self.version}",
            f"instance_id={self.instance_id}",
        )

    def records(self) -> dict[int, list[DNSRecord]]:
        instance = self.instance_name
        assert instance is not None
        host = self.hostname
        assert host is not None
        return {
            DNS_TYPE_PTR: [
                DNSRecord(
                    self.service_type,
                    DNS_TYPE_PTR,
                    DNS_CLASS_IN,
                    self.ttl,
                    _ptr_rdata(instance),
                )
            ],
            DNS_TYPE_SRV: [
                DNSRecord(
                    instance,
                    DNS_TYPE_SRV,
                    DNS_CLASS_IN_FLUSH,
                    self.ttl,
                    _srv_rdata(self.http_port, host),
                )
            ],
            DNS_TYPE_TXT: [
                DNSRecord(
                    instance,
                    DNS_TYPE_TXT,
                    DNS_CLASS_IN_FLUSH,
                    self.ttl,
                    _txt_rdata(self.txt_entries()),
                )
            ],
            DNS_TYPE_A: [
                DNSRecord(
                    host,
                    DNS_TYPE_A,
                    DNS_CLASS_IN_FLUSH,
                    self.ttl,
                    _a_rdata(address),
                )
                for address in self.addresses
                if _is_ipv4(address)
            ],
        }


def _is_ipv4(value: str) -> bool:
    try:
        socket.inet_aton(value)
    except OSError:
        return False
    return value.count(".") == 3


def build_response_packet(
    advertisement: Advertisement,
    questions: list[tuple[str, int]],
) -> bytes | None:
    """Build a DNS response for matching questions, or ``None`` if unmatched."""

    records = advertisement.records()
    instance = (advertisement.instance_name or "").lower()
    hostname = (advertisement.hostname or "").lower()
    service_type = advertisement.service_type.lower()

    answers: list[DNSRecord] = []
    additional: list[DNSRecord] = []
    matched = False

    def add_unique(target: list[DNSRecord], record: DNSRecord) -> None:
        if record not in target:
            target.append(record)

    for name, qtype in questions:
        lowered = name.strip().lower()
        if lowered == service_type and qtype in (DNS_TYPE_PTR, DNS_TYPE_ANY):
            matched = True
            for record in records[DNS_TYPE_PTR]:
                add_unique(answers, record)
            for rtype in (DNS_TYPE_SRV, DNS_TYPE_TXT, DNS_TYPE_A):
                for record in records[rtype]:
                    add_unique(additional, record)
        elif lowered == instance and qtype in (DNS_TYPE_SRV, DNS_TYPE_TXT, DNS_TYPE_ANY):
            matched = True
            if qtype in (DNS_TYPE_SRV, DNS_TYPE_ANY):
                for record in records[DNS_TYPE_SRV]:
                    add_unique(answers, record)
            if qtype in (DNS_TYPE_TXT, DNS_TYPE_ANY):
                for record in records[DNS_TYPE_TXT]:
                    add_unique(answers, record)
            for record in records[DNS_TYPE_A]:
                add_unique(additional, record)
        elif lowered == hostname and qtype in (DNS_TYPE_A, DNS_TYPE_ANY):
            for record in records[DNS_TYPE_A]:
                matched = True
                add_unique(answers, record)

    if not matched:
        return None
    all_records = answers + [record for record in additional if record not in answers]
    header = struct.pack(
        "!HHHHHH",
        0,  # transaction id
        0x8400,  # response, authoritative
        0,  # questions
        len(answers),
        0,  # authorities
        len(all_records) - len(answers),
    )
    return header + b"".join(record.encode() for record in all_records)


def _local_ipv4_addresses() -> tuple[str, ...]:
    addresses: list[str] = []
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            # No packet is sent for a UDP connect; this selects the outbound route.
            probe.connect(("192.0.2.1", 9))
            primary = probe.getsockname()[0]
        finally:
            probe.close()
        if _is_ipv4(primary) and not primary.startswith("127."):
            addresses.append(primary)
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            address = str(info[4][0])
            if _is_ipv4(address) and not address.startswith("127.") and address not in addresses:
                addresses.append(address)
    except OSError:
        pass
    if not addresses:
        addresses.append("127.0.0.1")
    return tuple(addresses)


@dataclass
class MDNSAdvertiser:
    """Best-effort mDNS advertiser running in a daemon thread."""

    http_port: int
    ws_port: int
    instance_id: str
    version: str = _DEFAULT_VERSION
    addresses: tuple[str, ...] | None = None
    _stop_event: threading.Event = field(default_factory=threading.Event, init=False)
    _thread: threading.Thread | None = field(default=None, init=False)
    _socket: socket.socket | None = field(default=None, init=False)
    _started: bool = field(default=False, init=False)

    @property
    def advertisement(self) -> Advertisement:
        return Advertisement(
            instance_id=self.instance_id,
            http_port=self.http_port,
            ws_port=self.ws_port,
            version=self.version,
            addresses=self.addresses or ("127.0.0.1",),
        )

    def start(self) -> None:
        """Start advertising in the background; never raises on bind errors."""

        if self._started or mdns_disabled():
            return
        self._started = True
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run,
            name="godot-ai-mdns",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        """Stop the background thread and close the multicast socket."""

        if not self._started:
            return
        self._started = False
        self._stop_event.set()
        sock = self._socket
        if sock is not None:
            with contextlib.suppress(OSError):
                sock.close()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=1.0)
        self._thread = None
        self._socket = None

    def _open_socket(self) -> socket.socket | None:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            reuse_port = getattr(socket, "SO_REUSEPORT", None)
            if reuse_port is not None:
                with contextlib.suppress(OSError):
                    sock.setsockopt(socket.SOL_SOCKET, reuse_port, 1)
            sock.bind(("", MULTICAST_PORT))
            membership = struct.pack(
                "4sl", socket.inet_aton(MULTICAST_GROUP), socket.INADDR_ANY
            )
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, membership)
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 255)
            sock.settimeout(0.25)
            return sock
        except OSError:
            with contextlib.suppress(OSError):
                sock.close()
            return None

    def handle_packet(self, data: bytes) -> bytes | None:
        try:
            questions = parse_query_packet(data)
        except (DNSFormatError, UnicodeDecodeError):
            return None
        return build_response_packet(self.advertisement, questions)

    def _run(self) -> None:
        if self.addresses is None:
            self.addresses = _local_ipv4_addresses()
        try:
            sock = self._open_socket()
        except Exception:  # noqa: BLE001 - mDNS is best-effort
            return
        if sock is None:
            return
        self._socket = sock
        try:
            while not self._stop_event.is_set():
                try:
                    data, _address = sock.recvfrom(4096)
                except socket.timeout:
                    continue
                except OSError:
                    break
                response = self.handle_packet(data)
                if response is None:
                    continue
                try:
                    sock.sendto(response, (MULTICAST_GROUP, MULTICAST_PORT))
                except OSError:
                    continue
        finally:
            with contextlib.suppress(OSError):
                sock.close()
            if self._socket is sock:
                self._socket = None
