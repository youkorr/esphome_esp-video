"""TLS pairing, SAS confirmation, reconnect and real JPEG transport."""
import hashlib
import io
import pathlib
import socket
import ssl
import struct
import sys
import tempfile
import threading
import time
from PIL import Image

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "portall"))
import portall_display as pd
from secondary_display import Bridge

assert pd.panel_dimensions({"width": 800, "height": 1280, "rotate": "90"}) == (1280, 800)
assert pd.panel_dimensions({"width": 800, "height": 1280, "rotate": "0"}) == (800, 1280)
assert pd.panel_dimensions({"width": 1024, "height": 600, "rotate": "180"}) == (1024, 600)
assert pd.panel_dimensions({"width": 800, "height": 1280, "rotate": 270}) == (1280, 800)
assert pd.panel_dimensions({}) == (0, 0)
assert pd.panel_dimensions({"width": 9999, "height": 600}) == (0, 0)
with tempfile.TemporaryDirectory() as folder:
    context, pin = pd.make_context(folder)
    assert pd.make_context(folder)[1] == pin
    credential = pathlib.Path(folder) / "paired-pc.key"
    bridge = Bridge("a" * 40)
    pairing = pd.Pairing()
    out = io.BytesIO()
    Image.new("RGB", (64, 32), "red").save(out, "JPEG")
    jpeg = out.getvalue()
    saved = None
    for mode in ("reject", "pair", "reconnect", "native_reconnect", "native_pair", "demand_reconnect", "badkey"):
        raw_a, raw_b = socket.socketpair()
        errors = []
        def server():
            try:
                with context.wrap_socket(raw_a, server_side=True) as conn:
                    pd.receive(conn, bridge, pairing, pin, credential, (15, 1280, 65), (1280, 800))
            except EOFError:
                pass
            except Exception as error:
                errors.append(error)
        thread = threading.Thread(target=server)
        thread.start()
        client = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        client.check_hostname = False
        client.verify_mode = ssl.CERT_NONE
        with client.wrap_socket(raw_b, server_hostname="Portall") as conn:
            assert hashlib.sha256(conn.getpeercert(binary_form=True)).digest() == pin
            if mode in ("reject", "pair", "native_pair"):
                nonce = b"x" * 32
                conn.sendall((b"PD03P" if mode == "native_pair" else b"PD02P") + hashlib.sha256(nonce).digest())
                remote = pd.exact(conn, 32)
                conn.sendall(nonce)
                for _ in range(100):
                    pending = pairing.status()
                    if pending:
                        break
                    time.sleep(.01)
                assert pending["code"] == pd.sas(pin, nonce, remote)
                assert not pairing.decide("wrong", True)
                conn.sendall(b"\x01")
                assert pairing.decide(pending["id"], mode in ("pair", "native_pair"))
                assert pd.exact(conn, 1) == (b"\x01" if mode in ("pair", "native_pair") else b"\x00")
                if mode in ("pair", "native_pair"):
                    saved = pd.exact(conn, 32)
                    assert credential.read_bytes() == saved
            else:
                conn.sendall((b"PD04R" if mode == "demand_reconnect" else b"PD03R" if mode == "native_reconnect" else b"PD02R") + (saved if mode in ("reconnect", "native_reconnect", "demand_reconnect") else bytes(32)))
                assert pd.exact(conn, 1) == (b"\x01" if mode in ("reconnect", "native_reconnect", "demand_reconnect") else b"\x00")
            if mode in ("pair", "reconnect", "native_reconnect", "native_pair", "demand_reconnect"):
                assert pd.exact(conn, 4) == struct.pack("!BHB", 15, 1280, 65)
                if mode.startswith(("native_", "demand_")):
                    assert pd.exact(conn, 4) == struct.pack("!HH", 1280, 800)
                if mode == "demand_reconnect":
                    viewer = "b" * 32
                    conn.sendall(bytes(4))
                    assert pd.exact(conn, 1) == b"\x00"
                    assert bridge.viewer(viewer, True)
                    conn.sendall(bytes(4))
                    assert pd.exact(conn, 1) == b"\x01"
                conn.sendall(struct.pack("!I", len(jpeg)) + jpeg)
                assert pd.exact(conn, 1) == b"\x01"
                assert bridge.latest()[0] == jpeg
                if mode == "demand_reconnect":
                    assert bridge.viewer(viewer, False)
                    conn.sendall(struct.pack("!I", len(jpeg)) + jpeg)
                    assert pd.exact(conn, 1) == b"\x00"
                    assert bridge.latest()[0] is None
                    assert bridge.viewer(viewer, True)
                    conn.sendall(bytes(4))
                    assert pd.exact(conn, 1) == b"\x01"
                    conn.sendall(struct.pack("!I", len(jpeg)) + jpeg)
                    assert pd.exact(conn, 1) == b"\x01"
                    assert bridge.latest()[0] == jpeg
            elif mode == "reject":
                assert not credential.exists()
        thread.join(6)
        assert not thread.is_alive() and not errors, errors
