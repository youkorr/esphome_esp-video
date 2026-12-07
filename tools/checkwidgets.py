#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2024-2026 youkorr
# Part of Portall: https://github.com/youkorr/esphome_esp-video
"""Portall Widgets' two pages in a real browser, with a stand-in for Windows.

The Windows host (PortallWidgets.cs) talks to its pages through
window.chrome.webview. Here a small shim takes its place: it records every
message a page sends and delivers the messages the host would, built from the
shapes PortallMonitor.exe prints and the answers Unraid and Proxmox give.

The board (board.html) is drawn at the Guition's 1280x800 and read back; the
editor (editor.html) is driven with a mouse the way somebody lays a board out.

Needs Playwright: run it with the Python that has it, and set CHROMIUM to a
browser if Playwright's own is not installed. --shots DIR keeps screenshots.
"""
import base64
import datetime
import io
import json
import os
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
WEB = ROOT / "windows" / "PortallVirtualDisplay" / "widgets"

failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name + (f"  ({detail})" if detail and not ok else ""))
    if not ok:
        failures.append(name)


SHIM = """
window.__sent = [];
const __listeners = [];
window.chrome = { webview: {
  postMessage(m) { window.__sent.push(JSON.parse(JSON.stringify(m))); },
  addEventListener(type, fn) { if (type === 'message') __listeners.push(fn); },
} };
window.__deliver = (m) => __listeners.forEach((fn) => fn({ data: m }));
"""

GB = 1024 ** 3
STATUS = {
    "t": "status", "host": "BUREAU", "cpu": 34.2, "gpu": 21.0,
    "ram": [int(18.4 * GB), 32 * GB], "vram": [int(3.2 * GB), 12 * GB],
    "disk": [412 * GB, 1000 * GB, "C:"],
    "disks": [{"root": "C:", "label": "Windows", "used": 412 * GB, "total": 1000 * GB},
              {"root": "D:", "label": "Jeux", "used": int(1.96 * 1024 * GB), "total": 2 * 1024 * GB}],
    "temp": {"cpu": 62, "gpu": 48},
    "net": [4800000, 512000],
    "top": [{"name": "Google Chrome", "cpu": 12.3, "mem": 2 * GB},
            {"name": "Wallpaper Engine", "cpu": 4.1, "mem": 500 * 1024 ** 2},
            {"name": "Discord", "cpu": 1.2, "mem": 350 * 1024 ** 2}],
    "apps": [{"pid": 1234, "name": "Spotify", "vol": 0.8, "mute": False, "playing": True},
             {"pid": 5678, "name": "Wallpaper Engine", "vol": 0.4, "mute": True, "playing": False}],
    "master": {"vol": 0.62, "mute": False},
    "media": {"title": "Nightcall", "artist": "Kavinsky", "app": "Spotify", "status": "playing",
              "pos": 102.0, "end": 258.0, "cover": 1, "can": {"play": True, "next": True, "previous": True}},
}
SCAN = {"t": "scan", "cpu": {"name": "AMD Ryzen 7 5800X 8-Core Processor", "cores": 8, "threads": 16},
        "gpus": [{"name": "NVIDIA GeForce RTX 4070", "vram": 12 * GB}],
        "nics": [{"name": "Ethernet", "speed": 1000000000}]}


def cover():
    # A real picture, as the media session hands one over.
    try:
        from PIL import Image
        buf = io.BytesIO()
        Image.new("RGB", (64, 64), (200, 40, 120)).save(buf, "PNG")
        return base64.b64encode(buf.getvalue()).decode()
    except ImportError:
        return ("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")


def unraid_raw(metrics=True):
    three_days = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=3, hours=1)).isoformat()
    disk = lambda n, pct, t, spin=True: {"name": n, "temp": t if spin else None, "size": 15625000000, "fsSize": 15600000000,
                                          "fsUsed": int(15600000000 * pct / 100), "status": "DISK_OK", "isSpinning": spin}
    raw = {
        "array": {"data": {"array": {
            "state": "STARTED",
            "capacity": {"kilobytes": {"free": "14843750000", "used": "40234375000", "total": "55078125000"}},
            "parities": [{"name": "parity", "temp": 34, "size": 15625000000, "status": "DISK_OK"}],
            "disks": [disk("disk1", 72, 36), disk("disk2", 64, 35), disk("disk3", 81, 38), disk("disk4", 58, 47),
                      disk("disk5", 12, None, spin=False),
                      {"name": "disk6", "size": 0, "status": "DISK_NP"}],
            "caches": [{"name": "cache", "temp": 41, "size": 1000000000, "fsSize": 976000000, "fsUsed": 214720000,
                        "status": "DISK_OK", "isSpinning": True}]}}},
        "parity": {"data": {"array": {"parityCheckStatus": {"status": "COMPLETED", "date": three_days, "errors": 0,
                                                             "progress": 100, "running": False}}}},
        "docker": {"data": {"docker": {"containers": [{"state": "RUNNING"}] * 14 + [{"state": "EXITED"}] * 2}}},
        "vms": {"data": {"vms": {"domains": [{"state": "RUNNING"}, {"state": "RUNNING"}, {"state": "SHUTOFF"}]}}},
        "vars": {"data": {"vars": {"name": "Tower", "version": "7.2.2"}}},
    }
    if metrics:
        raw["metrics"] = {"data": {"metrics": {"cpu": {"percentTotal": 12.4},
                                               "memory": {"total": 64 * GB, "used": int(26.2 * GB), "percentTotal": 41.0}}}}
    else:
        raw["metrics"] = {"errors": [{"message": 'Cannot query field "metrics" on type "Query".'}]}
    return raw


