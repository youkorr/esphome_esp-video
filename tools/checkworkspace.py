#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2024-2026 youkorr
# Part of Portall: https://github.com/youkorr/esphome_esp-video
"""Touch from the P4 Launcher's Workspace app, which reads Portall's frames.

Workspace's "SVP Relay" receiver parses the same 16-byte udisp header, and
sends its touches back -- in Portall's own 'T' format -- only after a header
of type 0x21 with x = 1. Read off workspace.papp's relay parser, not from a
specification: there is none published.

  * the request is the 16 bytes that parser expects;
  * parse_messages skips Workspace's other replies (P, R, X) whole, so an x
    coordinate of 0x54 inside one is never read as a touch;
  * run.py: workspace: true puts --relay-input on the line, render_width and
    render_height reach the sender, and nothing changes without it;
  * the shipped sender, against a stand-in Workspace that sends touches only
    once asked: the request is the first thing on the wire and a tap there
    reaches the page.

    python3 tools/checkworkspace.py
"""

import os
import socket
import struct
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "components" / "portall"))
sys.path.insert(0, str(ROOT / "portall"))

from udisp_send import build_relay_input, parse_messages  # noqa: E402

failures = 0


def check(what, ok, detail=""):
    global failures
    print(f"  {'ok  ' if ok else 'ECHEC'}  {what}" + (f"  ({detail})" if detail and not ok else ""))
    if not ok:
        failures += 1


def wire_cases():
    header = build_relay_input()
    crc, kind, cmd, x, y, w, h, packed = struct.unpack("<HBBHHHHI", header)
    check("the request is 16 bytes", len(header) == 16)
    check("of type 0x21, x = 1 and no payload",
          (kind, x, packed >> 10) == (0x21, 1, 0))

    t = b"T\x01\x00" + struct.pack("<HH", 300, 200)
    pointer = b"P" + struct.pack("<hh", 0x54, 0x54) + b"\x00\x01"
    stream = pointer + b"R\x07\x00" + b"X\x41\x00\x00\x00" + t
    messages, tail = parse_messages(stream)
    check("P, R and X are skipped whole and the touch after them is read",
          messages == [("touch", [(0, 300, 200)])] and tail == b"",
          repr(messages))
    from udisp_send import build_audio_header  # noqa: PLC0415
    _, _, _, _, _, w, h, _ = struct.unpack("<HBBHHHHI", build_audio_header(960, 1, 48000, True))
    check("for Workspace a mono 48 kHz block says 1 channel and 48000 Hz", (w, h) == (1, 48000))
    _, _, _, _, _, w, h, _ = struct.unpack("<HBBHHHHI", build_audio_header(960))
    check("for a Portall board it stays 0 and 0, as it always was", (w, h) == (0, 0))
    from udisp_send import build_heartbeat  # noqa: PLC0415
    check("the heartbeat for Workspace is type 0, which it accepts",
          build_heartbeat(True)[2] == 0 and build_heartbeat()[2] == 0xFF)
    messages, tail = parse_messages(pointer[:4])
    check("a P cut short waits for the rest", messages == [] and tail == pointer[:4])


def addon_cases():
    import run  # noqa: PLC0415

    base = {"name": "ws", "host": "10.0.0.9", "url": "http://x",
            "width": 1024, "height": 600}
    line = run.command_for(dict(base, workspace=True, render_width=512,
                                render_height=300))
    check("workspace: true puts --relay-input on the sender's line",
          "--relay-input" in line)
    check("render_width and render_height reach the sender",
          "--render-width" in line and "512" in line and "--render-height" in line)
    plain = run.command_for(dict(base))
    check("without it, neither", "--relay-input" not in plain
          and "--render-width" not in plain)
    check("workspace: false is not on", "--relay-input" not in
          run.command_for(dict(base, workspace=False)))


class Page(BaseHTTPRequestHandler):
    def do_GET(self):
        body = (b"<!doctype html><body style='margin:0;background:#123'>"
                b"<div id=b style='width:100vw;height:100vh' "
                b"onclick=\"fetch('/clicked?x='+event.clientX+'&y='+event.clientY,"
                b"{keepalive:true})\"></div>")
        if self.path.startswith("/clicked"):
            Page.clicks.append(self.path)
            body = b"ok"
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


Page.clicks = []


