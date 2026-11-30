#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2024-2026 youkorr
# Part of Portall: https://github.com/youkorr/esphome_esp-video
"""Are the pictures a panel receives made with their own Huffman tables, and
does jpeg_optimize: false give the standard ones back?

WHY THIS EXISTS. The standard tables are 420 bytes of every JPEG and fit no
picture in particular; tables computed for each picture are 8-11% smaller on
a video frame at quality 25-30, 12-15% on a whole dashboard and up to 40% on a
small rectangle, for one or two milliseconds more of encoding. The P4's
decoder builds its tables from each picture's DHT segment either way.

    python3 tools/checkjpegopt.py [--sender PATH]

Runs the shipped sender against a fake panel on a page with a moving card,
reads the DHT segments of what arrives and compares them with the standard
ones (Annex K), both ways; then run.py's command_for both ways. Needs
Playwright, a Chromium and Pillow.
"""
import http.server
import io
import os
import pathlib
import signal
import socket
import subprocess
import sys
import threading
import time

HERE = pathlib.Path(__file__).resolve().parent.parent
SENDER_DIR = HERE / "components" / "portall"
sys.path.insert(0, str(SENDER_DIR))
sys.path.insert(0, str(HERE / "portall"))


def option(name, default):
    for n, arg in enumerate(sys.argv):
        if arg == name and n + 1 < len(sys.argv):
            return sys.argv[n + 1]
    return default


SENDER = option("--sender", str(SENDER_DIR / "ha_send.py"))
fails = 0


def check(what, ok, detail=""):
    global fails
    print(("  ok     " if ok else "  ECHEC  ") + what
          + (f"  ({detail})" if detail else ""))
    if not ok:
        fails += 1


PAGE = b"""<!doctype html><meta charset=utf-8><style>
body{margin:0;background:#111;color:#ddd;font:22px sans-serif}
.c{position:absolute;left:30px;top:40px;width:300px;height:160px;border-radius:14px;
 background:linear-gradient(135deg,#1d2430,#3a4a66)}
</style><div class=c id=c>sensor.salon 21.4</div><script>
let n=0;setInterval(()=>{n++;const c=document.getElementById('c');
c.style.left=(30+(n*7)%200)+'px';c.textContent='sensor.salon '+(20+n%30/10).toFixed(1)},120);
</script>"""

# The standard DC tables' code counts (ITU T.81 Annex K.3), luminance and
# chrominance: a JPEG made without optimisation carries exactly these.
STANDARD_DC_BITS = (bytes([0, 1, 5, 1, 1, 1, 1, 1, 1, 0, 0, 0, 0, 0, 0, 0]),
                    bytes([0, 3, 1, 1, 1, 1, 1, 1, 1, 1, 1, 0, 0, 0, 0, 0]))


def dc_tables(jpeg):
    """The code counts of every DC table in a JPEG's DHT segments."""
    out, i = [], 2
    while i + 4 <= len(jpeg) and jpeg[i] == 0xFF:
        marker, length = jpeg[i + 1], int.from_bytes(jpeg[i + 2:i + 4], "big")
        if marker == 0xC4:
            j, end = i + 4, i + 2 + length
            while j < end:
                tc = jpeg[j] >> 4
                bits = jpeg[j + 1:j + 17]
                if tc == 0:
                    out.append(bytes(bits))
                j += 17 + sum(bits)
        if marker == 0xDA:
            break
        i += 2 + length
    return out


def baseline(jpeg):
    """True when the frame header is SOF0, the only one the P4 decodes."""
    i = 2
    while i + 4 <= len(jpeg) and jpeg[i] == 0xFF:
        marker = jpeg[i + 1]
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            return marker == 0xC0
        i += 2 + int.from_bytes(jpeg[i + 2:i + 4], "big")
    return False