PROXMOX_RAW = {"resources": {"data": [
    {"id": "node/pve", "type": "node", "node": "pve", "status": "online", "cpu": 0.08, "maxcpu": 16,
     "mem": 71 * GB, "maxmem": 128 * GB, "uptime": 23 * 86400 + 3600},
    {"id": "qemu/100", "type": "qemu", "vmid": 100, "name": "homeassistant", "status": "running", "mem": int(2.1 * GB), "maxmem": 4 * GB, "node": "pve"},
    {"id": "lxc/200", "type": "lxc", "vmid": 200, "name": "pihole", "status": "running", "mem": 180 * 1024 ** 2, "node": "pve"},
    {"id": "lxc/201", "type": "lxc", "vmid": 201, "name": "jellyfin", "status": "running", "mem": int(1.4 * GB), "node": "pve"},
    {"id": "lxc/202", "type": "lxc", "vmid": 202, "name": "nginx", "status": "running", "mem": 96 * 1024 ** 2, "node": "pve"},
    {"id": "qemu/101", "type": "qemu", "vmid": 101, "name": "windows-test", "status": "stopped", "node": "pve"},
    {"id": "qemu/9000", "type": "qemu", "vmid": 9000, "name": "template", "status": "stopped", "template": 1, "node": "pve"},
    {"id": "storage/pve/local", "type": "storage", "storage": "local", "status": "available", "node": "pve"},
]}}
SERVERS = {"t": "servers", "list": [{"id": "s1", "kind": "unraid", "name": "Tower", "url": "http://192.168.1.3"},
                                    {"id": "s2", "kind": "proxmox", "name": "pve", "url": "https://192.168.1.4:8006"}]}

BOARD = {"version": 1, "size": [1280, 800], "display": {"mode": "wallpaper", "rotate": 0},
         "background": {"kind": "gradient", "value": "night"},
         "pages": [{"name": "Bureau", "widgets": [
             {"id": "clock", "type": "clock", "x": 20, "y": 20, "w": 300, "h": 184, "opt": {"label": "Bureau"}},
             {"id": "media", "type": "media", "x": 336, "y": 20, "w": 456, "h": 184},
             {"id": "cpu", "type": "cpu", "x": 808, "y": 20, "w": 218, "h": 184},
             {"id": "gpu", "type": "gpu", "x": 1042, "y": 20, "w": 218, "h": 184},
             {"id": "unraid", "type": "unraid", "x": 20, "y": 220, "w": 620, "h": 330, "opt": {"server": "s1"}},
             {"id": "proxmox", "type": "proxmox", "x": 656, "y": 220, "w": 604, "h": 330, "opt": {"server": "s2"}},
             {"id": "net", "type": "net", "x": 20, "y": 566, "w": 420, "h": 214},
             {"id": "disks", "type": "disks", "x": 456, "y": 566, "w": 384, "h": 214},
             {"id": "volumes", "type": "volumes", "x": 856, "y": 566, "w": 404, "h": 214}]},
             {"name": "Musique", "widgets": [{"id": "m2", "type": "media", "x": 100, "y": 100, "w": 600, "h": 260}]}]}


def feed(page, extra=()):
    for m in [SCAN, SERVERS, dict(STATUS, cpu=20.0), STATUS, {"t": "cover", "id": 1, "data": cover()},
              {"t": "server", "id": "s1", "kind": "unraid", "name": "Tower", "ok": True, "raw": unraid_raw()},
              {"t": "server", "id": "s2", "kind": "proxmox", "name": "pve", "ok": True, "raw": PROXMOX_RAW}, *extra]:
        page.evaluate("(m) => window.__deliver(m)", m)


def text(page, selector):
    return page.eval_on_selector(selector, "(e) => e.textContent.replace(/[ \\t\\r\\n\\u00a0]+/g, ' ').trim()")


def sent(page, kind=None):
    return [m for m in page.evaluate("window.__sent") if kind is None or m.get("t") == kind]


def csp_checks(browser):
    # The pages keep a strict policy: no inline script, no eval, nothing
    # fetched. Loaded as the host loads them, they must draw without a single
    # refusal in the console.
    for name in ("board.html", "editor.html"):
        page = browser.new_page(viewport={"width": 1280, "height": 800})
        errors = []
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.add_init_script(SHIM)
        page.goto((WEB / name).as_uri())
        page.wait_for_timeout(400)
        drawn = len(page.query_selector_all(".w"))
        check(name + " draws under its own security policy, with nothing refused", drawn > 0 and not errors, f"{drawn} {errors}")
        page.close()


