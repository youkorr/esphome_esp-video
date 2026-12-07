#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2024-2026 youkorr
# Part of Portall: https://github.com/youkorr/esphome_esp-video
"""The panel's touches, from the Écran secondaire page to the PC.

Three halves, each run as shipped:

- the add-on's lines and their queue (secondary_display.input_line, Bridge);
- PD05 on a real TLS socket through portall_display.receive, beside a PD04
  client that must be answered byte for byte as before;
- the real page in Chromium, driven the way the panel's sender drives it --
  a tap is a click where the finger lifted, a drag is a pointer moved to where
  it landed and then wheel steps -- with the lines read back off the queue.

And the PC's own check of a line (PortallDisplay.InputAllowed, compiled from
tools/PortallDisplay.ps1 with Mono) must take every line the add-on makes and
refuse the rest.

Needs Playwright (CHROMIUM names a browser if Playwright's own is not
installed); the Windows half needs mcs and mono and is skipped without them.
"""
import hashlib
import io
import os
import pathlib
import select
import shutil
import socket
import ssl
import struct
import subprocess
import sys
import tempfile
import threading
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "portall"))

from PIL import Image
import launcher
import portall_display as pd
import secondary_display as sd

failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name + (f"  ({detail})" if detail and not ok else ""))
    if not ok:
        failures.append(name)


def lines_checks():
    good = [sd.input_line({"k": "tap", "x": 0.5, "y": 0.25}),
            sd.input_line({"k": "move", "g": 3, "x": 0.1, "y": 1, "dx": -0.0123, "dy": 2}),
            sd.input_line({"k": "swipe", "g": 999999999, "d": "left", "x": 0, "y": 0.5}),
            sd.input_line({"k": "view", "v": "desktop"}), sd.input_line({"k": "view", "v": "widgets"})]
    check("a tap, a drag, a swipe and the dock's button become the PC's lines",
          good == ["tap 0.5000 0.2500", "move 3 0.1000 1.0000 -0.0123 2.0000", "swipe 999999999 left 0.0000 0.5000",
                   "view desktop", "view widgets"], str(good))
    bad = [{"k": "tap", "x": 1.2, "y": 0.5}, {"k": "tap", "x": True, "y": 0.5}, {"k": "tap", "x": float("nan"), "y": 0},
           {"k": "move", "g": -1, "x": 0, "y": 0, "dx": 0, "dy": 0}, {"k": "move", "g": 1, "x": 0, "y": 0, "dx": 3, "dy": 0},
           {"k": "swipe", "g": 1, "d": "up", "x": 0, "y": 0}, {"k": "swipe", "g": "1", "d": "left", "x": 0, "y": 0},
           {"k": "key", "x": 0, "y": 0}, {"k": "view", "v": "off"}, {"k": "view"}, "tap 0.5 0.5", None]
    check("anything else is refused", all(sd.input_line(e) is None for e in bad),
          str([e for e in bad if sd.input_line(e) is not None]))

    now = [0.0]
    bridge = sd.Bridge("a" * 40, clock=lambda: now[0])
    viewer = "b" * 32
    tap = [{"k": "tap", "x": 0.5, "y": 0.5}]
    bridge.viewer(viewer, True)
    check("nothing is kept while no PC reads touches", bridge.queue_input(viewer, tap) == 0 and bridge.take_input() == b"")
    bridge.input_session(True)
    check("nor for a page that is not the one being watched", bridge.queue_input("c" * 32, tap) == 0)
    check("the watching page's touches are kept for the PC", bridge.queue_input(viewer, tap * 3) == 3
          and bridge.take_input() == b"tap 0.5000 0.5000\ntap 0.5000 0.5000\ntap 0.5000 0.5000")
    many = [{"k": "move", "g": i, "x": 0.5, "y": 0.5, "dx": -0.5, "dy": 0.5} for i in range(32)]
    for _ in range(3):
        bridge.queue_input(viewer, many)
    first = bridge.take_input()
    check("one answer carries at most its share, whole lines only",
          0 < len(first) <= sd.INPUT_BATCH and all(l.startswith(b"move ") and l.count(b" ") == 5 for l in first.split(b"\n")), str(len(first)))
    rest = b""
    while True:
        more = bridge.take_input()
        if not more:
            break
        rest += b"\n" + more
    total = first.count(b"\n") + 1 + rest.count(b"\n")
    check("a full queue keeps the newest", total == sd.INPUT_HELD and rest.endswith(b"move 31 0.5000 0.5000 -0.5000 0.5000"), str(total))
    bridge.queue_input(viewer, tap)
    bridge.viewer(viewer, False)
    check("the page leaving drops what it had sent", bridge.take_input() == b"")
    bridge.viewer(viewer, True)
    bridge.queue_input(viewer, tap)
    bridge.set_view(2)
    check("what the PC shows is known while it is connected", bridge.view() == "desktop")
    bridge.input_session(False)
    check("the PC leaving drops it too, and says no more", bridge.take_input() == b"" and not bridge.takes_input()
          and bridge.view() is None)


