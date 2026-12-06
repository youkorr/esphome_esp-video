"""Portall Display v1: authenticated TLS JPEG stream, one selected screen.

No Miracast, no remote input and no virtual Windows display driver.
The on-screen pairing code combines a 96-bit certificate fingerprint prefix
and a random eight-digit secret. Both change on each add-on restart.
"""
import atexit
import datetime
import hashlib
import hmac
import pathlib
import secrets
import socket
import ssl
import struct
import tempfile
import threading
import time

from secondary_display import MAX_BYTES
from windows_discovery import lan_ipv4, route_ip

PORT = 7251
MAGIC = b"PD01"


def make_context(folder):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Portall Display")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(minutes=5))
            .not_valid_after(now + datetime.timedelta(days=365))
            .sign(key, hashes.SHA256()))
    folder = pathlib.Path(folder)
    certfile, keyfile = folder / "cert.pem", folder / "key.pem"
    certfile.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    keyfile.write_bytes(key.private_bytes(serialization.Encoding.PEM,
                        serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    keyfile.chmod(0o600)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(certfile, keyfile)
    pin = hashlib.sha256(cert.public_bytes(serialization.Encoding.DER)).hexdigest()[:24]
    return context, pin


def exact(conn, count, timeout=5):
    deadline = time.monotonic() + timeout
    data = bytearray()
    while len(data) < count:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("read deadline")
        conn.settimeout(remaining)
        block = conn.recv(min(count - len(data), 65536))
        if not block:
            raise EOFError
        data.extend(block)
    return bytes(data)


def receive(conn, bridge, secret):
    """Authenticate and consume one bounded frame at a time; no frame queue."""
    if not hmac.compare_digest(exact(conn, 12, 4), MAGIC + secret):
        conn.sendall(b"\x00")
        return False
    conn.sendall(b"\x01")
    while True:
        size = struct.unpack("!I", exact(conn, 4))[0]
        if not 4 <= size <= MAX_BYTES:
            raise ValueError("invalid frame size")
        frame = exact(conn, size)
        if not bridge.publish(frame):
            raise ValueError("invalid JPEG")
        conn.sendall(b"\x01")
    return True


def start(bridge, panel_host, log):
    """Bind the selected panel's private LAN interface; never expose HTTP."""
    stop = threading.Event()
    atexit.register(stop.set)

    def serve():
        try:
            address = route_ip(panel_host)
            with tempfile.TemporaryDirectory(prefix="portall-display-tls-") as folder:
                context, pin = make_context(folder)
                secret = f"{secrets.randbelow(100_000_000):08d}".encode("ascii")
                with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
                    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                    server.bind((address, PORT))
                    server.listen(2)
                    server.settimeout(0.5)
                    bridge.pairing = (address, pin + "-" + secret.decode())
                    log(f"Portall Display v1: TLS receiver at {address}:{PORT}; "
                        "pairing code on selected screen only")
                    # One client; delay each failed handshake/auth attempt.
                    while not stop.is_set():
                        try:
                            raw, peer = server.accept()
                        except socket.timeout:
                            continue
                        with raw:
                            if not lan_ipv4(peer[0]):
                                continue
                            try:
                                raw.settimeout(3)
                                with context.wrap_socket(raw, server_side=True) as conn:
                                    log(f"Portall Display: TLS connection from {peer[0]}")
                                    receive(conn, bridge, secret)
                            except (OSError, EOFError, ValueError):
                                pass
                        if not stop.is_set():
                            stop.wait(1)
        except Exception as error:
            log(f"Portall Display unavailable: {type(error).__name__}: {error}")
        finally:
            bridge.pairing = None

    threading.Thread(target=serve, name="portall-display", daemon=True).start()
    return stop