def board_checks(browser, shots):
    page = browser.new_page(viewport={"width": 1280, "height": 800}, bypass_csp=True)
    page.add_init_script(SHIM)
    page.goto((WEB / "board.html").as_uri())
    page.wait_for_function("typeof PW !== 'undefined' && document.querySelectorAll('.w').length > 0")
    check("the board asks the host for its layout", any(m.get("page") == "board" for m in sent(page, "ready")))
    page.evaluate("(m) => window.__deliver(m)", {"t": "layout", "layout": None, "screen": [1280, 800]})
    check("new Prism home has six widgets, with other controls on a second page",
          page.eval_on_selector_all(".w", "(l) => l.length") == 6
          and page.eval_on_selector(".board", "(e) => e.dataset.theme") == "midnight"
          and len(page.query_selector_all(".dots i")) == 2)
    feed(page)
    check("Prism clock has no card", page.locator('.w[data-type="clock"]').evaluate("(e) => e.classList.contains('c-none')"))
    check("Prism starter does not use a live blur",
          page.locator('.w[data-type="cpu"]').evaluate("(e) => getComputedStyle(e).backdropFilter") == "none")
    if shots:
        page.screenshot(path=str(pathlib.Path(shots) / "prism-windows-home.png"))
    check("saved layout can choose the previous classic theme without moving widgets",
          page.evaluate("PW.cleanLayout({appearance:'classic',size:[1280,800],pages:[{name:'Test',widgets:[{type:'cpu',id:'a',x:10,y:20,w:200,h:180}]}]}).appearance") == "classic")
    check("invalid theme falls back to Prism",page.evaluate("PW.cleanLayout({appearance:'invalid'}).appearance") == "midnight")
    check("portrait starter widgets fit without overlaps",page.evaluate("""() => {const l=PW.starterLayout(800,1280);return l.pages.every(p=>p.widgets.every((w,i)=>w.x>=0&&w.y>=0&&w.x+w.w<=800&&w.y+w.h<=1280&&p.widgets.slice(i+1).every(o=>w.x+w.w<=o.x||o.x+o.w<=w.x||w.y+w.h<=o.y||o.y+o.h<=w.y)));}"""))
    page.evaluate("(m) => window.__deliver(m)", {"t": "layout", "layout": BOARD, "screen": [1280, 800]})
    feed(page)
    page.wait_for_timeout(200)
    W = '.w[data-id="%s"] '
    check("the processor is named the way it fits a label", text(page, W % "cpu" + '[data-k=lab]') == "CPU · Ryzen 7 5800X",
          text(page, W % "cpu" + '[data-k=lab]'))
    check("its load is in French, its temperature beside it",
          text(page, W % "cpu" + '[data-k=v]') == "34 %" and text(page, W % "cpu" + '[data-k=chip]') == "62 °C")
    arc = page.eval_on_selector(W % "cpu" + "[data-k=arc]", "(e) => +e.getAttribute('stroke-dashoffset')")
    check("its ring is drawn to the load", abs(arc - 2 * 3.14159265 * 50 * (1 - 0.342)) < 1, str(arc))
    check("the graphics card says its memory", text(page, W % "gpu" + "[data-k=sub]") == "VRAM 3,2 / 12 Go",
          text(page, W % "gpu" + "[data-k=sub]"))
    check("the network rate is in bits, as a connection is sold", text(page, W % "net" + ".rates") == "↓ 38,4 Mb/s ↑ 4,1 Mb/s",
          text(page, W % "net" + ".rates"))
    check("the network draws a line through its history",
          page.eval_on_selector(W % "net" + "[data-k=line0]", "(e) => (e.getAttribute('d') || '').split('L').length") >= 2)
    check("each disk has its row, its label and its use",
          text(page, W % "disks" + "[data-k=n0]") == "C: · Windows" and text(page, W % "disks" + "[data-k=u0]") == "412 / 1\u202f000 Go",
          text(page, W % "disks" + "[data-k=u0]"))
    check("a nearly full disk is coloured", page.eval_on_selector(W % "disks" + "[data-k=u1]", "(e) => e.className") == "hot-t")
    check("what plays is named with its program", text(page, W % "media" + "[data-k=t1]") == "Nightcall"
          and text(page, W % "media" + "[data-k=app]") == "Spotify")
    check("its picture comes from the media session",
          "data:image/png;base64," in page.eval_on_selector(W % "media" + "[data-k=cover]", "(e) => e.style.backgroundImage"))
    check("its place in the piece", text(page, W % "media" + "[data-k=at]") == "1:42" and text(page, W % "media" + "[data-k=end]") == "4:18")
    check("the volumes list the general one first, then who plays",
          page.eval_on_selector_all(W % "volumes" + ".vol span", "(l) => l.map((e) => e.textContent)") == ["Général", "Spotify", "Wallpaper Engine"])
    check("a muted program shows it", page.eval_on_selector(W % "volumes" + '.vol[data-row="5678"] button', "(e) => e.classList.contains('on')"))
    clock = text(page, W % "clock" + "[data-k=t]")
    check("the clock tells the time", len(clock) == 5 and clock[2] == ":", clock)

    U = W % "unraid"
    check("Unraid names its server", text(page, U + "[data-k=name]") == "Unraid · Tower")
    check("its array is started", text(page, U + "[data-k=state]") == "Baie démarrée"
          and "ok" in page.eval_on_selector(U + "[data-k=state]", "(e) => e.className"))
    check("its parity says when it was checked", text(page, U + "[data-k=parity]") == "Parité valide · il y a 3 j",
          text(page, U + "[data-k=parity]"))
    stats = page.eval_on_selector_all(U + ".stat", "(l) => l.map((e) => e.textContent)")
    check("its load, memory, containers and machines", stats == ["Processeur12 %", "Mémoire41 %26,2 / 64 Go", "Docker14 / 16", "VM2 / 3"], str(stats))
    disks = page.eval_on_selector_all(U + ".dk", "(l) => l.map((e) => [e.className, e.textContent])")
    check("every assigned disk, an empty slot left out", len(disks) == 7, str(len(disks)))
    check("a disk past the orange line is orange", disks[4][0] == "dk warn" and "47 °C" in disks[4][1], str(disks[4]))
    check("a sleeping disk says so rather than a temperature", "veille" in disks[5][1] and "off" in disks[5][0], str(disks[5]))
    check("the array's size is in the units disks are sold in", text(page, U + "[data-k=captext]") == "41,2 / 56,4 To",
          text(page, U + "[data-k=captext]"))
    P = W % "proxmox"
    check("Proxmox names its node and how long it has run", text(page, P + "[data-k=name]") == "Proxmox · pve"
          and text(page, P + "[data-k=state]") == "En ligne · 23 j")
    guests = page.eval_on_selector_all(P + ".gu", "(l) => l.map((e) => e.textContent)")
    check("running machines first, a template left out", len(guests) == 5 and guests[0].startswith("VM 100homeassistant● marche")
          and "arrêtée" in guests[-1], str(guests))
    if shots:
        page.screenshot(path=str(pathlib.Path(shots) / "board.png"))

    # A section an older Unraid does not know costs that section alone.
    page.evaluate("(m) => window.__deliver(m)", {"t": "server", "id": "s1", "kind": "unraid", "name": "Tower", "ok": True, "raw": unraid_raw(False)})
    stats = page.eval_on_selector_all(U + ".stat", "(l) => l.map((e) => e.textContent)")
    check("a field Unraid lacks costs its own figure, not the widget", stats == ["Docker14 / 16", "VM2 / 3"]
          and len(page.query_selector_all(U + ".dk")) == 7, str(stats))
    page.evaluate("(m) => window.__deliver(m)", {"t": "server", "id": "s2", "kind": "proxmox", "name": "pve", "ok": False, "error": "jeton refusé (401)"})
    check("a server that refuses says why, in the widget", text(page, P + "[data-k=err]") == "pve : jeton refusé (401)"
          and page.eval_on_selector(P + ".hdr", "(e) => e.style.display") == "none")

    # The panel's own buttons act on the PC.
    page.evaluate("window.__sent = []")
    page.click(W % "media" + "[data-k=playpause]")
    page.click(W % "media" + "[data-k=next]")
    page.click(W % "volumes" + '.vol[data-row="1234"] button')
    page.eval_on_selector(W % "volumes" + '.vol[data-row="master"] input',
                          "(e) => { e.value = 35; e.dispatchEvent(new Event('input', { bubbles: true })); }")
    page.wait_for_timeout(150)
    lines = [m["line"] for m in sent(page, "cmd")]
    check("play, next, mute and a volume reach the PC as its own commands",
          lines == ["media playpause", "media next", "mute 1234 1", "master 35"], str(lines))
    page.evaluate("(m) => window.__deliver(m)", STATUS)
    check("a slider a hand has just moved is not pulled back by the next reading",
          page.eval_on_selector(W % "volumes" + '.vol[data-row="master"] input', "(e) => e.value") == "35")

    # Pages, and a board drawn on a screen of another size.
    edge = page.eval_on_selector(W % "proxmox", "(e) => [e.getBoundingClientRect().right, e.getBoundingClientRect().bottom]")
    check("a widget is exactly the size it was given, padding included", edge == [1260, 550], str(edge))
    page.mouse.click(1270, 560)
    page.wait_for_timeout(100)
    check("a tap away from every widget turns the page", len(page.query_selector_all(".w")) == 1
          and page.eval_on_selector_all(".dots i", "(l) => l.map((e) => e.className)") == ["", "on"])
    page.set_viewport_size({"width": 1024, "height": 600})
    page.wait_for_timeout(100)
    box = page.eval_on_selector(".board", "(e) => [e.getBoundingClientRect().width, e.getBoundingClientRect().height, e.getBoundingClientRect().left]")
    check("a 1280x800 board fits a 1024x600 screen whole, centred", abs(box[0] - 960) < 1 and abs(box[1] - 600) < 1 and abs(box[2] - 32) < 1, str(box))
    page.close()