def socket_checks():
    out = io.BytesIO()
    Image.new("RGB", (64, 32), "red").save(out, "JPEG")
    jpeg = out.getvalue()
    with tempfile.TemporaryDirectory() as folder:
        context, pin = pd.make_context(folder)
        credential = pathlib.Path(folder) / "paired-pc.key"
        key = os.urandom(32)
        credential.write_bytes(key)
        bridge = sd.Bridge("a" * 40)
        viewer = "b" * 32
        for mode in (b"PD09R", b"PD08R", b"PD07R", b"PD06R", b"PD05R", b"PD04R"):
            raw_a, raw_b = socket.socketpair()
            errors = []

            def server():
                try:
                    with context.wrap_socket(raw_a, server_side=True) as conn:
                        pd.receive(conn, bridge, pd.Pairing(), pin, credential, (60, 1280, 70), (1280, 800))
                except EOFError:
                    pass
                except Exception as error:  # noqa: BLE001
                    errors.append(error)
            thread = threading.Thread(target=server)
            thread.start()
            client = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            client.check_hostname = False
            client.verify_mode = ssl.CERT_NONE
            with client.wrap_socket(raw_b, server_hostname="Portall") as conn:
                conn.sendall(mode + key)
                ok = pd.exact(conn, 1) == b"\x01" and pd.exact(conn, 8) == struct.pack("!BHBHH", 60 if mode in (b"PD09R", b"PD08R", b"PD07R") else 30, 1280, 70, 1280, 800)
                name = mode.decode()
                check(f"{name}: the saved pairing is taken", ok)
                check(f"{name}: the bridge knows whether this PC reads touches", bridge.takes_input() == (mode != b"PD04R"))
                if mode in (b"PD09R", b"PD08R", b"PD07R", b"PD06R"):
                    for code, said in ((1, "widgets"), (2, "desktop"), (3, "none")):
                        conn.sendall(struct.pack("!I", code))
                        reply = pd.exact(conn, 3)
                        check(f"PD06: the PC saying it shows {said} is heard and answered like a heartbeat",
                              bridge.view() == said and reply[1:] == b"\x00\x00", repr(reply))
                bridge.viewer(viewer, False)
                conn.sendall(bytes(4))
                if mode in (b"PD09R", b"PD08R", b"PD07R", b"PD06R", b"PD05R"):
                    check(f"{name}: a heartbeat with nobody watching is answered no, and no touches",
                          pd.exact(conn, 3) == b"\x00\x00\x00")
                    bridge.viewer(viewer, True)
                    bridge.queue_input(viewer, [{"k": "tap", "x": 0.25, "y": 0.75}, {"k": "swipe", "g": 4, "d": "right", "x": 0.5, "y": 0.5}])
                    conn.sendall(struct.pack("!I", len(jpeg)) + jpeg)
                    head = pd.exact(conn, 3)
                    body = pd.exact(conn, struct.unpack("!H", head[1:])[0])
                    check(f"{name}: a frame's answer carries the touches waiting, in order",
                          head[:1] == b"\x01" and body == b"tap 0.2500 0.7500\nswipe 4 right 0.5000 0.5000", repr(head + body))
                    conn.sendall(struct.pack("!I", len(jpeg)) + jpeg)
                    check(f"{name}: and the next one is empty again", pd.exact(conn, 3) == b"\x01\x00\x00")
                    if mode in (b"PD09R", b"PD08R"):
                        # Send two JPEGs without reading the first ACK, then
                        # verify ordered replies, latest-image semantics and standby.
                        seq = bridge.latest()[1]
                        packet = struct.pack("!I", len(jpeg)) + jpeg
                        count = 4 if mode == b"PD09R" else 2
                        conn.sendall(packet * count)
                        check(f"{name}: pipelined frames receive ordered ACKs", pd.exact(conn, 3 * count) == b"\x01\x00\x00" * count)
                        check(f"{name}: latest frame advances", bridge.latest()[1] == seq + count)
                        bridge.viewer(viewer, False)
                        conn.sendall(packet + packet)
                        check("PD08: both outstanding frames rejected in standby", pd.exact(conn, 6) == b"\x00\x00\x00" * 2 and bridge.latest()[0] is None)
                        bridge.viewer(viewer, True)
                        conn.sendall(bytes(4))
                        check("PD08: resumes by heartbeat", pd.exact(conn, 3) == b"\x01\x00\x00")
                else:
                    check("PD04: a heartbeat is still answered with one byte", pd.exact(conn, 1) == b"\x00")
                    bridge.viewer(viewer, True)
                    conn.sendall(struct.pack("!I", len(jpeg)) + jpeg)
                    first = pd.exact(conn, 1)
                    waiting = select.select([conn], [], [], 0.5)[0] or conn.pending()
                    check("PD04: a frame is answered with exactly one byte, as before", first == b"\x01" and not waiting)
            thread.join(5)
            check(f"{mode.decode()}: the connection ends cleanly", not errors and not thread.is_alive(), str(errors))
            check(f"{mode.decode()}: and the bridge stops expecting touches", not bridge.takes_input())


