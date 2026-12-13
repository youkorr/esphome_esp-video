#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2024-2026 youkorr
# Part of Portall: https://github.com/youkorr/esphome_esp-video
"""p4launcher/portall/main.cpp on Linux, against the real add-on sender.

The PAPP2 calls the app makes are stood in for by tools/papptest/stub_papp.cpp
(a framebuffer, BSD sockets, libjpeg for the hardware engine). The sender is
components/portall/ha_send.py with no Workspace setting: to it the app is an
ordinary Portall screen. Checks that a page reaches the screen and a change
of it too, that a tap lands where it was made, and that three fingers end the
app. Needs g++, libjpeg, Playwright; CHROMIUM names a browser.

    python tools/checkpapp.py"""
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SDK = Path(os.environ.get("PAPP_SDK", "/home/user/giltal/esp32_p4_launcher/papp-sdk"))
failures = 0


def check(name, ok, detail=""):
    global failures
    print(f"  {'ok' if ok else 'ECHEC'}  {name}" + ("" if ok else f"  ({detail})"))
    failures += 0 if ok else 1


PAGE = b"""<!doctype html><html><body style="margin:0;background:#e01010;height:100vh"
onclick="fetch('/clicked?x='+event.clientX+'&y='+event.clientY)">
<script>setTimeout(function(){document.body.style.background='#1030e0'},6000)</script>
</body></html>"""


class Page(BaseHTTPRequestHandler):
    clicks = []

    def do_GET(self):
        if self.path.startswith("/clicked"):
            Page.clicks.append(self.path)
        body = PAGE if self.path == "/" else b"ok"
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def main():
    work = Path(tempfile.mkdtemp())
    exe = work / "portall_host"
    inc = [f"-I{ROOT / 'p4launcher/portall'}", f"-I{SDK / 'include'}",
           f"-I{SDK.parent / 'components/papp_abi/include'}"]
    r = subprocess.run(["g++", "-std=gnu++17", "-O1", "-Wall", "-Werror", *inc,
                        '-DPAPP_APP_VERSION="test"', str(ROOT / "p4launcher/portall/main.cpp"),
                        str(ROOT / "tools/papptest/stub_papp.cpp"), "-ljpeg", "-o", str(exe)],
                       capture_output=True, text=True)
    check("the app compiles on Linux against the stand-in launcher", r.returncode == 0,
          r.stderr[-600:])
    if r.returncode:
        return 1
    web = ThreadingHTTPServer(("127.0.0.1", 0), Page)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    dump = work / "screen.ppm"
    env = dict(os.environ, STUB_SECONDS="40", STUB_TOUCH="11,11.2,512,300",
               STUB_FINGERS="16,19,3", STUB_DUMP=str(dump))
    app = subprocess.Popen([str(exe)], env=env, stderr=subprocess.PIPE, text=True)
    time.sleep(0.5)
    argv = [sys.executable, str(ROOT / "components/portall/ha_send.py"),
            "--host", "127.0.0.1", "--port", "5000",
            "--url", f"http://127.0.0.1:{web.server_address[1]}/",
            "--width", "1024", "--height", "600", "--no-token", "--audio", "off",
            "--stats"]
    if os.environ.get("CHROMIUM"):
        argv += ["--browser", os.environ["CHROMIUM"]]
    sender = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              text=True, start_new_session=True)
    started = time.time()
    try:
        app_err = app.communicate(timeout=45)[1]
    except subprocess.TimeoutExpired:
        app.kill()
        app_err = app.communicate()[1]
    ended = time.time() - started
    os.killpg(sender.pid, 9)
    out = sender.communicate()[0]

    check("the add-on connected to the app", "the add-on connected" in app_err, app_err[-400:])
    presents = int((re.search(r"(\d+) presents", app_err) or [0, 0])[1])
    check("pictures reached the screen", presents > 0, app_err[-400:])
    check("no picture was refused by the decoder", "was not decoded" not in app_err,
          app_err[-400:])
    click = Page.clicks[0] if Page.clicks else ""
    ok = bool(click) and all(abs(int(v) - w) <= 3 for v, w in
                             zip(re.findall(r"=(\d+)", click), (512, 300)))
    check("a tap at (512,300) on the screen lands at (512,300) on the page", ok,
          click or out[-600:])
    check("three fingers held end the app before its time", ended < 30, f"{ended:.1f} s")
    if dump.exists():
        data = dump.read_bytes()
        head = data.index(b"255\n") + 4
        px = data[head + (300 * 1024 + 512) * 3: head + (300 * 1024 + 512) * 3 + 3]
        check("the screen shows the page as it is now, blue", px[2] > 150 and px[0] < 80,
              f"rgb {tuple(px)}")
    else:
        check("the screen was written out", False)
    m = re.findall(r"([\d.]+) pictures/s.*?panel wait (\d+)%", out)
    print("  sender:", m[-3:] if m else out[-300:])
    print("ok" if not failures else f"{failures} ECHEC")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
