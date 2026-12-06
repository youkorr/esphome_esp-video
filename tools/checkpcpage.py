#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2024-2026 youkorr
# Part of Portall: https://github.com/youkorr/esphome_esp-video
"""The PC page end to end, with a stand-in PC instead of Windows.

A fake PC speaks the real PS01 protocol, over TLS, to the shipped listener
(portall_pc.start), authenticated with a saved key and gated on a PD04 session
the way portall_display opens one. The shipped launcher serves /pc from the
same state, and a real browser draws it at the Guition's 1280x800 and presses
it the way a panel does: a tap is a click, a drag is wheel steps.

Needs Playwright and cryptography: run it with the Python that has them, and
set CHROMIUM to a browser if Playwright's own is not installed.
"""
import base64
import json
import os
import pathlib
import socket
import ssl
import struct
import sys
import tempfile
import threading
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "portall"))

import launcher            # noqa: E402
import portall_display     # noqa: E402
import portall_pc          # noqa: E402
import secondary_display   # noqa: E402

failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name + (f"  ({detail})" if detail and not ok else ""))
    if not ok:
        failures.append(name)


# 1x1 PNG, the shape of a media thumbnail.
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")


def status(**over):
    data = {"t": "status", "host": "BUREAU-PC", "cpu": 23.4, "gpu": 41.0,
            "ram": [12 * 2**30, 32 * 2**30], "vram": [6 * 2**30, 12 * 2**30],
            "disk": [412 * 10**9, 1000 * 10**9, "C:"], "net": [34 * 2**20, 2 * 2**20],
            "top": [{"name": "Microsoft Edge", "cpu": 12.0, "mem": 1.8 * 2**30},
                    {"name": "Wallpaper Engine", "cpu": 6.0, "mem": 420 * 2**20}],
            "master": {"vol": 1.0, "mute": False},
            "apps": [{"pid": 4242, "name": "Microsoft Edge", "vol": 0.8, "mute": False, "playing": True},
                     {"pid": 5151, "name": "Wallpaper Engine", "vol": 0.35, "mute": False, "playing": True}],
            "media": {"title": "lofi hip hop radio", "artist": "Lofi Girl", "app": "Microsoft Edge",
                      "status": "playing", "pos": 125.0, "end": 0, "cover": 1,
                      "can": {"play": True, "next": True, "previous": True}}}
    data.update(over)
    return data


class FakePC:
    """The Windows client's side of PS01: a message every 0.2 s, commands back."""
    def __init__(self, port, key):
        self.port, self.key = port, key
        self.outbox = []
        self.commands = []
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.answer = None

    def send(self, message):
        with self.lock:
            self.outbox.append(json.dumps(message).encode())

    def run(self):
        raw = socket.create_connection(("127.0.0.1", self.port), timeout=5)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        with context.wrap_socket(raw) as tls:
            tls.sendall(portall_pc.MAGIC + self.key)
            self.answer = tls.recv(1)
            if self.answer != b"\x01":
                return
            while not self.stop.is_set():
                with self.lock:
                    payload = self.outbox.pop(0) if self.outbox else b""
                tls.sendall(struct.pack("!I", len(payload)) + payload)
                size = struct.unpack("!I", portall_display.exact(tls, 4))[0]
                if size:
                    for line in portall_display.exact(tls, size).decode().splitlines():
                        with self.lock:
                            self.commands.append(line)
                time.sleep(0.2)

    def taken(self):
        with self.lock:
            out, self.commands = self.commands, []
        return out


