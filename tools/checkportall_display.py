"""TLS pin, authentication and real JPEG transport test."""
import hashlib
import io
import pathlib
import socket
import ssl
import struct
import sys
import tempfile
import threading
from PIL import Image

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "portall"))
import portall_display as pd
from secondary_display import Bridge

with tempfile.TemporaryDirectory() as folder:
    context, pin = pd.make_context(folder)
    bridge = Bridge("a" * 40)
    out = io.BytesIO()
    Image.new("RGB", (64, 32), "red").save(out, "JPEG")
    jpeg = out.getvalue()
    for good in (False, True):
        raw_a, raw_b = socket.socketpair()
        errors = []
        def server():
            try:
                with context.wrap_socket(raw_a, server_side=True) as conn:
                    pd.receive(conn, bridge, b"12345678")
            except EOFError:
                pass
            except Exception as error:
                errors.append(error)
        thread = threading.Thread(target=server)
        thread.start()
        client = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        client.check_hostname = False
        client.verify_mode = ssl.CERT_NONE  # explicit pin before authentication
        with client.wrap_socket(raw_b, server_hostname="Portall") as conn:
            assert hashlib.sha256(conn.getpeercert(binary_form=True)).hexdigest()[:24] == pin
            conn.sendall(b"PD01" + (b"12345678" if good else b"00000000"))
            assert conn.recv(1) == (b"\x01" if good else b"\x00")
            if good:
                conn.sendall(struct.pack("!I", len(jpeg)) + jpeg)
                assert conn.recv(1) == b"\x01"
                assert bridge.latest()[0] == jpeg
            else:
                assert bridge.latest()[0] is None
        thread.join(6)
        assert not thread.is_alive() and not errors, errors
print("Portall Display TLS pairing and JPEG stream: passed")