print("Portall Display SAS pairing, TLS reconnect and JPEG stream: passed")

# PT09R is a separate, paired-only, bounded upload. It must not publish
# a JPEG or start a viewer/audio session.
with tempfile.TemporaryDirectory() as folder:
    context, pin = pd.make_context(folder)
    credential = pathlib.Path(folder) / "paired-pc.key"
    key = b"k" * 32
    credential.write_bytes(key)
    bridge = Bridge("a" * 40)
    for valid in (False, True):
        raw_a, raw_b = socket.socketpair()
        errors = []
        def server():
            try:
                with context.wrap_socket(raw_a, server_side=True) as conn:
                    pd.receive(conn, bridge, pd.Pairing(), pin, credential, (60, 1280, 65))
            except Exception as error:
                errors.append(error)
        thread = threading.Thread(target=server)
        thread.start()
        client = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        client.check_hostname = False
        client.verify_mode = ssl.CERT_NONE
        with client.wrap_socket(raw_b, server_hostname="Portall") as conn:
            conn.sendall(b"PT09R" + (key if valid else b"x" * 32))
            assert pd.exact(conn, 1) == (b"\x01" if valid else b"\x00")
            if valid:
                block = b"z" * 65536
                for _ in range(pd.SPEEDTEST_BYTES // len(block)):
                    conn.sendall(block)
                elapsed = struct.unpack("!I", pd.exact(conn, 4))[0]
                assert 1 <= elapsed <= 30000
        thread.join(6)
        assert not thread.is_alive() and not errors, errors
        assert bridge.latest()[0] is None and not bridge.viewer_active()
print("PT09 authenticated TLS upload: passed")


# Independent cursor capability is bound to the active authenticated video
# session. Old credentials cannot be reused as cursor capabilities.
with tempfile.TemporaryDirectory() as folder:
    context, pin = pd.make_context(folder)
    credential = pathlib.Path(folder) / "paired-pc.key"
    key = b"k" * 32
    credential.write_bytes(key)
    bridge = Bridge("a" * 40)
    bridge.cursor_port = pd.CURSOR_PORT
    viewer = "b" * 32
    assert bridge.viewer(viewer, True)
    client = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    client.check_hostname = False
    client.verify_mode = ssl.CERT_NONE
    errors = []
    def launch(fn):
        raw_a, raw_b = socket.socketpair()
        def server():
            try:
                with context.wrap_socket(raw_a, server_side=True) as conn:
                    fn(conn)
            except EOFError:
                pass
            except Exception as error:
                errors.append(error)
        thread = threading.Thread(target=server)
        thread.start()
        return client.wrap_socket(raw_b, server_hostname="Portall"), thread

    video, video_thread = launch(lambda conn: pd.receive(conn, bridge, pd.Pairing(), pin, credential, (60, 1280, 65), (1280, 800)))
    with video:
        video.sendall(b"PD10R" + key)
        assert pd.exact(video, 1) == b"\x01"
        assert pd.exact(video, 8) == struct.pack("!BHBHH", 60, 1280, 65, 1280, 800)
        assert pd.exact(video, 2) == struct.pack("!H", pd.CURSOR_PORT)
        capability = pd.exact(video, 32)
        assert capability != key and bridge.cursor_enabled()
        invalid, invalid_thread = launch(lambda conn: pd.receive_cursor(conn, bridge))
        with invalid:
            invalid.sendall(b"PC10" + key)
            assert pd.exact(invalid, 1) == b"\x00"
        invalid_thread.join(5)
        cur, cur_thread = launch(lambda conn: pd.receive_cursor(conn, bridge))
        with cur:
            cur.sendall(b"PC10" + capability)
            assert pd.exact(cur, 1) == b"\x01"
            cur.sendall(struct.pack("!BHH", 2, 32768, 12345))
            for _ in range(100):
                if bridge.cursor_state(viewer) == (2, 32768, 12345):
                    break
                time.sleep(.005)
            assert bridge.cursor_state(viewer) == (2, 32768, 12345)
            assert bridge.cursor_state("c" * 32) == (0, 0, 0)
            claim = bridge.claim_cursor_stream(viewer)
            assert claim is not None and bridge.claim_cursor_stream(viewer) is None
            assert bridge.next_cursor(viewer, claim, None) == (2, 32768, 12345)
            bridge.release_cursor_stream(claim)
            bridge.viewer(viewer, False)
            assert bridge.cursor_state(viewer) == (0, 0, 0)
            assert bridge.next_cursor(viewer, claim, None) is None
        cur_thread.join(5)
        assert bridge.cursor_state(viewer) == (0, 0, 0)
    video_thread.join(5)
    assert not bridge.cursor_enabled() and not errors
print("PD10 independent cursor session: passed")