def sender_case():
    try:
        import playwright  # noqa: F401,PLC0415
    except ImportError:
        print("  --    the sender half needs Playwright; skipped")
        return
    web = ThreadingHTTPServer(("127.0.0.1", 0), Page)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    lsock = socket.socket()
    lsock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    lsock.bind(("127.0.0.1", 0))
    lsock.listen(1)
    port = lsock.getsockname()[1]
    seen = {}

    def workspace():
        conn, _ = lsock.accept()
        conn.settimeout(30)
        first = b""
        while len(first) < 16:
            first += conn.recv(16 - len(first))
        seen["first"] = first
        asked = first == build_relay_input()
        if not asked:
            return  # Workspace keeps its touches: nothing is sent
        # Workspace's own greeting (relay.c, relay_open_format) for a
        # 1024x600 screen, which the sender must read past.
        conn.sendall(bytes([ord("C"), 16, ord("V"), 0, 4, 0x58, 2, 0, 0, 0, 16, 0,
                            ord("A"), 48, 0, ord("N"), 2, ord("L"), 48, 0, 48, 0,
                            ord("F"), 1, ord("S"), 1]))

        # And it closes on any type it does not know, as relay.c does.
        def read():
            data = b""
            try:
                while True:
                    while len(data) < 16:
                        more = conn.recv(65536)
                        if not more:
                            return
                        data += more
                    kind = data[2]
                    size = struct.unpack_from("<I", data, 12)[0] >> 10
                    if kind not in (0, 3, 0x10, 0x20, 0x21, 0x22, 0x23, 0x24, 0x7E):
                        seen["refused"] = kind
                        conn.close()
                        return
                    if kind == 3:
                        seen.setdefault("picture", time.time())
                    while len(data) < 16 + size:
                        more = conn.recv(65536)
                        if not more:
                            return
                        data += more
                    data = data[16 + size:]
            except OSError:
                return
        threading.Thread(target=read, daemon=True).start()
        # A pointer report first, then a tap in Workspace's screen pixels,
        # at the middle of a 1024x600 screen.
        # Eight seconds of a still page after its first picture, so the
        # sender has had to say it is alive at least once.
        while "picture" not in seen and "refused" not in seen:
            time.sleep(0.1)
        time.sleep(8.0)
        conn.sendall(b"P" + struct.pack("<hh", 0x54, 0x54) + b"\x00\x00")
        for count in (1, 0):
            conn.sendall(b"T" + bytes([count])
                         + (b"\x00" + struct.pack("<HH", 512, 300) if count else b""))
            time.sleep(0.15)
        time.sleep(6)

    threading.Thread(target=workspace, daemon=True).start()
    argv = [sys.executable, str(ROOT / "components" / "portall" / "ha_send.py"),
            "--host", "127.0.0.1", "--port", str(port),
            "--url", f"http://127.0.0.1:{web.server_address[1]}/",
            "--width", "1024", "--height", "600",
            "--render-width", "512", "--render-height", "300",
            "--no-token", "--relay-input", "--audio", "off"]
    if os.environ.get("CHROMIUM"):
        argv += ["--browser", os.environ["CHROMIUM"]]
    proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, start_new_session=True)
    deadline = time.time() + 40
    while time.time() < deadline and not Page.clicks:
        time.sleep(0.2)
    os.killpg(proc.pid, 9)
    out = proc.communicate()[0]
    check("nothing the sender writes makes Workspace close the connection",
          "refused" not in seen, f"type {seen.get('refused', 0):#x}")
    check("the sender says it is tuned for Workspace's software decoder",
          "Workspace relay: rectangles rather than whole panels" in out)
    check("the request is the first thing the sender writes",
          seen.get("first") == build_relay_input(), repr(seen.get("first")))
    clicked = Page.clicks[0] if Page.clicks else ""
    ok = False
    if clicked:
        q = dict(p.split("=") for p in clicked.split("?", 1)[1].split("&"))
        ok = abs(int(q["x"]) - 256) <= 3 and abs(int(q["y"]) - 150) <= 3
    check("a tap at Workspace's (512,300) lands at the middle of the 512x300 page",
          ok, clicked or out[-800:])


def main():
    print("Wire:")
    wire_cases()
    print("Add-on:")
    addon_cases()
    print("Sender:")
    sender_case()
    print("ok" if failures == 0 else f"{failures} ECHEC")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