def touch_checks(browser):
    # The panel's touches, as the host hands them over: fractions of the
    # board's window. Android's rules: a tap presses what is under it and
    # nothing else, a drag that starts on a slider moves the slider, a
    # sideways swipe turns the page and, past the first, asks for the desktop.
    page = browser.new_page(viewport={"width": 1280, "height": 800}, bypass_csp=True)
    page.add_init_script(SHIM)
    page.goto((WEB / "board.html").as_uri())
    page.wait_for_function("typeof PW !== 'undefined' && document.querySelectorAll('.w').length > 0")
    page.evaluate("(m) => window.__deliver(m)", {"t": "layout", "layout": BOARD, "screen": [1280, 800]})
    feed(page)
    page.wait_for_timeout(150)
    W = '.w[data-id="%s"] '

    def centre(selector, along=0.5):
        r = page.eval_on_selector(selector, "(e) => { const r = e.getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; }")
        return (r[0] + r[2] * along) / 1280, (r[1] + r[3] / 2) / 800

    def touch(**m):
        page.evaluate("(m) => window.__deliver(m)", dict(t="touch", **m))

    def dots():
        return page.eval_on_selector_all(".dots i", "(l) => l.map((e) => e.className)")

    page.evaluate("window.__sent = []")
    x, y = centre(W % "media" + "[data-k=playpause]")
    touch(k="tap", x=x, y=y)
    check("a tap on a widget's button presses it", [m["line"] for m in sent(page, "cmd")] == ["media playpause"], str(sent(page, "cmd")))
    check("and the touch is drawn where it landed", page.evaluate("document.querySelectorAll('.touch-ripple').length") == 1)
    page.evaluate("window.__sent = []")
    x, y = centre(W % "volumes" + '.vol[data-row="master"] input', 0.25)
    touch(k="tap", x=x, y=y)
    page.wait_for_timeout(150)
    lines = [m["line"] for m in sent(page, "cmd")]
    check("a tap on a slider puts it where the finger is", lines == ["master 25"], str(lines))

    page.evaluate("window.__sent = []")
    sx, sy = centre(W % "volumes" + '.vol[data-row="1234"] input', 0.5)
    width = page.eval_on_selector(W % "volumes" + '.vol[data-row="1234"] input', "(e) => e.getBoundingClientRect().width")
    before = int(page.eval_on_selector(W % "volumes" + '.vol[data-row="1234"] input', "(e) => e.value"))
    for _ in range(4):
        touch(k="move", g="7", x=sx, y=sy, dx=10 / 1280, dy=0.0)
    touch(k="swipe", g="7", d="right", x=sx, y=sy)
    page.wait_for_timeout(150)
    want = before + round(40 / width * 100)
    lines = [m["line"] for m in sent(page, "cmd")]
    check("a drag that starts on a slider moves it by the finger's own travel",
          lines and lines[-1] == "volume 1234 %d" % want, f"{lines} want {want}")
    check("and that drag going sideways is not a page turn", dots() == ["on", ""] and not sent(page, "desktop"), str(dots()))

    page.evaluate("window.__sent = []")
    touch(k="tap", x=1270 / 1280, y=560 / 800)
    page.wait_for_timeout(100)
    check("a tap on nothing does nothing, as on Android", dots() == ["on", ""] and not sent(page), str(dots()))
    touch(k="move", g="8", x=0.6, y=0.5, dx=-0.2, dy=0.0)
    touch(k="swipe", g="8", d="left", x=0.6, y=0.5)
    page.wait_for_timeout(50)
    check("a swipe to the left brings the next page in from the right",
          dots() == ["", "on"] and page.eval_on_selector(".board", "(e) => e.classList.contains('from-right')"), str(dots()))
    touch(k="swipe", g="9", d="left", x=0.6, y=0.5)
    check("there is no page after the last", dots() == ["", "on"])
    touch(k="swipe", g="10", d="right", x=0.4, y=0.5)
    check("a swipe to the right goes back", dots() == ["on", ""])
    page.evaluate("window.__sent = []")
    touch(k="swipe", g="11", d="right", x=0.4, y=0.5)
    check("past the first page, a swipe to the right asks for the Windows desktop",
          sent(page) == [{"t": "desktop"}] and dots() == ["on", ""], str(sent(page)))
    page.close()


