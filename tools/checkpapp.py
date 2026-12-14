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

    python tools/checkpapp.py
    python tools/checkpapp.py --motion [--ref REV]

--motion measures instead: a page that never stops moving, the decode and
the present given what a Waveshare 7B measured on launcher 0.46
(decode 38 ms, present 38 ms: STUB_DECODE_MS, STUB_PRESENT_MS), and
the sender's own stats line read after 15 s. --ref REV builds main.cpp as it
was at REV, to compare."""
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
<div id=box style="position:fixed;left:0;top:0;width:128px;height:128px;background:#e01010"></div>
<script>setTimeout(function(){document.body.style.background='#1030e0';
document.getElementById('box').style.background='#1030e0'},6000);
setTimeout(function(){document.getElementById('box').style.background='#f0f010'},9000)</script>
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


MOTION = b"""<!doctype html><html><body style="margin:0">
<canvas id=c width=1024 height=600></canvas><script>
var c=document.getElementById('c').getContext('2d'),t=0;
(function f(){t++;for(var i=0;i<40;i++){c.fillStyle='hsl('+((t*7+i*9)%360)+',80%,50%)';
c.fillRect((i*97+t*13)%1024,(i*53+t*7)%600,180,140);}requestAnimationFrame(f);})();
</script></body></html>"""


def build(work, ref=None):
    exe = work / "portall_host"
    src = ROOT / "p4launcher/portall/main.cpp"
    if ref:
        src = work / "main_ref.cpp"
        src.write_bytes(subprocess.run(["git", "-C", str(ROOT), "show",
                                        f"{ref}:p4launcher/portall/main.cpp"],
                                       capture_output=True, check=True).stdout)
    inc = [f"-I{ROOT / 'p4launcher/portall'}", f"-I{SDK / 'include'}",
           f"-I{SDK.parent / 'components/papp_abi/include'}"]
    r = subprocess.run(["g++", "-std=gnu++17", "-O1", "-Wall", "-Werror", *inc,
                        '-DPAPP_APP_VERSION="test"', str(src),
                        str(ROOT / "tools/papptest/stub_papp.cpp"), "-ljpeg", "-pthread",
                        "-o", str(exe)], capture_output=True, text=True)
    return exe, r


def motion(ref):
    global PAGE
    PAGE = MOTION
    work = Path(tempfile.mkdtemp())
    exe, r = build(work, ref)
    if r.returncode:
        print(r.stderr[-800:])
        return 1
    web = ThreadingHTTPServer(("127.0.0.1", 0), Page)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    env = dict(os.environ, STUB_SECONDS="22", STUB_DECODE_MS="38", STUB_PRESENT_MS="38",
               STUB_RCVBUF=os.environ.get("STUB_RCVBUF", "65536"))
    app = subprocess.Popen([str(exe)], env=env, stderr=subprocess.PIPE, text=True)
    time.sleep(0.5)
    argv = [sys.executable, str(ROOT / "components/portall/ha_send.py"),
            "--host", "127.0.0.1", "--port", "5000",
            "--url", f"http://127.0.0.1:{web.server_address[1]}/",
            "--width", "1024", "--height", "600", "--no-token", "--audio", "off",
            "--stats", "--fps", "30", "--urgent-fps", "30"]
    if os.environ.get("CHROMIUM"):
        argv += ["--browser", os.environ["CHROMIUM"]]
    sender = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              text=True, start_new_session=True)
    try:
        app_err = app.communicate(timeout=60)[1]
    except subprocess.TimeoutExpired:
        app.kill()
        app_err = app.communicate()[1] + "\n(the app did not end by itself)"
    os.killpg(sender.pid, 9)
    out = sender.communicate()[0]
    shown = [ln.split("Portall: ", 1)[1] for ln in app_err.splitlines()
             if "img/s" in ln]
    for ln in shown[-4:-1]:
        print("   app:", ln)
    lines = [ln for ln in out.splitlines() if "pictures/s" in ln]
    for ln in lines[-3:]:
        m = re.search(r"([\d.]+) pictures/s.*?([\d.]+) KiB/s, panel wait (\d+)%", ln)
        print("  ", m.groups() if m else ln[:160])
    return 0


def run_case(exe, work, web, render):
    Page.clicks = []
    dump = work / "screen.ppm"
    if dump.exists():
        dump.unlink()
    env = dict(os.environ, STUB_SECONDS="40", STUB_TOUCH="11,11.2,512,300",
               STUB_FINGERS="16,19,3", STUB_DUMP=str(dump))
    app = subprocess.Popen([str(exe)], env=env, stderr=subprocess.PIPE, text=True)
    time.sleep(0.5)
    argv = [sys.executable, str(ROOT / "components/portall/ha_send.py"),
            "--host", "127.0.0.1", "--port", "5000",
            "--url", f"http://127.0.0.1:{web.server_address[1]}/",
            "--width", "1024", "--height", "600", "--no-token", "--audio", "off",
            "--stats",
            # No finished picture: it is a second whole picture after every
            # change, which leaves both of the app's buffers up to date and
            # would hide a partial update drawn on a stale one.
            "--no-refine"]
    if render:
        argv += ["--render-width", str(render[0]), "--render-height", str(render[1])]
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
    pw, ph = render or (1024, 600)

    check("the add-on connected to the app", "the add-on connected" in app_err, app_err[-400:])
    presents = int((re.search(r"(\d+) presents", app_err) or [0, 0])[1])
    check("pictures reached the screen", presents > 0, app_err[-400:])
    check("no picture was refused by the decoder", "was not decoded" not in app_err,
          app_err[-400:])
    if render:
        check(f"the app takes the {pw}x{ph} pictures' size",
              f"pictures are {pw}x{ph}" in app_err, app_err[-400:])
    click = Page.clicks[0] if Page.clicks else ""
    ok = bool(click) and all(abs(int(v) - w) <= 3 for v, w in
                             zip(re.findall(r"=(\d+)", click), (pw // 2, ph // 2)))
    check(f"a tap at the middle of the panel lands at the middle of the {pw}x{ph} page",
          ok, click or out[-600:])
    check("three fingers held end the app before its time", ended < 30, f"{ended:.1f} s")
    if dump.exists():
        data = dump.read_bytes()
        dims = data.split(b"\n")[1].split()
        dw, dh = int(dims[0]), int(dims[1])
        head = data.index(b"255\n") + 4

        def at(x, y):
            return data[head + (y * dw + x) * 3: head + (y * dw + x) * 3 + 3]
        check(f"the screen is {pw}x{ph}", (dw, dh) == (pw, ph), f"{dw}x{dh}")
        px = at(dw // 2, dh // 2)
        check("the screen shows the page as it is now, blue", px[2] > 150 and px[0] < 80,
              f"rgb {tuple(px)}")
        box = at(30, 30)
        check("a small change after a whole one lands on the whole one, not on the "
              "picture before it", box[0] > 180 and box[1] > 180 and box[2] < 100
              and px[2] > 150, f"box rgb {tuple(box)}, middle {tuple(px)}")
    else:
        check("the screen was written out", False)


def main():
    if "--motion" in sys.argv:
        ref = sys.argv[sys.argv.index("--ref") + 1] if "--ref" in sys.argv else None
        return motion(ref)
    work = Path(tempfile.mkdtemp())
    exe = work / "portall_host"
    inc = [f"-I{ROOT / 'p4launcher/portall'}", f"-I{SDK / 'include'}",
           f"-I{SDK.parent / 'components/papp_abi/include'}"]
    r = subprocess.run(["g++", "-std=gnu++17", "-O1", "-Wall", "-Werror", *inc,
                        '-DPAPP_APP_VERSION="test"', str(ROOT / "p4launcher/portall/main.cpp"),
                        str(ROOT / "tools/papptest/stub_papp.cpp"), "-ljpeg", "-pthread", "-o", str(exe)],
                       capture_output=True, text=True)
    check("the app compiles on Linux against the stand-in launcher", r.returncode == 0,
          r.stderr[-600:])
    if r.returncode:
        return 1
    web = ThreadingHTTPServer(("127.0.0.1", 0), Page)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    print("At the panel's own size:")
    run_case(exe, work, web, None)
    print("Rendered at half size, scaled up by the launcher:")
    run_case(exe, work, web, (512, 296))
    print("ok" if not failures else f"{failures} ECHEC")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