def page_checks():
    from playwright.sync_api import sync_playwright
    bridge = sd.Bridge("a" * 40, name="Portall")
    links = [{"name": "Écran secondaire", "url": sd.PATH, "icon": "bureau"}]
    where = launcher.start(links, port=0, clock=False, secondary_display=bridge)
    out = io.BytesIO()
    Image.new("RGB", (1280, 800), (30, 60, 90)).save(out, "JPEG")
    frame = out.getvalue()
    stop = threading.Event()

    def feed():  # the PC, sending its desktop
        while not stop.is_set():
            bridge.publish(frame)
            stop.wait(0.3)
    threading.Thread(target=feed, daemon=True).start()

    def taken(timeout=2.0):
        got, end = [], time.monotonic() + timeout
        while time.monotonic() < end:
            more = bridge.take_input()
            if more:
                got += more.decode().split("\n")
                end = time.monotonic() + 0.2
            time.sleep(0.05)
        return got
    try:
        with sync_playwright() as play:
            browser = play.chromium.launch(executable_path=os.environ.get("CHROMIUM") or None)
            page = browser.new_page(viewport={"width": 1280, "height": 800}, locale="fr-FR")
            page.goto(where.rstrip("/") + sd.PATH)
            page.locator("#frame").wait_for(state="visible", timeout=4000)
            page.mouse.click(640, 200)
            page.locator("#home").wait_for(state="visible", timeout=2000)
            check("with a PC that reads no touches, a tap still shows the way home", bridge.take_input() == b"")
            page.wait_for_timeout(3200)

            bridge.input_session(True)
            page.wait_for_timeout(300)
            check("once the PC reads touches, the way-home button steps aside", page.locator("#home").is_hidden())
            page.mouse.click(640, 200)
            got = taken()
            check("a tap reaches the PC where it landed on the picture", got == ["tap 0.5000 0.2500"], str(got))
            dock = page.locator("#dock")
            check("and brings up Accueil at the top, where it always was",
                  dock.is_visible() and page.locator("#dhome").is_visible() and page.locator("#dview").is_hidden()
                  and page.eval_on_selector("#dock", "(e) => e.getBoundingClientRect().top") < 20)
            page.wait_for_timeout(4300)
            check("which goes away again on its own", dock.is_hidden())

            bridge.set_view(1)
            page.wait_for_timeout(200)
            page.mouse.click(640, 400)
            page.wait_for_timeout(150)
            check("with the widgets shown, the button beside it offers the plain desktop",
                  page.locator("#dview").is_visible() and page.text_content("#dviewt") == "Bureau", page.text_content("#dviewt"))
            taken()
            page.click("#dview")
            got = taken()
            check("pressing it asks the PC for the desktop, and is not a tap on the picture", got == ["view desktop"], str(got))
            bridge.set_view(2)
            page.wait_for_timeout(300)
            check("once the PC shows the desktop, the same button brings the widgets back",
                  page.text_content("#dviewt") == "Widgets", page.text_content("#dviewt"))
            page.click("#dview")
            check("and asks for them", taken() == ["view widgets"])
            bridge.set_view(3)
            page.mouse.click(640, 400)
            page.wait_for_timeout(200)
            check("with no widgets on the PC there is only Accueil", page.locator("#dview").is_hidden() and page.locator("#dhome").is_visible())
            taken()
            page.wait_for_timeout(4300)

            # A drag the way the sender replays one: the pointer to where the
            # finger landed, then the page's movement as wheel steps.
            page.mouse.move(900, 400)
            for _ in range(5):
                page.mouse.wheel(60, 0)
                page.wait_for_timeout(35)
            got = taken()
            moves = [l for l in got if l.startswith("move ")]
            swipes = [l for l in got if l.startswith("swipe ")]
            travel = sum(float(l.split()[4]) for l in moves)
            check("a drag reaches the PC as the finger's own movement, from where it landed",
                  moves and all(l.split()[2:4] == ["0.7031", "0.5000"] for l in moves) and abs(travel + 300 / 1280) < 0.002,
                  f"{got} {travel}")
            check("and becomes one swipe to the left once it has gone far enough sideways",
                  len(swipes) == 1 and swipes[0].split()[2] == "left", str(swipes))
            gesture = swipes[0].split()[1] if swipes else None
            page.mouse.move(100, 400)
            for _ in range(5):
                page.mouse.wheel(-60, 0)
                page.wait_for_timeout(35)
            got = taken()
            swipes = [l for l in got if l.startswith("swipe ")]
            check("a new landing is a new gesture, here a swipe to the right",
                  len(swipes) == 1 and swipes[0].split()[2] == "right" and swipes[0].split()[1] != gesture, str(swipes))
            page.mouse.move(640, 600)
            for _ in range(4):
                page.mouse.wheel(10, 120)
                page.wait_for_timeout(35)
            got = taken()
            check("a drag up and down is no swipe", got and not any(l.startswith("swipe ") for l in got), str(got))
            page.mouse.click(640, 400)
            page.click("#dhome")
            page.wait_for_url(where, timeout=4000)
            check("Accueil leads home to the launcher", page.url == where, page.url)
            browser.close()
    finally:
        stop.set()