def serve():
    class Site(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(PAGE)))
            self.end_headers()
            self.wfile.write(PAGE)
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def run(extra):
    from udisp_send import _HEADER, UDISP_TYPE_JPG
    from PIL import Image
    server = serve()
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    blobs = []

    def accept():
        conn, _ = listener.accept()
        stream = b""
        while True:
            try:
                data = conn.recv(65536)
            except OSError:
                return
            if not data:
                return
            stream += data
            while len(stream) >= _HEADER.size:
                _, kind, _, _, _, _, _, packed = _HEADER.unpack_from(stream)
                total = packed >> 10
                if len(stream) < _HEADER.size + total:
                    break
                if kind == UDISP_TYPE_JPG:
                    blobs.append(stream[_HEADER.size:_HEADER.size + total])
                stream = stream[_HEADER.size + total:]
    threading.Thread(target=accept, daemon=True).start()
    command = [sys.executable, "-u", SENDER, "--host", "127.0.0.1",
               "--port", str(listener.getsockname()[1]),
               "--url", f"http://127.0.0.1:{server.server_address[1]}/",
               "--no-token", "--not-home-assistant", "--width", "480",
               "--height", "320", "--audio", "off", "--keyboard", "off",
               "--fps", "10", *extra]
    process = subprocess.Popen(command, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, text=True,
                               start_new_session=True)
    lines = []
    threading.Thread(target=lambda: lines.extend(process.stdout),
                     daemon=True).start()
    end = time.monotonic() + 40
    while len(blobs) < 25 and time.monotonic() < end:
        time.sleep(0.2)
    os.killpg(process.pid, signal.SIGKILL)
    process.wait()
    server.shutdown()
    decoded = 0
    for blob in blobs:
        try:
            Image.open(io.BytesIO(blob)).load()
            decoded += 1
        except Exception:  # noqa: BLE001
            pass
    tables = [t for blob in blobs for t in dc_tables(blob)]
    return blobs, decoded, tables, "".join(lines)


def main():
    print(f"sender: {SENDER}")
    print("Default: tables made for each picture")
    blobs, decoded, tables, _ = run([])
    check("pictures arrive", len(blobs) >= 10, f"{len(blobs)}")
    check("every one decodes", decoded == len(blobs), f"{decoded} of {len(blobs)}")
    check("every one is baseline, which the P4's decoder takes",
          blobs and all(map(baseline, blobs)),
          f"{sum(map(baseline, blobs))} of {len(blobs)}")
    check("they carry tables that are not the standard ones",
          tables and sum(t not in STANDARD_DC_BITS for t in tables) >= len(tables) // 2,
          f"{sum(t not in STANDARD_DC_BITS for t in tables)} of {len(tables)} DC tables")
    print("--no-jpeg-optimize: the standard tables")
    blobs2, decoded2, tables2, out2 = run(["--no-jpeg-optimize"])
    check("pictures arrive", len(blobs2) >= 10, f"{len(blobs2)}")
    check("every one decodes", decoded2 == len(blobs2), f"{decoded2} of {len(blobs2)}")
    check("every DC table is the standard one",
          tables2 and all(t in STANDARD_DC_BITS for t in tables2),
          f"{sum(t in STANDARD_DC_BITS for t in tables2)} of {len(tables2)}")
    check("the sender says so", "standard Huffman tables" in out2)
    if blobs and blobs2:
        mean = sum(map(len, blobs)) / len(blobs)
        mean2 = sum(map(len, blobs2)) / len(blobs2)
        check("made tables are lighter on the same page", mean < mean2,
              f"{mean:.0f} B against {mean2:.0f} B a picture")
    print("The add-on's command line:")
    import run as addon
    base = {"name": "salon", "host": "192.168.1.15", "url": "http://x/"}
    line = addon.command_for(dict(base))
    check("on by default: no flag", "--no-jpeg-optimize" not in line)
    line = addon.command_for(dict(base, jpeg_optimize=False))
    check("jpeg_optimize: false gives --no-jpeg-optimize",
          "--no-jpeg-optimize" in line)
    print("all good" if not fails else f"{fails} failure(s)")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
