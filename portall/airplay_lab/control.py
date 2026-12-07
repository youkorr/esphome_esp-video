"""Portall's original AirPlay research control endpoint; no media authentication yet."""
import argparse
import ipaddress
import plistlib
import re
import socket
import time
from dataclasses import dataclass

MAX_HEADER = 8192
MAX_BODY = 65536
MAX_REQUESTS = 32
DEADLINE = 3.0
SERVICE = "_airplay._tcp.local."
LAB_SERVICE = "_portall-airplay-lab._tcp.local."
TOKEN = re.compile(r"[A-Za-z0-9!#$%&'*+.^_`|~-]+")
DEVICE = re.compile(r"[0-9A-F]{2}(?::[0-9A-F]{2}){5}")
START = re.compile(r"([A-Z_]{1,24}) ([!-~]{1,2048}) (RTSP/1\.0|HTTP/1\.[01])")


class ProtocolError(ValueError):
    pass


@dataclass(frozen=True)
class Request:
    method: str
    target: str
    version: str
    headers: dict
    body: bytes


class Reader:
    """Bounded incremental HTTP/RTSP framing, including fragmented/pipelined input."""
    def __init__(self, sock):
        self.sock = sock
        self.buffer = bytearray()

    def fill(self, deadline, limit):
        left = deadline - time.monotonic()
        if left <= 0 or limit <= 0:
            raise ProtocolError("request limit")
        self.sock.settimeout(left)
        data = self.sock.recv(min(4096, limit))
        if not data:
            raise EOFError
        self.buffer.extend(data)

    def request(self):
        deadline = time.monotonic() + DEADLINE
        while b"\r\n\r\n" not in self.buffer:
            self.fill(deadline, MAX_HEADER - len(self.buffer))
        end = self.buffer.index(b"\r\n\r\n")
        try:
            lines = bytes(self.buffer[:end]).decode("ascii").split("\r\n")
        except UnicodeDecodeError as exc:
            raise ProtocolError("non-ASCII header") from exc
        del self.buffer[:end+4]
        start = START.fullmatch(lines[0])
        if not start or len(lines) > 65:
            raise ProtocolError("request line or header count")
        headers = {}
        for line in lines[1:]:
            name, sep, value = line.partition(":")
            name = name.lower()
            if not sep or not TOKEN.fullmatch(name) or name in headers:
                raise ProtocolError("invalid or duplicate header")
            value = value.strip(" \t")
            if any(ord(c) < 32 or ord(c) == 127 for c in value):
                raise ProtocolError("invalid header value")
            headers[name] = value
        if "transfer-encoding" in headers:
            raise ProtocolError("unsupported transfer encoding")
        length = headers.get("content-length", "0")
        if not re.fullmatch(r"[0-9]{1,6}", length) or int(length) > MAX_BODY:
            raise ProtocolError("invalid body length")
        if "cseq" in headers and not re.fullmatch(r"[0-9]{1,10}", headers["cseq"]):
            raise ProtocolError("invalid CSeq")
        n = int(length)
        while len(self.buffer) < n:
            self.fill(deadline, n - len(self.buffer))
        body = bytes(self.buffer[:n])
        del self.buffer[:n]
        return Request(*start.groups(), headers, body)


def device_id(value):
    value = value.upper()
    if not DEVICE.fullmatch(value):
        raise ValueError("use a stable locally administered device ID")
    first = int(value[:2], 16)
    if first & 3 != 2:
        raise ValueError("device ID must be locally administered, unicast")
    return value


def info(name, identity):
    # No Apple hardware identity, fake key, authentication or media feature bit.
    return {"name": name, "deviceID": device_id(identity),
            "features": 0, "protocolVersion": "1.0", "statusFlags": 0,
            "model": "PortallLab", "sourceVersion": "0.1"}


def reply(req, name, identity):
    status, reason = 501, "Not Implemented"
    headers = {"Server": "Portall-AirPlay-Lab/0.1"}
    body = b""
    if req.method == "OPTIONS" and req.target == "*":
        status, reason = 200, "OK"
        headers["Public"] = "OPTIONS, GET"
    elif req.method == "GET" and req.target == "/info" and not req.body:
        status, reason = 200, "OK"
        body = plistlib.dumps(info(name, identity), fmt=plistlib.FMT_BINARY)
        headers["Content-Type"] = "application/x-apple-binary-plist"
    elif req.method in {"SETUP", "RECORD", "ANNOUNCE", "FLUSH", "TEARDOWN"} or req.target in {
            "/pair-setup", "/pair-verify", "/pair-setup-pin", "/fp-setup", "/auth-setup",
            "/stream", "/play", "/reverse"}:
        # Fail closed; never acknowledge pairing or initiate a stream until
        # an authenticated and explicitly authorized session is implemented.
        status, reason = 403, "Forbidden"
    if "cseq" in req.headers:
        headers["CSeq"] = req.headers["cseq"]
    headers["Content-Length"] = str(len(body))
    version = "RTSP/1.0" if req.version.startswith("RTSP") else "HTTP/1.1"
    return (version + f" {status} {reason}\r\n" +
            "".join(f"{key}: {value}\r\n" for key, value in headers.items()) +
            "\r\n").encode("ascii") + body