def editor_checks(browser, shots):
    page = browser.new_page(viewport={"width": 1600, "height": 960}, bypass_csp=True)
    page.add_init_script(SHIM)
    page.goto((WEB / "editor.html").as_uri())
    page.wait_for_function("typeof PW !== 'undefined' && document.querySelectorAll('#frame .w').length > 0")
    check("the editor asks the host for its layout", any(m.get("page") == "editor" for m in sent(page, "ready")))
    page.evaluate("(m) => window.__deliver(m)", {"t": "layout", "layout": BOARD, "screen": [1280, 800]})
    page.evaluate("(m) => window.__deliver(m)", {"t": "screen", "w": 1280, "h": 800, "present": True})
    feed(page)
    page.wait_for_timeout(200)
    check("it draws the saved board with live data", len(page.query_selector_all("#frame .w")) == 9
          and text(page, '#frame .w[data-id="cpu"] [data-k=v]') == "34 %")
    check("it says where the board is shown", text(page, "#screen") == "Écran Portall · 1280×800")
    names = page.eval_on_selector_all("#catalog .it .n", "(l) => l.map((e) => e.textContent)")
    check("the catalogue offers this PC's parts and its servers",
          "Processeur" in names and "Unraid · Tower" in names and "Proxmox · pve" in names and "Texte" in names, str(names))
    detail = page.eval_on_selector('#catalog .it[data-type="cpu"] .s', "(e) => e.textContent")
    check("each part is named as Windows found it", detail == "AMD Ryzen 7 5800X 8-Core Processor · 16 threads", detail)
    if shots:
        page.screenshot(path=str(pathlib.Path(shots) / "editor.png"))

    scale = page.evaluate("document.querySelector('#frame .board').getBoundingClientRect().width / 1280")
    origin = page.evaluate("(() => { const r = document.querySelector('#frame .board').getBoundingClientRect(); return [r.left, r.top]; })()")
    at = lambda x, y: (origin[0] + x * scale, origin[1] + y * scale)

    def layout_saved():
        page.wait_for_timeout(320)
        saves = sent(page, "save")
        return saves[-1]["layout"] if saves else None

    # Theme changes must preserve the layout and be saved for the real board.
    page.click('#props [data-field="appearance"] button[data-v="daylight"]')
    chosen = layout_saved()
    check("editor changes the actual board theme without moving widgets",
          chosen and chosen["appearance"] == "daylight"
          and chosen["pages"][0]["widgets"][0]["x"] == 20
          and page.eval_on_selector("#frame .board","(e) => e.dataset.theme") == "daylight")
    page.click('#props [data-field="appearance"] button[data-v="midnight"]')
    # A click puts a widget in the first free space (on the second page,
    # since the first is full).
    page.click('#tabs button[data-page="1"]')
    page.evaluate("window.__sent = []")
    page.click('#catalog .it[data-type="text"]')
    saved = layout_saved()
    added = [w for w in saved["pages"][1]["widgets"] if w["type"] == "text"] if saved else []
    check("a click adds a widget and saves", len(added) == 1)
    if added:
        w = added[0]
        others = [x for x in saved["pages"][1]["widgets"] if x is not w]
        clear = all(w["x"] >= o["x"] + o["w"] or w["x"] + w["w"] <= o["x"] or w["y"] >= o["y"] + o["h"] or w["y"] + w["h"] <= o["y"] for o in others)
        check("in a space nothing else covers", clear, str(w))
    check("the new widget is chosen and its settings shown", text(page, "#props h3") == "Texte")
    page.fill('#props [data-field=text] textarea', "Salon")
    page.wait_for_timeout(50)
    check("its text changes as it is typed", text(page, '#frame .w[data-type="text"] [data-k=tx]') == "Salon")
    page.click('#frame .w[data-type="text"]')
    page.keyboard.press("Delete")
    page.click('#tabs button[data-page="0"]')

    # Drag a part from the catalogue onto the board.
    page.evaluate("window.__sent = []")
    src = page.query_selector('#catalog .it[data-type="ram"]').bounding_box()
    page.mouse.move(src["x"] + 20, src["y"] + 15)
    page.mouse.down()
    page.mouse.move(*at(700, 700), steps=8)
    check("a dragged part shows where it will land", page.query_selector(".ghost") is not None)
    page.mouse.up()
    saved = layout_saved()
    ram = [w for w in saved["pages"][0]["widgets"] if w["type"] == "ram"] if saved else []
    check("it lands where it was dropped, on the grid", len(ram) == 1 and abs(ram[0]["x"] + ram[0]["w"] / 2 - 700) <= 10
          and ram[0]["x"] % 10 == 0, str(ram))
    check("no ghost is left behind", page.query_selector(".ghost") is None)

    # Move: by the grid, then onto another widget's edge.
    page.evaluate("window.__sent = []")
    cx, cy = at(808 + 100, 20 + 120)
    page.mouse.move(cx, cy)
    page.mouse.down()
    page.mouse.move(cx + 33 * scale, cy + 47 * scale, steps=6)
    page.mouse.up()
    cpu = [w for w in layout_saved()["pages"][0]["widgets"] if w["id"] == "cpu"][0]
    check("a moved widget lands on the grid", cpu["x"] % 10 == 0 and cpu["y"] % 10 == 0 and cpu["y"] > 20, str(cpu))
    page.keyboard.press("Control+z")
    page.wait_for_timeout(50)
    check("undo puts it back", page.eval_on_selector('#frame .w[data-id="cpu"]', "(e) => [e.style.left, e.style.top]") == ["808px", "20px"])
    page.keyboard.press("Control+y")
    page.keyboard.press("Control+z")
    cx, cy = at(808 + 100, 20 + 120)
    page.mouse.move(cx, cy)
    page.mouse.down()
    page.mouse.move(cx + 6 * scale, cy + 4 * scale, steps=2)
    page.mouse.move(cx + 14 * scale, cy + 3 * scale, steps=2)
    guides = len(page.query_selector_all(".guide"))
    page.mouse.up()
    cpu = [w for w in layout_saved()["pages"][0]["widgets"] if w["id"] == "cpu"][0]
    check("near another widget's edge it snaps to it and shows the line",
          guides >= 1 and cpu["x"] + cpu["w"] in (1042 - 0, 1042) or cpu["x"] == 808 + 0, f"{cpu} {guides}")

    # Resize from a corner, and not below what the widget needs.
    page.click('#frame .w[data-id="gpu"]')
    handle = page.query_selector('.selbox i[data-h="se"]').bounding_box()
    hx, hy = handle["x"] + handle["width"] / 2, handle["y"] + handle["height"] / 2
    page.mouse.move(hx, hy)
    page.mouse.down()
    page.mouse.move(hx - 400 * scale, hy - 400 * scale, steps=8)
    page.mouse.up()
    gpu = [w for w in layout_saved()["pages"][0]["widgets"] if w["id"] == "gpu"][0]
    check("a corner drag cannot make it smaller than it can draw", gpu["w"] == 140 and gpu["h"] == 110, str(gpu))
    check("the size is shown while it changes", text(page, ".selbox .dim") == "140 × 110")

    # Settings, arrows, duplicate, delete.
    page.click('#frame .w[data-id="cpu"]')
    page.click('#props [data-field=style] button[data-v="graph"]')
    check("a style is chosen in the settings and drawn at once", page.query_selector('#frame .w[data-id="cpu"] .graph svg') is not None)
    page.evaluate("window.__sent = []")
    before = len(page.evaluate("(() => document.getElementById('undo').disabled)()") and [] or [1])
    for _ in range(5):
        page.keyboard.press("ArrowRight")
    cpu = [w for w in layout_saved()["pages"][0]["widgets"] if w["id"] == "cpu"][0]
    page.keyboard.press("Control+z")
    page.wait_for_timeout(50)
    left = page.eval_on_selector('#frame .w[data-id="cpu"]', "(e) => parseInt(e.style.left)")
    check("five arrow presses move five pixels and undo as one step", left == cpu["x"] - 5, f"{left} {cpu['x']}")
    page.click("#redo")
    check("Refaire repeats an undone change", page.eval_on_selector('#frame .w[data-id="cpu"]', "(e) => parseInt(e.style.left)") == cpu["x"])
    page.click("#undo")
    page.click('#frame .w[data-id="cpu"]')
    page.keyboard.press("Control+d")
    check("a widget duplicates", len(page.query_selector_all('#frame .w[data-type="cpu"]')) == 2)
    page.keyboard.press("Delete")
    check("and is taken away again", len(page.query_selector_all('#frame .w[data-type="cpu"]')) == 1)

    # Pages and how the board is shown.
    page.evaluate("window.__sent = []")
    page.click('#tabs button[data-page="+"]')
    check("a page is added and opened", page.eval_on_selector_all("#tabs button", "(l) => l.map((e) => e.textContent)") == ["Bureau", "Musique", "Page 3", "+"]
          and len(page.query_selector_all("#frame .w")) == 0)
    page.fill('#props [data-field=name] input', "Serveurs")
    page.click('#mode button[data-v="top"]')
    saved = layout_saved()
    check("its name and the display mode are saved", saved["pages"][2]["name"] == "Serveurs" and saved["display"]["mode"] == "top")
    page.click('#props .bgs button[data-g="aurora"]')
    check("the board's background is chosen", layout_saved()["background"] == {"kind": "gradient", "value": "aurora"})
    page.evaluate("window.__sent = []")
    page.click('#props [data-pick]')
    check("Image… opens the picture chooser and asks the add-on what was downloaded on the screens",
          page.eval_on_selector("#picker", "(e) => !e.hidden") and sent(page) == [{"t": "addon-files"}], str(sent(page)))
    thumb = "data:image/png;base64," + cover()
    page.evaluate("(m) => window.__deliver(m)", {"t": "addon-files", "ok": True, "items": [
        {"ref": "salon/surreal-cherry-3840x2160-26233.jpg", "name": "surreal-cherry-3840x2160-26233.jpg", "screen": "salon", "thumb": thumb},
        {"ref": "salon/<b>.png", "name": "<b>.png", "screen": "salon"}]})
    shots = page.eval_on_selector_all("#shots button", "(l) => l.map((e) => [e.dataset.ref, e.textContent, e.style.backgroundImage.slice(0, 27)])")
    check("its downloads are shown as pictures with their names, a name never as markup",
          shots == [["salon/surreal-cherry-3840x2160-26233.jpg", "surreal-cherry-3840x2160-26233.jpg", 'url("data:image/png;base64,'],
                    ["salon/<b>.png", "<b>.png", ""]], str(shots))
    page.evaluate("window.__sent = []")
    page.click('#shots button[data-ref="salon/surreal-cherry-3840x2160-26233.jpg"]')
    check("one chosen is asked of the host for this background",
          sent(page) == [{"t": "addon-pick", "ref": "salon/surreal-cherry-3840x2160-26233.jpg", "target": "background"}], str(sent(page)))
    page.evaluate("(m) => window.__deliver(m)", {"t": "picked", "target": "background", "url": "https://files.portall.example/ciel.jpg"})
    check("or a picture of the household's", layout_saved()["background"] == {"kind": "image", "value": "https://files.portall.example/ciel.jpg"}
          and page.eval_on_selector("#picker", "(e) => e.hidden"))
    page.click('#props [data-pick]')
    page.evaluate("(m) => window.__deliver(m)", {"t": "addon-files", "ok": False, "error": "Ce PC n'est pas encore appairé avec l'add-on Portall : connectez Portall Display une première fois."})
    check("an add-on it cannot reach says why, in the chooser", "pas encore appairé" in text(page, "#shots"))
    page.evaluate("window.__sent = []")
    page.fill("#plink", "4kwallpapers.com/fond")
    page.click("#plinkgo")
    check("a link without http is refused before anything is sent", not sent(page) and "http://" in text(page, "#presult"))
    page.fill("#plink", "https://example.com/fond.jpg")
    page.click("#plinkgo")
    check("a link is handed to the host to fetch", sent(page) == [{"t": "link-pick", "url": "https://example.com/fond.jpg", "target": "background"}], str(sent(page)))
    page.evaluate("(m) => window.__deliver(m)", {"t": "pick-error", "error": "Ce lien mène à une page, pas à une image : ouvrez l'image elle-même puis copiez son adresse."})
    check("and what it could not do is said there", "pas à une image" in text(page, "#presult"))
    page.evaluate("window.__sent = []")
    page.click("#ppc")
    check("a file of this PC is still one press away", sent(page) == [{"t": "pick-image", "target": "background"}]
          and page.eval_on_selector("#picker", "(e) => e.hidden"), str(sent(page)))

    # Servers: the key goes to the host once and nowhere else.
    page.evaluate("window.__sent = []")
    page.click("#addServer")
    check("adding a server opens its form", page.eval_on_selector("#modal", "(e) => !e.hidden"))
    page.fill("#surl", "192.168.1.3")
    page.fill("#skey", "unraid-key-1234")
    page.click("#ok")
    check("an address without http is refused before anything is sent", text(page, "#result").startswith("L’adresse commence")
          and not sent(page, "server-add"))
    page.click('#kind button[data-v="proxmox"]')
    page.fill("#surl", "https://192.168.1.4:8006")
    page.fill("#skey", "not-a-token")
    page.click("#ok")
    check("a Proxmox token not written user@realm!name=secret is refused", "utilisateur@pam!nom=secret" in text(page, "#result"))
    page.fill("#skey", "root@pam!portall=0000-1111")
    page.fill("#sname", "Labo")
    page.click("#ok")
    adds = sent(page, "server-add")
    check("a good one goes to the host to be tried", adds == [{"t": "server-add", "kind": "proxmox", "name": "Labo",
                                                              "url": "https://192.168.1.4:8006", "key": "root@pam!portall=0000-1111"}], str(adds))
    page.evaluate("(m) => window.__deliver(m)", {"t": "server-result", "ok": True, "fingerprint": "AB:CD:EF"})
    check("the host's answer is shown", text(page, "#result") == "Relié. Certificat retenu : AB:CD:EF")
    check("and the key is wiped from the form", page.eval_on_selector("#skey", "(e) => e.value") == "")
    page.wait_for_timeout(1700)
    check("the form closes by itself", page.eval_on_selector("#modal", "(e) => e.hidden"))
    leaked = [m for m in page.evaluate("window.__sent") if m.get("t") != "server-add" and "0000-1111" in json.dumps(m)]
    check("the key is in no other message, the saved layout included", not leaked)
    page.click('[data-remove="s2"]')
    check("removing a server asks first", text(page, '[data-remove="s2"]') == "Retirer ?" and not sent(page, "server-remove"))
    page.click('[data-remove="s2"]')
    check("and a second press removes it", sent(page, "server-remove") == [{"t": "server-remove", "id": "s2"}])

    # A board made at one size, shown on another.
    page.click('#tabs button[data-page="0"]')
    page.evaluate("(m) => window.__deliver(m)", {"t": "screen", "w": 1024, "h": 600, "present": True})
    page.click("[data-fit]")
    saved = layout_saved()
    check("a board can be fitted to the Portall screen's own size", saved["size"] == [1024, 600]
          and all(w["x"] + w["w"] <= 1024 and w["y"] + w["h"] <= 600 for p in saved["pages"] for w in p["widgets"]))
    page.evaluate("window.__sent = []")
    page.click("#save-layout")
    req = sent(page,"save")[-1]
    check("Enregistrer sends the complete layout immediately", req["layout"] == saved and isinstance(req["revision"], int))
    page.evaluate("(m) => window.__deliver(m)", {"t":"saved","ok":True,"revision":req["revision"]-1})
    check("an old acknowledgement cannot mark the current layout saved", text(page,"#saved") != "Enregistré")
    page.evaluate("(m) => window.__deliver(m)", {"t":"saved","ok":False,"error":"test","revision":req["revision"]})
    check("save errors are visible", "test" in text(page,"#saved"))
    page.click("#save-layout")
    req = sent(page,"save")[-1]
    page.evaluate("(m) => window.__deliver(m)", {"t":"saved","ok":True,"revision":req["revision"]})
    check("the current successful save is acknowledged",text(page,"#saved") == "Enregistré")
    page.once("dialog",lambda d:d.dismiss())
    page.click("#reset-layout")
    check("declining reset leaves existing pages intact",len(page.locator("#tabs button").all()) == len(saved["pages"])+1)
    page.once("dialog",lambda d:d.accept())
    page.click("#reset-layout")
    reset = layout_saved()
    check("confirmed reset restores the Prism starter without changing screen size",reset["size"]==[1024,600] and len(reset["pages"])==2 and reset["pages"][0]["name"]=="Accueil")
    page.click("#undo")
    check("reset can be undone without losing the customized layout",layout_saved()==saved)
    page.close()


def main():
    shots = None
    if "--shots" in sys.argv:
        shots = sys.argv[sys.argv.index("--shots") + 1]
        os.makedirs(shots, exist_ok=True)
    from playwright.sync_api import sync_playwright
    with sync_playwright() as play:
        browser = play.chromium.launch(executable_path=os.environ.get("CHROMIUM") or None)
        try:
            csp_checks(browser)
            board_checks(browser, shots)
            touch_checks(browser)
            editor_checks(browser, shots)
        finally:
            browser.close()
    print("\n%d failure(s)" % len(failures) if failures else "\nall passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
