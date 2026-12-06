"""PA01 TLS authentication, exact block shape, panel selection and standby."""
import pathlib
import socket
import ssl
import sys
import tempfile
import threading

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "portall"))
import portall_audio as audio
import portall_display as pd
from secondary_display import Bridge

assert audio.BLOCK_BYTES == 3528
assert audio.unique_sink("192.168.1.20", ["192.168.1.20", "192.168.1.21"]) == "portall_192_168_1_20"
assert audio.unique_sink("a-b", ["a-b", "a.b"]) is None
bridge = Bridge("a" * 40)
gate = audio.Gate(bridge)
viewer = "b" * 32
bridge.viewer(viewer, True)
assert gate.current() is None
ticket = gate.begin()
assert gate.allowed(ticket)
blocks = []
class FakePlayback:
    def __init__(self, sink):
        assert sink == "portall_test"
    def __enter__(self):
        return self
    def write(self, block):
        blocks.append(block)
    def __exit__(self, *_):
        pass

with tempfile.TemporaryDirectory() as root:
    context, pin = pd.make_context(root)
    credential = pathlib.Path(root) / "key"
    credential.write_bytes(b"k" * 32)
    client_context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    client_context.check_hostname = False
    client_context.verify_mode = ssl.CERT_NONE
    for mode in ("badkey", "standby", "ok", "closed_video"):
        if mode == "standby":
            bridge.viewer(viewer, False)
        elif mode == "ok":
            bridge.viewer(viewer, True)
        elif mode == "closed_video":
            bridge.viewer(viewer, True)
            gate.end(ticket)
        a, b = socket.socketpair()
        errors = []
        def server():
            try:
                with context.wrap_socket(a, server_side=True) as tls:
                    audio.receive(tls, credential, gate, "portall_test", pd.exact, FakePlayback)
            except EOFError:
                pass
            except Exception as error:
                errors.append(error)
        thread = threading.Thread(target=server)
        thread.start()
        with client_context.wrap_socket(b, server_hostname="Portall") as tls:
            key = b"x" * 32 if mode == "badkey" else b"k" * 32
            tls.sendall(audio.MAGIC + key)
            assert pd.exact(tls, 1) == (b"\x01" if mode == "ok" else b"\x00")
            if mode == "ok":
                pcm = b"\x01\x00" * (audio.BLOCK_BYTES // 2)
                tls.sendall(pcm)
                assert pd.exact(tls, 1) == b"\x01"
                assert blocks == [pcm]
                bridge.viewer(viewer, False)
                try:
                    tls.sendall(pcm)
                    assert pd.exact(tls, 1) == b"\x00"
                except (OSError, EOFError):
                    pass
        thread.join(4)
        assert not thread.is_alive() and not errors, errors
    # PA02 streams beyond the PA01 two-second limit. Revoke the video ticket
    # during playback and verify that no later block reaches the selected sink.
    class StreamingPlayback(FakePlayback):
        def write(self, block):
            super().write(block)
            bridge.viewer(viewer, True)
            if len(blocks) == audio.TEST_BLOCKS + 3:
                gate.end(ticket)
    blocks.clear()
    bridge.viewer(viewer, True)
    ticket = gate.begin()
    a, b = socket.socketpair()
    def stream_server():
        try:
            with context.wrap_socket(a, server_side=True) as tls:
                audio.receive(tls, credential, gate, "portall_test", pd.exact, StreamingPlayback)
        except Exception as error:
            errors.append(error)
    thread = threading.Thread(target=stream_server)
    thread.start()
    with client_context.wrap_socket(b, server_hostname="Portall") as tls:
        tls.sendall(audio.STREAM_MAGIC + b"k" * 32)
        assert pd.exact(tls, 1) == b"\x01"
        for _ in range(audio.TEST_BLOCKS + 3):
            tls.sendall(pcm)
        thread.join(6)
    assert not thread.is_alive() and not errors, errors
    assert blocks == [pcm] * (audio.TEST_BLOCKS + 3)
print("Portall PA01/PA02 authentication, continuous playback and session revocation: passed")