def handle(sock, name, identity, verifier=None, enrollment=None):
    # Only the test harness supplies a preauthorized verifier. Public lab
    # discovery still advertises no media feature or pairing support.
    from .pairing import SecureSocket, PairError
    reader = Reader(sock)
    secure = False
    setup = None
    if enrollment is not None:
        from .enrollment import PairSetup
        setup = PairSetup(enrollment)
    for _ in range(MAX_REQUESTS):
        try:
            req = reader.request()
            # Log method only; never log the body, sender identifiers or URLs.
            print("AirPlay lab:", req.method, flush=True)
            sock.settimeout(DEADLINE)
            if setup is not None and not secure and req.method == "POST" and req.target == "/pair-setup":
                if req.headers.get("content-type") != "application/pairing+tlv8":
                    return
                body = setup.exchange(req.body)
                headers = ["RTSP/1.0 200 OK" if req.version.startswith("RTSP") else "HTTP/1.1 200 OK",
                           "Content-Type: application/pairing+tlv8", f"Content-Length: {len(body)}"]
                if "cseq" in req.headers:
                    headers.append("CSeq: "+req.headers["cseq"])
                sock.sendall(("\r\n".join(headers)+"\r\n\r\n").encode("ascii")+body)
                if setup.phase in (0,6):
                    return  # fresh TCP connection for Pair Verify
                continue
            if setup is not None and setup.phase in (3,5):
                return
            if verifier is not None and not secure and req.method == "POST" and req.target == "/pair-verify":
                if req.headers.get("content-type") != "application/pairing+tlv8":
                    return
                body = verifier.exchange(req.body)
                headers = ["RTSP/1.0 200 OK" if req.version.startswith("RTSP") else "HTTP/1.1 200 OK",
                           "Content-Type: application/pairing+tlv8", f"Content-Length: {len(body)}"]
                if "cseq" in req.headers:
                    headers.append("CSeq: "+req.headers["cseq"])
                sock.sendall(("\r\n".join(headers)+"\r\n\r\n").encode("ascii")+body)
                if verifier.phase == 0:
                    return
                if verifier.keys is not None:
                    # No plaintext request may be queued across this boundary.
                    if reader.buffer:
                        return
                    sock = SecureSocket(sock,*verifier.keys)
                    reader = Reader(sock)
                    secure = True
                continue
            if verifier is not None and verifier.phase == 3 and not secure:
                return
            sock.sendall(reply(req, name, identity))
        except (EOFError, OSError, ProtocolError, PairError):
            return


def service_properties(name, identity):
    data = info(name, identity)
    return {"deviceid": data["deviceID"], "features": "0x0",
            "model": data["model"], "srcvers": data["sourceVersion"],
            "protovers": "1.0"}


def serve(bind="127.0.0.1", port=7260, name="Portall AirPlay Lab",
          identity="02:50:4F:52:54:01", peer=None, advertise=False, apple_probe=False,
          enrollment=None):
    address = ipaddress.IPv4Address(bind)
    device_id(identity)
    if not name or len(name.encode("utf-8")) > 50 or "." in name or any(ord(c)<32 for c in name):
        raise ValueError("invalid lab name")
    allowed = ipaddress.IPv4Address(peer) if peer else None
    if not address.is_loopback and (not address.is_private or address.is_unspecified
                                   or allowed is None or not allowed.is_private):
        raise ValueError("LAN mode requires a specific private IPv4 bind and allowed peer")
    if address.is_loopback and (advertise or apple_probe):
        raise ValueError("mDNS requires explicit LAN binding and allowed peer")
    zc = None
    service = None
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind((bind, port))
        listener.listen(2)
        print("Portall AirPlay lab listening", listener.getsockname(), flush=True)
        try:
            if advertise or apple_probe:
                from zeroconf import ServiceInfo, Zeroconf, IPVersion
                kind = SERVICE if apple_probe else LAB_SERVICE
                host = "portall-lab-" + identity.replace(":", "").lower() + ".local."
                service = ServiceInfo(kind, name + "." + kind, addresses=[address.packed],
                                      port=listener.getsockname()[1],
                                      properties=service_properties(name, identity), server=host)
                zc = Zeroconf(interfaces=[bind], ip_version=IPVersion.V4Only)
                zc.register_service(service)
                print("Published discovery-only service:", kind, flush=True)
            while True:
                conn, remote = listener.accept()
                with conn:
                    if remote[0] != (str(allowed) if allowed else bind):
                        continue
                    verifier = enrollment.store.verifier() if enrollment else None
                    handle(conn, name, identity, verifier, enrollment)
        finally:
            if zc is not None:
                try:
                    if service is not None:
                        zc.unregister_service(service)
                finally:
                    zc.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=7260)
    parser.add_argument("--name", default="Portall AirPlay Lab")
    parser.add_argument("--device-id", default="02:50:4F:52:54:01")
    parser.add_argument("--peer", help="explicit allowed iPhone IPv4 address for LAN experiments")
    parser.add_argument("--advertise", action="store_true", help="publish private lab DNS-SD type")
    parser.add_argument("--apple-discovery-probe", action="store_true",
                        help="advertise _airplay with zero features; no supported playback")
    args = parser.parse_args()
    try:
        serve(args.bind, args.port, args.name, args.device_id, args.peer,
              args.advertise, args.apple_discovery_probe)
    except KeyboardInterrupt:
        pass
