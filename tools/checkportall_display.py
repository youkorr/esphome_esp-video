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
    for mode in ("reject", "pair", "reconnect", "badkey"):
        raw_a, raw_b = socket.socketpair()
        errors = []
        def server():
            try:
                with context.wrap_socket(raw_a, server_side=True) as conn:
                    pd.receive(conn, bridge, pairing, pin, credential, (15, 1280, 65))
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
            if mode in ("reject", "pair"):
                nonce = b"x" * 32
                conn.sendall(b"PD02P" + hashlib.sha256(nonce).digest())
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
                assert pairing.decide(pending["id"], mode == "pair")
                assert pd.exact(conn, 1) == (b"\x01" if mode == "pair" else b"\x00")
                if mode == "pair":
                    saved = pd.exact(conn, 32)
                    assert credential.read_bytes() == saved
            else:
                conn.sendall(b"PD02R" + (saved if mode == "reconnect" else bytes(32)))
                assert pd.exact(conn, 1) == (b"\x01" if mode == "reconnect" else b"\x00")
            if mode in ("pair", "reconnect"):
                assert pd.exact(conn, 4) == struct.pack("!BHB", 15, 1280, 65)
                conn.sendall(struct.pack("!I", len(jpeg)) + jpeg)
                assert pd.exact(conn, 1) == b"\x01"
                assert bridge.latest()[0] == jpeg
            elif mode == "reject":
                assert not credential.exists()
        thread.join(6)
        assert not thread.is_alive() and not errors, errors
print("Portall Display SAS pairing, TLS reconnect and JPEG stream: passed")