def wait_for(test, timeout=4.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = test()
        if value:
            return value
        time.sleep(0.05)
    return test()


def units():
    s = portall_pc.clean_status(status(cpu=250, apps=[{"pid": True, "name": "x", "vol": 1},
                                                       {"pid": 7, "name": "ok\u0007", "vol": 2},
                                                       {"pid": 7, "name": "dup", "vol": 0.5}]))
    check("a CPU load is held to 100", s["cpu"] == 100)
    check("an app entry with a boolean pid is refused", all(a["pid"] != 1 for a in s["apps"]))
    check("a control character is taken out of a name", s["apps"][0]["name"] == "ok")
    check("a volume is held to 1", s["apps"][0]["vol"] == 1)
    check("the same pid twice is kept once", len(s["apps"]) == 1)
    check("no media gives no media", portall_pc.clean_status({"t": "status"})["media"] is None)
    c = portall_pc.command_from
    check("media commands are the three named",
          c({"do": "media", "what": "playpause"}) == "media playpause"
          and c({"do": "media", "what": "shutdown"}) is None)
    check("a volume needs a pid and a whole level 0-100",
          c({"do": "volume", "pid": 12, "level": 55}) == "volume 12 55"
          and c({"do": "volume", "pid": 12, "level": 101}) is None
          and c({"do": "volume", "pid": "12; rm", "level": 5}) is None
          and c({"do": "volume", "pid": 12, "level": True}) is None)
    check("mute takes a real boolean", c({"do": "mute", "pid": 3, "mute": True}) == "mute 3 1"
          and c({"do": "mute", "pid": 3, "mute": 1}) is None)
    state = portall_pc.State()
    check("nothing is queued while no PC is there", state.ask("media next") is False)
    state.attach()
    for level in (10, 20, 30):
        state.ask(f"volume 9 {level}")
    state.ask("media next")
    check("a dragged volume sends only its last level, and keeps other commands",
          state.take_commands() == b"volume 9 30\nmedia next\n")
    try:
        state.receive(b"{not json")
        ok = False
    except ValueError:
        ok = True
    check("a message that is not JSON ends the link", ok)
    state.receive(json.dumps({"t": "cover", "id": 3, "data": base64.b64encode(b"<svg/>").decode()}).encode())
    check("a cover that is neither PNG nor JPEG is refused", state.get_cover(3) is None)


def main():
    units()
    folder = pathlib.Path(tempfile.mkdtemp(prefix="pcpage-"))
    context, _pin = portall_display.make_context(folder)
    key = os.urandom(32)
    credential = folder / "paired-pc.key"
    credential.write_bytes(key)
    gate = portall_pc.SessionGate()
    bridge = secondary_display.Bridge("t" * 40, name="Portall")
    bridge.pc = portall_pc.State()
    stop = threading.Event()
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    pc_port = probe.getsockname()[1]
    probe.close()
    portall_pc.PORT = pc_port
    portall_pc.start("127.0.0.1", context, credential, gate, bridge.pc,
                     portall_display.exact, lambda _peer: True, stop, lambda line: print("   log:", line))
    time.sleep(0.3)

    refused = FakePC(pc_port, key)
    refused.run()
    check("no PD04 session: the PC is refused", refused.answer == b"\x00")
    wrong = FakePC(pc_port, os.urandom(32))
    ticket = gate.begin()
    wrong.run()
    check("a wrong key is refused", wrong.answer == b"\x00")

    where = launcher.start([{"name": "YouTube", "url": "https://www.youtube.com/tv"}],
                           port=launcher.ANY_PORT if hasattr(launcher, "ANY_PORT") else 0,
                           secondary_display=bridge)
    base = where.rstrip("/")
    pc = FakePC(pc_port, key)
    pc.send(status())
    pc.send({"t": "cover", "id": 1, "type": "image/png", "data": base64.b64encode(PNG).decode()})
    thread = threading.Thread(target=pc.run, daemon=True)
    thread.start()
    check("the paired PC is let in during a session", wait_for(lambda: pc.answer) == b"\x01")
    check("the state says connected", wait_for(lambda: bridge.pc.snapshot()["connected"]))

    from playwright.sync_api import sync_playwright
    with sync_playwright() as play:
        browser = play.chromium.launch(executable_path=os.environ.get("CHROMIUM") or None)
        page = browser.new_page(viewport={"width": 1280, "height": 800}, locale="fr-FR")
        page.goto(base + portall_pc.PAGE_PATH)
        page.wait_for_function("document.getElementById('title').textContent.includes('lofi')", timeout=5000)
        check("the PC's name is shown", page.inner_text("#host") == "BUREAU-PC")
        check("the title, artist and application are shown",
              page.inner_text("#artist") == "Lofi Girl" and page.inner_text("#app") == "Microsoft Edge")
        check("a live stream says so", page.inner_text("#end") == "en direct")
        check("the processor load is drawn", page.inner_text("#cpu") == "23%")
        check("memory is drawn in French units", "/ 32 Go" in page.inner_text("#ram"))
        check("the busiest programs are listed", "Microsoft Edge" in page.inner_text("#top3"))
        check("the cover is the PC's own picture",
              wait_for(lambda: page.evaluate("document.getElementById('cover').naturalWidth") == 1))
        sliders = page.locator("#sliders .ch")
        check("one slider for the PC and one per application", sliders.count() == 3,
              str(sliders.count()))
        check("the whole page fits the panel without scrolling",
              page.evaluate("document.documentElement.scrollHeight <= innerHeight"
                            " && document.documentElement.scrollWidth <= innerWidth"))
        check("the away notice is hidden", page.locator("#away").is_hidden())

        page.click("#play")
        check("the play button reaches the PC", "media playpause" in (wait_for(pc.taken) or []))
        page.click("#next")
        check("next reaches the PC", "media next" in (wait_for(pc.taken) or []))

        edge = sliders.nth(1).locator(".track")
        box = edge.bounding_box()
        page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] * 0.25)
        got = wait_for(pc.taken)
        check("a tap three quarters up a slider sets 75", got and got[-1] == "volume 4242 75", str(got))
        page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        for _ in range(4):
            page.mouse.wheel(0, -box["height"] * 0.05)
        got = wait_for(pc.taken)
        check("a finger dragged down lowers it, and only the last level is sent",
              got and len(got) == 1 and got[0] == "volume 4242 55", str(got))
        check("the slider shows what the finger set", page.inner_text("#sliders .ch:nth-child(2) b") == "55")
        sliders.nth(2).locator(".ico").click()
        check("tapping an application's icon mutes it", "mute 5151 1" in (wait_for(pc.taken) or []))
        master = sliders.nth(0).locator(".track").bounding_box()
        page.mouse.click(master["x"] + master["width"] / 2, master["y"] + master["height"] * 0.5)
        check("the PC's own slider sets the master volume",
              "master 50" in (wait_for(pc.taken) or []))

        pc.send(status(apps=[{"pid": 5151, "name": "Wallpaper Engine", "vol": 0.35, "mute": True, "playing": True},
                             {"pid": 6000, "name": "Spotify", "vol": 0.6, "mute": False, "playing": True},
                             {"pid": 4242, "name": "Microsoft Edge", "vol": 0.55, "mute": False, "playing": False}]))
        time.sleep(1.0)
        names = page.eval_on_selector_all("#sliders .ch small", "e => e.map(x => x.textContent)")
        check("sliders keep their place when another program starts playing",
              names[:3] == ["PC", "Microsoft Edge", "Wallpaper Engine"] and names[3] == "Spotify", str(names))

        page.screenshot(path=str(folder / "pc.png"))
        print("   picture:", folder / "pc.png")

        pc.stop.set()
        thread.join(3)
        check("the page says the PC left", wait_for(lambda: page.locator("#away").is_visible(), 8))
        check("a command after the PC left is refused",
              page.evaluate("fetch('/pc/act',{method:'POST',headers:{'Content-Type':'application/json'},"
                            "body:JSON.stringify({do:'media',what:'next'})}).then(r=>r.status)") == 409)
        status_code = page.evaluate("fetch('/pc/act',{method:'POST',headers:{'Content-Type':'text/plain'},"
                                    "body:'{}'}).then(r=>r.status)")
        check("a command that is not JSON is refused", status_code == 403)
        browser.close()

    gate.end(ticket)
    stop.set()
    print("\n" + ("all passed" if not failures else f"{len(failures)} failed: " + ", ".join(failures)))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
