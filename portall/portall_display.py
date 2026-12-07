"""Portall Display v2: TLS, six-digit short authentication string, one PC.

The client commits to its random nonce before the server chooses its nonce.
Both compare a SAS bound to the TLS leaf certificate. No desktop or reusable
credential is sent before physical approval on the selected panel. A first
connection is not authenticated by PKI; the user MUST compare both codes.
"""
import atexit
import datetime
import hashlib
import hmac
import os
import pathlib
import secrets
import socket
import ssl
import struct
import threading
import time

from secondary_display import MAX_BYTES
import portall_audio
import portall_files
from windows_discovery import lan_ipv4, route_ip

PORT = 7251
CURSOR_PORT = 7254
MAGIC = b"PD02"
SPEEDTEST_BYTES = 8 * 1024 * 1024


def private_write(path, data):
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_CREAT | os.O_TRUNC | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(data)
    tmp.chmod(0o600)
    os.replace(tmp, path)


def make_context(folder):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID
    folder = pathlib.Path(folder)
    certfile, keyfile = folder / "cert.pem", folder / "key.pem"
    if not certfile.exists() or not keyfile.exists():
        key = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Portall Display")])
        now = datetime.datetime.now(datetime.timezone.utc)
        cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
                .public_key(key.public_key()).serial_number(x509.random_serial_number())
                .not_valid_before(now - datetime.timedelta(minutes=5))
                .not_valid_after(now + datetime.timedelta(days=3650))
                .sign(key, hashes.SHA256()))
        private_write(keyfile, key.private_bytes(serialization.Encoding.PEM,
                          serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        private_write(certfile, cert.public_bytes(serialization.Encoding.PEM))
    cert = x509.load_pem_x509_certificate(certfile.read_bytes())
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(certfile, keyfile)
    pin = hashlib.sha256(cert.public_bytes(serialization.Encoding.DER)).digest()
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


def sas(pin, client_nonce, server_nonce):
    digest = hashlib.sha256(MAGIC + pin + client_nonce + server_nonce).digest()
    return f"{int.from_bytes(digest[:4], 'big') % 1_000_000:06d}"


class Pairing:
    def __init__(self):
        self.lock = threading.Lock()
        self.pending = None
        self.event = threading.Event()
        self.approved = False

    def begin(self, code):
        with self.lock:
            self.event.clear()
            self.approved = False
            self.pending = {"id": secrets.token_hex(16), "code": code}

    def status(self):
        with self.lock:
            return dict(self.pending) if self.pending else None

    def decide(self, request_id, allow):
        with self.lock:
            if not self.pending or not hmac.compare_digest(self.pending["id"], request_id):
                return False
            self.pending = None
            self.approved = allow is True
            self.event.set()
            return True

    def finish(self):
        with self.lock:
            self.pending = None
            self.approved = False
            self.event.set()


def authenticate(conn, pairing, pin, credential_file, mode=None):
    mode = exact(conn, 5) if mode is None else mode
    if mode == MAGIC + b"R":
        supplied = exact(conn, 32)
        try:
            stored = credential_file.read_bytes()
        except OSError:
            stored = b""
        ok = len(stored) == 32 and hmac.compare_digest(stored, supplied)
        conn.sendall(b"\x01" if ok else b"\x00")
        return ok
    if mode != MAGIC + b"P":
        return False
    commitment = exact(conn, 32)
    server_nonce = secrets.token_bytes(32)
    conn.sendall(server_nonce)
    client_nonce = exact(conn, 32)
    if not hmac.compare_digest(commitment, hashlib.sha256(client_nonce).digest()):
        conn.sendall(b"\x00")
        return False
    pairing.begin(sas(pin, client_nonce, server_nonce))
    try:
        # PC must explicitly confirm, then the panel must approve the same SAS.
        if exact(conn, 1, 90) != b"\x01" or not pairing.event.wait(90) or not pairing.approved:
            conn.sendall(b"\x00")
            return False
        credential = secrets.token_bytes(32)
        private_write(credential_file, credential)
        conn.sendall(b"\x01" + credential)
        return True
    finally:
        pairing.finish()


def panel_dimensions(panel):
    """Native logical desktop size, accounting for the sender's rotation."""
    try:
        width, height = int(panel["width"]), int(panel["height"])
        rotate = int(panel.get("rotate") or 0)
    except (KeyError, TypeError, ValueError, OverflowError):
        return 0, 0
    if not (320 <= width <= 1920 and 320 <= height <= 1920
            and width * height <= 1920 * 1080 and rotate in (0, 90, 180, 270)):
        return 0, 0
    return (height, width) if rotate in (90, 270) else (width, height)


def receive_speedtest(conn, log=None):
    """One bounded authenticated upload, no frame publication or audio gate."""
    start = time.monotonic()
    remaining = SPEEDTEST_BYTES
    while remaining:
        size = min(65536, remaining)
        exact(conn, size, timeout=max(0.0, 30 - (time.monotonic() - start)))
        remaining -= size
    elapsed = max(1, round((time.monotonic() - start) * 1000))
    conn.sendall(struct.pack("!I", elapsed))
    if log is not None:
        log(f"Portall Display TLS speedtest: {SPEEDTEST_BYTES * 8 / elapsed / 1000:.2f} Mbit/s, {elapsed} ms")
    return True


def receive_cursor(conn, bridge):
    # A short-lived random capability, delivered only over the authenticated
    # video connection. No reusable pairing credential on this channel.
    if exact(conn, 4, 3) != b"PC10":
        return False
    token = exact(conn, 32, 3)
    if not bridge.attach_cursor(token):
        conn.sendall(b"\x00")
        return False
    try:
        conn.sendall(b"\x01")
        while True:
            shape, x, y = struct.unpack("!BHH", exact(conn, 5, 2))
            if not bridge.update_cursor(token, shape, x, y):
                return False
    finally:
        bridge.detach_cursor(token)


def start_cursor(address, context, bridge, stop, log):
    """One bounded independent LAN listener; failure keeps the baked cursor."""
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind((address, CURSOR_PORT))
        server.listen(1)
        server.settimeout(0.5)
    except OSError as error:
        server.close()
        log(f"Portall Cursor unavailable: {error}")
        return
    bridge.cursor_port = CURSOR_PORT

    def serve():
        try:
            with server:
                while not stop.is_set():
                    try:
                        raw, peer = server.accept()
                    except socket.timeout:
                        continue
                    with raw:
                        if not lan_ipv4(peer[0]):
                            continue
                        try:
                            raw.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                            raw.settimeout(3)
                            with context.wrap_socket(raw, server_side=True) as conn:
                                receive_cursor(conn, bridge)
                        except (OSError, EOFError, ValueError):
                            pass
        finally:
            bridge.cursor_port = 0
    threading.Thread(target=serve, name="portall-cursor", daemon=True).start()
    log(f"Portall Cursor PC10 TLS: {address}:{CURSOR_PORT}")


def receive(conn, bridge, pairing, pin, credential_file, profile, dimensions=(0, 0), audio_gate=None, log=None):
    mode = exact(conn, 5)
    if mode == b"PT09R":
        if not authenticate(conn, pairing, pin, credential_file, MAGIC + b"R"):
            return False
        return receive_speedtest(conn, log)
    # PD05 is PD04 with the panel's touches riding on every answer: after the
    # one-byte answer, two bytes of length and that many bytes of lines (see
    # secondary_display.input_line). A PC that never asks for it is answered
    # exactly as before.
    # PD06 adds what the PC shows on the Portall screen: a "frame" whose
    # length is 1, 2 or 3 -- never a frame's in any version, so an older
    # add-on could not mistake it -- carries the widgets, the plain desktop
    # or no widgets at all, and is answered like a heartbeat.
    # PD08 keeps ordered replies and the PD07 wire format. A capable PC
    # may send a second frame before consuming the first reply.
    separate_cursor = mode in (b"PD10P", b"PD10R")
    fast = separate_cursor or mode in (b"PD07P", b"PD07R", b"PD08P", b"PD08R", b"PD09P", b"PD09R")
    views = fast or mode in (b"PD06P", b"PD06R")
    events = views or mode in (b"PD05P", b"PD05R")
    demand = events or mode in (b"PD04P", b"PD04R")
    native = demand or mode in (b"PD03P", b"PD03R")
    # Keep PD02 authentication, SAS, certificate and saved credentials intact.
    if native:
        mode = MAGIC + mode[-1:]
    if not authenticate(conn, pairing, pin, credential_file, mode):
        return False
    cursor_token = None
    ticket = None
    input_started = False
    try:
        # Publish session readiness before sending the final handshake bytes:
        # clients may send touches/audio as soon as the profile is received.
        if events:
            bridge.input_session(True)
            input_started = True
        if separate_cursor:
            cursor_token = bridge.begin_cursor()
        ticket = audio_gate.begin() if demand and audio_gate is not None else None
        conn.sendall(struct.pack("!BHB", profile[0] if fast else min(30, profile[0]), *profile[1:]))
        if native:
            conn.sendall(struct.pack("!HH", *dimensions))
        if cursor_token is not None:
            conn.sendall(struct.pack("!H", bridge.cursor_port) + cursor_token)
        return receive_video(conn, bridge, demand, native, events, views, log)
    finally:
        if cursor_token is not None:
            bridge.end_cursor(cursor_token)
        if input_started:
            bridge.input_session(False)
        if ticket is not None:
            audio_gate.end(ticket)


def answer(bridge, ok, events):
    """The byte that answers a frame or a heartbeat, and with PD05 the
    touches waiting for the PC."""
    head = b"\x01" if ok else b"\x00"
    if not events:
        return head
    lines = bridge.take_input()
    return head + struct.pack("!H", len(lines)) + lines


def receive_video(conn, bridge, demand, native, events=False, views=False, log=None):
    first = True
    start = time.monotonic()
    count = size_sum = 0
    read_sum = validate_sum = ack_sum = 0.0
    while True:
        size = struct.unpack("!I", exact(conn, 4, 20 if first and native else 5))[0]
        first = False
        if views and 1 <= size <= 3:
            bridge.set_view(size)
            conn.sendall(answer(bridge, bridge.viewer_active(), events))
            continue
        if demand and size == 0:
            conn.sendall(answer(bridge, bridge.viewer_active(), events))
            continue
        if not 4 <= size <= MAX_BYTES:
            raise ValueError("invalid frame size")
        t0 = time.monotonic()
        frame = exact(conn, size)
        t1 = time.monotonic()
        if not bridge.publish(frame, require_viewer=demand):
            raise ValueError("invalid JPEG")
        t2 = time.monotonic()
        active = not demand or bridge.viewer_active()
        conn.sendall(answer(bridge, active, events))
        t3 = time.monotonic()
        if not active:
            start = t3
            count = size_sum = 0
            read_sum = validate_sum = ack_sum = 0.0
        elif log is not None:
            count += 1
            size_sum += size
            read_sum += t1 - t0
            validate_sum += t2 - t1
            ack_sum += t3 - t2
            elapsed = t3 - start
            if elapsed >= 5 and count:
                log(f"Portall Display RX: {count/elapsed:.1f} fps | {size_sum*8/elapsed/1e6:.2f} Mbit/s JPEG | "
                    f"read {1000*read_sum/count:.1f} ms | validate {1000*validate_sum/count:.1f} ms | ACK send {1000*ack_sum/count:.1f} ms")
                start = t3
                count = size_sum = 0
                read_sum = validate_sum = ack_sum = 0.0


def start(bridge, panel_host, log, *, panel_name, profile, dimensions=(0, 0), audio_sink=None, data_root="/data/portall-display",
          files_root=None):
    bridge.poll_fps = profile[0]
    stop = threading.Event()
    atexit.register(stop.set)

    def serve():
        pairing = Pairing()
        try:
            address = route_ip(panel_host)
            folder = pathlib.Path(data_root) / hashlib.sha256(panel_name.casefold().encode()).hexdigest()[:24]
            folder.mkdir(parents=True, mode=0o700, exist_ok=True)
            folder.chmod(0o700)
            context, pin = make_context(folder)
            credential_file = folder / "paired-pc.key"
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
                server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                server.bind((address, PORT))
                server.listen(2)
                server.settimeout(0.5)
                bridge.pairing = (address, "")
                bridge.pairing_control = pairing
                audio_gate = portall_audio.Gate(bridge) if audio_sink else None
                if audio_gate is not None:
                    portall_audio.start(address, context, credential_file, audio_gate,
                                        audio_sink, exact, lan_ipv4, stop, log)
                start_cursor(address, context, bridge, stop, log)
                if files_root:
                    portall_files.start(address, context, credential_file, files_root,
                                        exact, lan_ipv4, stop, log)
                log(f"Portall Display v2: TLS receiver at {address}:{PORT}; "
                    f"defaults {profile[0]} fps / {profile[1]} px / JPEG {profile[2]}")
                while not stop.is_set():
                    try:
                        raw, peer = server.accept()
                    except socket.timeout:
                        continue
                    with raw:
                        if not lan_ipv4(peer[0]):
                            continue
                        try:
                            raw.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                            raw.settimeout(3)
                            with context.wrap_socket(raw, server_side=True) as conn:
                                log(f"Portall Display: TLS connection from {peer[0]}")
                                receive(conn, bridge, pairing, pin, credential_file, profile, dimensions, audio_gate, log)
                        except (OSError, EOFError, ValueError):
                            pass
                        finally:
                            pairing.finish()
                    if not stop.is_set():
                        stop.wait(1)
        except Exception as error:
            log(f"Portall Display unavailable: {type(error).__name__}: {error}")
        finally:
            stop.set()
            bridge.pairing = None
            bridge.pairing_control = None

    threading.Thread(target=serve, name="portall-display", daemon=True).start()
    return stop