def windows_checks():
    if not shutil.which("mcs") or not shutil.which("mono"):
        print("skip the PC's own check of a line: mcs and mono are needed (apt install mono-mcs mono-devel)")
        return
    script = (ROOT / "tools" / "PortallDisplay.ps1").read_text()
    start = script.index("using System;")
    engine = script[start:script.index("\n'@", start)]
    lines = [sd.input_line(e) for e in (
        {"k": "tap", "x": 0, "y": 1}, {"k": "tap", "x": 0.123456, "y": 0.5},
        {"k": "move", "g": 0, "x": 0.5, "y": 0.5, "dx": -2, "dy": 2},
        {"k": "move", "g": 999999999, "x": 1, "y": 0, "dx": 0.00001, "dy": -0.5},
        {"k": "swipe", "g": 12, "d": "right", "x": 1, "y": 1}, {"k": "view", "v": "desktop"}, {"k": "view", "v": "widgets"})]
    refused = ["tap 0.5 0.5", "tap 2.0000 0.5000", "move 1 0.5000 0.5000 3.0000 0.0000",
               "swipe 1 up 0.5000 0.5000", "tap 0.5000 0.5000\nmouse", "key enter", "view off", ""]
    harness = """
public static class InputHarness {
    public static int Main(string[] args) {
        int bad = 0;
        foreach (string line in System.IO.File.ReadAllLines(args[0])) {
            bool want = line.StartsWith("+");
            string text = line.Substring(1).Replace("\\\\n", "\\n");
            if (PortallDisplay.InputAllowed(text) != want) { System.Console.WriteLine("wrong: " + line); bad++; }
        }
        return bad;
    }
}
"""
    with tempfile.TemporaryDirectory() as folder:
        work = pathlib.Path(folder)
        (work / "Engine.cs").write_text(engine)
        (work / "Harness.cs").write_text(harness)
        (work / "lines.txt").write_text("\n".join(["+" + l for l in lines] + ["-" + l.replace("\n", "\\n") for l in refused]) + "\n")
        build = subprocess.run(["mcs", "-langversion:5", "-nowarn:618", "-main:InputHarness", "-out:" + str(work / "h.exe"),
                                "-r:System.dll", "-r:System.Core.dll", "-r:System.Drawing.dll", "-r:System.Windows.Forms.dll",
                                "-r:System.Security.dll", str(work / "Engine.cs"), str(work / "Harness.cs")],
                               capture_output=True, text=True)
        check("the PC's engine compiles as C# 5", build.returncode == 0, build.stdout + build.stderr)
        if build.returncode:
            return
        run = subprocess.run(["mono", str(work / "h.exe"), str(work / "lines.txt")], capture_output=True, text=True, timeout=60)
        check("the PC takes every line the add-on makes and refuses anything else", run.returncode == 0, run.stdout + run.stderr)


def main():
    lines_checks()
    socket_checks()
    page_checks()
    windows_checks()
    print("\n%d failure(s)" % len(failures) if failures else "\nall passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
