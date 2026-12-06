#!/usr/bin/env python3
"""MS-MICE diagnostic wire format and DNS-SD metadata (no live announcement)."""
import pathlib
import socket
import struct
import sys
import tempfile
import uuid

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "portall"))
import windows_discovery as wd


def tlv(kind, value):
    return struct.pack("!BH", kind, len(value)) + value


def packet(command, payload=b""):
    return struct.pack("!HBB", len(payload) + 4, 1, command) + payload


ready = packet(1, tlv(0, "Test".encode("utf-16-be")) +
               tlv(2, struct.pack("!H", 7236)) + tlv(3, bytes(16)))
assert wd.parse_message(ready)[0] == 1
assert wd.parse_message(packet(2))[0] == 2
for invalid in (b"", ready[:-1], packet(1), packet(1, tlv(2, b"\x00\x00")),
                packet(2, tlv(3, b"x") * 2), packet(99),
                packet(2, b"\x01"), packet(2, b"x" * 4096)):
    try:
        wd.parse_message(invalid)
    except ValueError:
        pass
    else:
        raise AssertionError("accepted malformed packet")

sender, receiver = socket.socketpair()
with sender, receiver:
    sender.sendall(ready[:3])
    sender.sendall(ready[3:])
    assert wd.receive_message(receiver)[0] == 1
sender, receiver = socket.socketpair()
with sender, receiver:
    sender.sendall(ready[:-1])
    sender.shutdown(socket.SHUT_WR)
    try:
        wd.receive_message(receiver)
    except EOFError:
        pass
    else:
        raise AssertionError("accepted truncated TCP message")

assert wd.lan_ipv4("192.168.1.20") and wd.lan_ipv4("10.0.0.2")
assert not wd.lan_ipv4("100.64.0.1") and not wd.lan_ipv4("127.0.0.1")
assert not wd.lan_ipv4("8.8.8.8") and not wd.lan_ipv4("::1")
identity = uuid.UUID("11111111-2222-3333-4444-555555555555")
info = wd.service_info("Portall", "192.168.1.20", identity)
assert info.name == "Portall._display._tcp.local."
assert info.port == 7250
assert info.properties[b"container_id"] == str(identity).encode()
assert info.addresses == [socket.inet_aton("192.168.1.20")]
assert len(wd.service_name("é" * 64).encode()) <= 63
with tempfile.TemporaryDirectory() as root:
    assert "no Linux Wi-Fi" in wd.radio_status(root)
    pathlib.Path(root, "phy0").mkdir()
    assert "phy0" in wd.radio_status(root)
print("Windows MS-MICE diagnostic: parser, TCP framing, DNS-SD metadata and LAN guards passed")
