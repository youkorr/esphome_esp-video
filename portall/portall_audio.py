"""PA01: opt-in, paired TLS audio test to the selected panel's existing sink."""
import hmac
import os
import select
import socket
import subprocess
import threading
import time

PORT = 7252
RATE = 44100
CHANNELS = 2
BLOCK_MS = 20
BLOCK_BYTES = RATE * BLOCK_MS // 1000 * CHANNELS * 2
TEST_BLOCKS = 100
# Bounded jitter tolerance; still revoke immediately on explicit viewer exit.
STREAM_READ_TIMEOUT = 2.0
PLAYBACK_WRITE_TIMEOUT = 0.25
PLAYBACK_LATENCY_MS = 120
MAGIC = b"PA01R"
STREAM_MAGIC = b"PA02R"


def sink_name(host):
    # Match PageAudio in ha_send.py.
    return "portall_" + "".join(c if c.isalnum() else "_" for c in host)[:32]


def unique_sink(host, hosts):
    if not host or sum(sink_name(h) == sink_name(host) for h in hosts) != 1:
        return None
    return sink_name(host)


class Gate:
    """Audio must follow the currently authenticated PD04 video session."""
    def __init__(self, bridge):
        self.bridge = bridge
        self.lock = threading.Lock()
        self.ticket = None

    def begin(self):
        with self.lock:
            self.ticket = object()
            return self.ticket

    def end(self, ticket):
        with self.lock:
            if self.ticket is ticket:
                self.ticket = None

    def current(self):
        with self.lock:
            return self.ticket if self.bridge.viewer_active() else None

    def allowed(self, ticket):
        return ticket is not None and self.current() is ticket


class Playback:
    """Short, bounded writes to an explicitly identified local PulseAudio sink."""
    def __init__(self, sink):
        self.sink = sink
        self.process = None

    def __enter__(self):
        found = subprocess.run(["pactl", "list", "short", "sinks"],
                               capture_output=True, text=True, timeout=2, check=True)
        if not any(len(fields := line.split()) >= 2 and fields[1] == self.sink
                   for line in found.stdout.splitlines()):
            raise OSError("selected panel audio sink not ready")
        # Prevent fallback to the default device on initial stream creation.
        env = dict(os.environ, PULSE_SINK=self.sink)
        self.process = subprocess.Popen(
            ["pacat", "--playback", "--raw", "--device=" + self.sink,
             "--format=s16le", "--rate=" + str(RATE),
             "--channels=" + str(CHANNELS), "--latency-msec=" + str(PLAYBACK_LATENCY_MS),
             "--process-time-msec=20", "--client-name=Portall Display",
             "--stream-name=Portall PC audio"],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, bufsize=0, env=env)
        try:
            os.set_blocking(self.process.stdin.fileno(), False)
        except Exception:
            self.__exit__(None, None, None)
            raise
        return self

    def write(self, block):
        fd = self.process.stdin.fileno()
        deadline = time.monotonic() + PLAYBACK_WRITE_TIMEOUT
        pending = memoryview(block)
        while pending:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or self.process.poll() is not None:
                raise TimeoutError("audio playback blocked")
            if not select.select([], [fd], [], remaining)[1]:
                raise TimeoutError("audio playback deadline")
            try:
                written = os.write(fd, pending)
            except BlockingIOError:
                continue
            if written <= 0:
                raise OSError("audio playback pipe closed")
            pending = pending[written:]

    def __exit__(self, *_):
        process = self.process
        self.process = None
        if process is not None:
            if process.poll() is None:
                process.terminate()
            if process.stdin:
                process.stdin.close()
            try:
                process.wait(timeout=0.5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=1)


def receive(conn, credential_file, gate, sink, exact, playback=Playback, log=None):
    request = exact(conn, len(MAGIC) + 32, 3)
    try:
        stored = credential_file.read_bytes()
    except OSError:
        stored = b""
    ticket = gate.current()
    streaming = request.startswith(STREAM_MAGIC)
    if (request[:len(MAGIC)] not in (MAGIC, STREAM_MAGIC) or len(stored) != 32
            or not hmac.compare_digest(stored, request[len(MAGIC):])
            or ticket is None):
        conn.sendall(b"\x00")
        return False
    with playback(sink) as output:
        if not gate.allowed(ticket):
            conn.sendall(b"\x00")
            return False
        conn.sendall(b"\x01")
        next_block = time.monotonic()
        count = 0
        while streaming or count < TEST_BLOCKS:
            if not gate.allowed(ticket):
                if log and streaming:
                    log(f"Portall Audio: viewer/session inactive after {count} PCM blocks")
                return False
            block = exact(conn, BLOCK_BYTES, 6 if streaming and count == 0 else STREAM_READ_TIMEOUT if streaming else 0.75)
            if not gate.allowed(ticket):
                conn.sendall(b"\x00")
                return False
            # One block at a time, limited to real time.
            now = time.monotonic()
            if next_block > now:
                time.sleep(next_block - now)
            if not gate.allowed(ticket):
                conn.sendall(b"\x00")
                return False
            try:
                output.write(block)
            except OSError as error:
                if log:
                    log(f"Portall Audio: sink write failed after {count} PCM blocks: {error}")
                raise
            next_block = max(next_block + BLOCK_MS / 1000, time.monotonic())
            count += 1
            if not streaming:
                conn.sendall(b"\x01")
        # Allow only the short final buffer, while the selected viewer remains.
        for _ in range(10):
            if not gate.allowed(ticket):
                return False
            time.sleep(.02)
    return True


def start(address, context, credential_file, gate, sink, exact, lan_ipv4, stop, log):
    """Separate listener; audio failures never stop the video receiver."""
    def serve():
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
                server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                server.bind((address, PORT))
                server.listen(1)
                server.settimeout(0.5)
                log(f"Portall Audio PA01: {address}:{PORT} -> {sink}")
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
                                receive(conn, credential_file, gate, sink, exact, log=log)
                        except (OSError, EOFError, ValueError, subprocess.SubprocessError) as error:
                            if not isinstance(error, EOFError):
                                log(f"Portall Audio: {type(error).__name__}: {error}")
        except OSError as error:
            log(f"Portall Audio unavailable: {error}")
    threading.Thread(target=serve, name="portall-audio", daemon=True).start()
