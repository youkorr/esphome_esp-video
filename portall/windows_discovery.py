"""Opt-in MS-MICE network diagnostic, not yet a wireless-display sink.

MS-MICE 3.1.3: _display._tcp.local, container_id GUID and TCP 7250.
Wi-Fi Direct advertising, RTSP negotiation and media reception are separate.
Do not start a radio, change interfaces or connect back to untrusted clients.
"""
import atexit
import ipaddress
import pathlib
import socket
import struct
import threading
import time
import uuid

SERVICE = "_display._tcp.local."
PORT = 7250
MAX_MESSAGE = 4096
PRIVATE = tuple(ipaddress.ip_network(net) for net in
                ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
COMMANDS = {1: "SOURCE_READY", 2: "STOP_PROJECTION", 3: "SECURITY_HANDSHAKE",
            4: "SESSION_REQUEST", 5: "PIN_CHALLENGE", 6: "PIN_RESPONSE"}


def lan_ipv4(value):
    try:
        addr = ipaddress.IPv4Address(value)
        return any(addr in net for net in PRIVATE)
    except ValueError:
        return False


def route_ip(panel_host):
    """Use only the IPv4 interface used to reach the configured local panel."""
    for entry in socket.getaddrinfo(panel_host, 9, socket.AF_INET, socket.SOCK_DGRAM):
        destination = entry[4]
        if not lan_ipv4(destination[0]):
            continue
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
                probe.connect(destination)
                local = probe.getsockname()[0]
            if lan_ipv4(local):
                return local
        except OSError:
            continue
    raise OSError("no private IPv4 route to the selected panel")


def service_name(name):
    """A DNS-SD instance is one UTF-8 label of at most 63 octets."""
    name = "".join(c for c in name if c.isprintable()).strip().replace(".", "-")
    return name.encode("utf-8")[:63].decode("utf-8", "ignore").strip() or "Portall"


def service_info(name, address, identity):
    from zeroconf import ServiceInfo
    return ServiceInfo(SERVICE, service_name(name) + "." + SERVICE,
                       addresses=[socket.inet_aton(address)], port=PORT,
                       properties={"container_id": str(identity)},
                       server=f"portall-{identity.hex[:12]}.local.")


def parse_message(message):
    """Bounded MS-MICE v1 header/TLV parser; no media or callbacks."""
    if not 4 <= len(message) <= MAX_MESSAGE:
        raise ValueError("invalid message length")
    size, version, command = struct.unpack_from("!HBB", message)
    if size != len(message) or version != 1 or command not in COMMANDS:
        raise ValueError("invalid MS-MICE header")
    fields = {}
    offset = 4
    while offset < size:
        if size - offset < 3:
            raise ValueError("truncated TLV header")
        kind, length = struct.unpack_from("!BH", message, offset)
        offset += 3
        if offset + length > size or kind in fields:
            raise ValueError("truncated or duplicate TLV")
        fields[kind] = message[offset:offset + length]
        offset += length
    if command == 1:
        if len(fields.get(2, b"")) != 2 or not int.from_bytes(fields[2], "big"):
            raise ValueError("invalid SOURCE_READY RTSP port")
        if len(fields.get(3, b"")) != 16:
            raise ValueError("invalid SOURCE_READY source ID")
    return command, fields


def receive_message(connection):
    # A single absolute deadline prevents a slow client from occupying the
    # diagnostic indefinitely. Only one connection is handled at a time.
    deadline = time.monotonic() + 2.0

    def read_exact(count):
        result = bytearray()
        while len(result) < count:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("message deadline")
            connection.settimeout(remaining)
            part = connection.recv(count - len(result))
            if not part:
                raise EOFError("connection closed")
            result.extend(part)
        return bytes(result)

    header = read_exact(4)
    size = int.from_bytes(header[:2], "big")
    if not 4 <= size <= MAX_MESSAGE:
        raise ValueError("invalid message length")
    return parse_message(header + read_exact(size - 4))


def radio_status(root="/sys/class/ieee80211"):
    try:
        radios = sorted(p.name for p in pathlib.Path(root).iterdir())
    except OSError:
        radios = []
    return ("Linux radio(s): " + ", ".join(radios) + "; P2P not verified"
            if radios else "no Linux Wi-Fi radio visible; ESP32-C6 discovery not implemented")


def start(name, panel_host, log):
    """Start only on explicit opt-in; diagnostics must never block Portall."""
    stop = threading.Event()
    atexit.register(stop.set)

    def serve():
        zc = None
        info = None
        try:
            from zeroconf import IPVersion, Zeroconf
            address = route_ip(panel_host)
            identity = uuid.uuid5(uuid.NAMESPACE_DNS,
                                  socket.gethostname() + "/" + name)
            log("Windows discovery test: " + radio_status())
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
                server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                server.bind((address, PORT))
                server.listen(4)
                server.settimeout(0.5)
                zc = Zeroconf(interfaces=[address], ip_version=IPVersion.V4Only)
                info = service_info(name, address, identity)
                zc.register_service(info)
                log(f"Windows discovery TEST ONLY: {info.name} at {address}:{PORT}; "
                    f"mDNS host {info.server}, container_id={identity}")
                log("Windows discovery test: no Wi-Fi Direct advertisement, "
                    "RTSP or video; Win+K may not list Portall")
                while not stop.is_set():
                    try:
                        connection, peer = server.accept()
                    except socket.timeout:
                        continue
                    with connection:
                        if not lan_ipv4(peer[0]):
                            continue
                        log(f"Windows discovery test: TCP connection from {peer[0]}")
                        try:
                            command, _ = receive_message(connection)
                            log(f"Windows discovery test: MS-MICE {COMMANDS[command]} "
                                "received; ending diagnostic connection (no RTSP)")
                        except (OSError, EOFError, ValueError):
                            log("Windows discovery test: no valid complete MS-MICE message")
        except Exception as error:
            log(f"Windows discovery test unavailable: {type(error).__name__}: {error}")
        finally:
            if zc is not None:
                try:
                    if info is not None:
                        zc.unregister_service(info)
                finally:
                    zc.close()

    thread = threading.Thread(target=serve, name="windows-discovery-test", daemon=True)
    thread.start()
    return stop
