# SPDX-License-Identifier: MIT
# Copyright (c) 2024-2026 youkorr
# Part of Portall: https://github.com/youkorr/esphome_esp-video
"""The PC page: what the paired Windows PC is playing, its volumes, its load.

The Windows client sends a status about once a second over a TLS connection of
its own, port 7253, authenticated with the same saved key as the picture and
the sound. The add-on answers every message with the commands pressed on the
panel since the last one, so a button reaches the PC within the client's
200 ms rhythm. Nothing here starts anything on the PC: the commands are a
fixed vocabulary the Windows helper checks again on its side.

The page itself is served by the launcher at /pc, beside /secondary-display,
and asks /pc/state.json, which is held open until something changes.
"""
import base64
import hmac
import json
import re
import socket
import struct
import threading
import time

PORT = 7253
MAGIC = b"PS01R"
PAGE_PATH = "/pc"
STATE_PATH = "/pc/state.json"
COVER_PATH = "/pc/cover"
ACT_PATH = "/pc/act"
MAX_MESSAGE = 1024 * 1024      # a status is a few kB; a cover is the large one
MAX_COVER = 512 * 1024
SILENT_S = 4.0                 # no message for this long: the PC is gone
HOLD_S = 20.0                  # how long /pc/state.json waits for a change
MAX_APPS = 12
MAX_TOP = 3
MEDIA_ACTIONS = ("playpause", "next", "previous")


class SessionGate:
    """The PC page follows the authenticated PD04 session, viewed or not.

    Unlike the sound, which stops when the desktop page is left, the PC page is
    for exactly the time the desktop is NOT shown: only an open session counts.
    """
    def __init__(self):
        self.lock = threading.Lock()
        self.ticket = None

    def begin(self):
        with self.lock:
            self.ticket = object()
            return self.ticket

    def end(self, ticket):
        with self.lock:
            if self.ticket is ticket:
                self.ticket = None

    def current(self):
        with self.lock:
            return self.ticket

    def allowed(self, ticket):
        return ticket is not None and self.current() is ticket


def _text(value, limit=160):
    if not isinstance(value, str):
        return None
    value = "".join(c for c in value if c >= " " or c == "\t").strip()
    return value[:limit] or None


def _number(value, low, high):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if value != value:            # NaN
        return None
    return max(low, min(high, float(value)))


def _pair(value, high):
    """[used, total] in bytes, or None."""
    if not isinstance(value, list) or len(value) != 2:
        return None
    total = _number(value[1], 0, high)
    used = _number(value[0], 0, high)
    if not total or used is None:
        return None
    return [min(used, total), total]


def clean_status(raw):
    """Keep only the fields the page draws, each of the type it expects."""
    out = {"host": _text(raw.get("host"), 64)}
    out["cpu"] = _number(raw.get("cpu"), 0, 100)
    out["gpu"] = _number(raw.get("gpu"), 0, 100)
    out["ram"] = _pair(raw.get("ram"), 1 << 50)
    out["vram"] = _pair(raw.get("vram"), 1 << 50)
    disk = raw.get("disk")
    out["disk"] = None
    if isinstance(disk, list) and len(disk) == 3:
        pair = _pair(disk[:2], 1 << 60)
        if pair:
            out["disk"] = pair + [_text(disk[2], 8) or ""]
    net = raw.get("net")
    out["net"] = None
    if isinstance(net, list) and len(net) == 2:
        down, up = _number(net[0], 0, 1 << 40), _number(net[1], 0, 1 << 40)
        if down is not None and up is not None:
            out["net"] = [down, up]
    top = []
    for item in raw.get("top") or []:
        if not isinstance(item, dict) or len(top) >= MAX_TOP:
            continue
        name = _text(item.get("name"), 64)
        cpu = _number(item.get("cpu"), 0, 100)
        if name and cpu is not None:
            top.append({"name": name, "cpu": cpu,
                        "mem": _number(item.get("mem"), 0, 1 << 50) or 0})
    out["top"] = top
    master = raw.get("master")
    out["master"] = None
    if isinstance(master, dict):
        level = _number(master.get("vol"), 0, 1)
        if level is not None:
            out["master"] = {"vol": level, "mute": master.get("mute") is True}
    apps = []
    seen = set()
    for item in raw.get("apps") or []:
        if not isinstance(item, dict) or len(apps) >= MAX_APPS:
            continue
        pid = item.get("pid")
        level = _number(item.get("vol"), 0, 1)
        name = _text(item.get("name"), 48)
        if (isinstance(pid, bool) or not isinstance(pid, int) or not 0 < pid < 1 << 31
                or pid in seen or level is None or not name):
            continue
        seen.add(pid)
        apps.append({"pid": pid, "name": name, "vol": level,
                     "mute": item.get("mute") is True,
                     "playing": item.get("playing") is True})
    out["apps"] = apps
    media = raw.get("media")
    out["media"] = None
    if isinstance(media, dict) and (_text(media.get("title")) or _text(media.get("app"))):
        status = media.get("status")
        can = media.get("can") if isinstance(media.get("can"), dict) else {}
        out["media"] = {
            "title": _text(media.get("title")) or "",
            "artist": _text(media.get("artist")) or "",
            "app": _text(media.get("app"), 48) or "",
            "status": status if status in ("playing", "paused", "stopped") else "stopped",
            "pos": _number(media.get("pos"), 0, 1e7),
            "end": _number(media.get("end"), 0, 1e7),
            "cover": int(media["cover"]) if isinstance(media.get("cover"), int)
            and not isinstance(media.get("cover"), bool) and 0 <= media["cover"] < 1 << 31 else 0,
            "can": {k: can.get(k) is True for k in ("play", "next", "previous")},
        }
    return out


def cover_type(data):
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    return None


class State:
    """What the page shows, and what it asked the PC to do."""
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.lock = threading.Condition()
        self.version = 1
        self.status = None
        self.seen = 0.0
        self.attached = False
        self.cover = None          # (id, content type, bytes)
        self.commands = []

    def _changed(self):
        self.version += 1
        self.lock.notify_all()

    def attach(self):
        with self.lock:
            self.attached = True
            self.seen = self.clock()
            self.commands = []
            self._changed()

    def detach(self):
        with self.lock:
            self.attached = False
            self.status = None
            self.commands = []
            self._changed()

    def receive(self, payload):
        """One message from the PC: a status, a cover, or nothing (keepalive)."""
        with self.lock:
            self.seen = self.clock()
        if not payload:
            return
        try:
            message = json.loads(payload.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise ValueError("PC message is not JSON")
        if not isinstance(message, dict):
            raise ValueError("PC message is not an object")
        if message.get("t") == "status":
            status = clean_status(message)
            with self.lock:
                if status != self.status:
                    self.status = status
                    self._changed()
        elif message.get("t") == "cover":
            ident = message.get("id")
            try:
                data = base64.b64decode(str(message.get("data") or ""), validate=True)
            except ValueError:
                data = b""
            kind = cover_type(data)
            if (isinstance(ident, int) and not isinstance(ident, bool) and 0 < ident < 1 << 31
                    and kind and len(data) <= MAX_COVER):
                with self.lock:
                    self.cover = (ident, kind, data)
                    self._changed()

    def connected(self):
        with self.lock:
            return self.attached and self.clock() - self.seen < SILENT_S

    def snapshot(self):
        with self.lock:
            live = self.attached and self.clock() - self.seen < SILENT_S
            return {"v": self.version, "connected": live,
                    "pc": self.status if live else None,
                    "cover": self.cover[0] if self.cover and live else 0}

    def wait(self, after, timeout=HOLD_S):
        """Hold a page's question until the version moves past `after`."""
        deadline = self.clock() + timeout
        with self.lock:
            while self.version == after:
                remaining = deadline - self.clock()
                if remaining <= 0:
                    break
                # A PC that went silent must reach the page even if nothing
                # else moves, so wake at least once a second to look.
                self.lock.wait(min(remaining, 1.0))
                if self.attached and self.clock() - self.seen >= SILENT_S:
                    self.attached = False
                    self.status = None
                    self._changed()
        return self.snapshot()

    def get_cover(self, ident):
        with self.lock:
            if self.cover and self.cover[0] == ident:
                return self.cover[1], self.cover[2]
        return None

    def ask(self, line):
        """Queue one command for the PC; refused while no PC is there."""
        with self.lock:
            if not (self.attached and self.clock() - self.seen < SILENT_S):
                return False
            # A volume dragged quickly sends many: only the last per target
            # matters, so a newer one replaces the one still waiting.
            key = line.rsplit(" ", 1)[0] if line.startswith(("volume ", "mute ", "master")) else None
            if key is not None:
                self.commands = [c for c in self.commands if c.rsplit(" ", 1)[0] != key]
            self.commands.append(line)
            del self.commands[:-32]
            return True

    def take_commands(self):
        with self.lock:
            out, self.commands = self.commands, []
        return "".join(c + "\n" for c in out).encode("ascii")


def command_from(payload):
    """A page's request, as the one line the Windows helper understands."""
    if not isinstance(payload, dict):
        return None
    what = payload.get("do")
    if what == "media" and payload.get("what") in MEDIA_ACTIONS:
        return "media " + payload["what"]
    level = payload.get("level")
    level_ok = isinstance(level, int) and not isinstance(level, bool) and 0 <= level <= 100
    mute = payload.get("mute")
    pid = payload.get("pid")
    pid_ok = isinstance(pid, int) and not isinstance(pid, bool) and 0 < pid < 1 << 31
    if what == "volume" and pid_ok and level_ok:
        return f"volume {pid} {level}"
    if what == "mute" and pid_ok and isinstance(mute, bool):
        return f"mute {pid} {int(mute)}"
    if what == "master" and level_ok:
        return f"master {level}"
    if what == "mastermute" and isinstance(mute, bool):
        return f"mastermute {int(mute)}"
    return None


def serve_client(conn, credential_file, gate, state, exact):
    request = exact(conn, len(MAGIC) + 32, 3)
    try:
        stored = credential_file.read_bytes()
    except OSError:
        stored = b""
    ticket = gate.current()
    if (request[:len(MAGIC)] != MAGIC or len(stored) != 32
            or not hmac.compare_digest(stored, request[len(MAGIC):]) or ticket is None):
        conn.sendall(b"\x00")
        return False
    conn.sendall(b"\x01")
    state.attach()
    try:
        while gate.allowed(ticket):
            size = struct.unpack("!I", exact(conn, 4, 5))[0]
            if size > MAX_MESSAGE:
                raise ValueError("PC message too large")
            state.receive(exact(conn, size, 10) if size else b"")
            reply = state.take_commands()
            conn.sendall(struct.pack("!I", len(reply)) + reply)
        return True
    finally:
        state.detach()


def start(address, context, credential_file, gate, state, exact, lan_ipv4, stop, log):
    """Separate listener; a PC page that fails never stops the picture."""
    def serve():
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
                server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                server.bind((address, PORT))
                server.listen(1)
                server.settimeout(0.5)
                log(f"Portall PC: {address}:{PORT}")
                said = set()
                while not stop.is_set():
                    try:
                        raw, peer = server.accept()
                    except socket.timeout:
                        continue
                    with raw:
                        if not lan_ipv4(peer[0]):
                            continue
                        try:
                            raw.settimeout(3)
                            with context.wrap_socket(raw, server_side=True) as conn:
                                serve_client(conn, credential_file, gate, state, exact)
                        except EOFError:
                            pass           # the PC closed its link: the ordinary end
                        except (OSError, ValueError) as error:
                            text = f"{type(error).__name__}: {error}"
                            if text not in said and len(said) < 8:
                                said.add(text)
                                log(f"Portall PC: {text}")
        except OSError as error:
            log(f"Portall PC unavailable: {error}")
    threading.Thread(target=serve, name="portall-pc", daemon=True).start()


# --------------------------------------------------------------------------
# The page, served by the launcher on its own loopback origin.

def _checked(handler):
    expected = f"127.0.0.1:{handler.server.server_address[1]}"
    return (handler.headers.get("Host") == expected
            and handler.headers.get("Origin") in (None, "http://" + expected)
            and handler.headers.get("Sec-Fetch-Site") in (None, "same-origin", "none")), expected


def handle(handler, state, post=False):
    """Answer /pc and its three helpers; False for any other address."""
    from urllib.parse import parse_qs, urlsplit
    path = urlsplit(handler.path)
    if path.path not in (PAGE_PATH, STATE_PATH, COVER_PATH, ACT_PATH):
        return False
    if state is None:
        handler.send_error(404)
        return True
    ok, expected = _checked(handler)
    if not ok:
        handler.send_error(403)
        return True
    if post:
        if (path.path != ACT_PATH or path.query
                or handler.headers.get("Origin") != "http://" + expected
                or handler.headers.get_content_type() != "application/json"
                or handler.headers.get("Transfer-Encoding")
                or len(handler.headers.get_all("Content-Length", [])) != 1):
            handler.send_error(403)
            return True
        try:
            size = int(handler.headers.get("Content-Length", "0"))
            if not 0 < size <= 256:
                raise ValueError
            handler.connection.settimeout(2)
            line = command_from(json.loads(handler.rfile.read(size)))
            if line is None:
                raise ValueError
        except (OSError, ValueError):
            handler.send_error(400)
            return True
        handler.send_response(204 if state.ask(line) else 409)
        handler.end_headers()
        return True
    if path.path == PAGE_PATH:
        handler._reply(PAGE.encode("utf-8"), "text/html; charset=utf-8", {
            "Content-Security-Policy": "default-src 'none'; script-src 'unsafe-inline'; "
            "style-src 'unsafe-inline'; img-src 'self'; connect-src 'self'; "
            "frame-ancestors 'none'; base-uri 'none'",
            "X-Content-Type-Options": "nosniff"})
        return True
    query = parse_qs(path.query)
    if path.path == COVER_PATH:
        try:
            found = state.get_cover(int((query.get("id") or ["0"])[0]))
        except ValueError:
            found = None
        if found is None:
            handler.send_error(404)
        else:
            handler._reply(found[1], found[0], {"X-Content-Type-Options": "nosniff"})
        return True
    try:
        after = int((query.get("v") or ["0"])[0])
    except ValueError:
        after = 0
    data = state.wait(after) if after else state.snapshot()
    handler._reply(json.dumps(data).encode(), "application/json")
    return True


PAGE = r"""<!doctype html>
<html lang="fr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>PC</title>
<style>
:root{--ground:#080c1a;--card:#10192c;--card2:#142038;--edge:#22314f;--ink:#edf3ff;
 --faint:#8f9bb3;--accent:#38bdf8;--accent2:#a78bfa;--good:#34d399;--hot:#fb7185}
*{box-sizing:border-box}
html,body{margin:0;height:100%;overflow:hidden;overscroll-behavior:none}
body{background:var(--ground);color:var(--ink);font-family:Inter,"Noto Sans","DejaVu Sans",sans-serif;
 font-variant-numeric:tabular-nums;-webkit-user-select:none;user-select:none;position:relative}
body::before{content:"";position:fixed;inset:0;pointer-events:none;
 background:radial-gradient(70vw 50vh at 18% -10%,rgba(56,189,248,.16),transparent 70%),
 radial-gradient(55vw 45vh at 100% 110%,rgba(167,139,250,.14),transparent 70%)}
.page{position:relative;display:grid;height:100%;padding:clamp(10px,2.2vh,18px) clamp(12px,1.8vw,22px);
 grid-template-rows:auto 1fr;gap:clamp(8px,1.8vh,14px)}
.top{display:flex;align-items:center;gap:14px;min-width:0}
.pc{display:flex;align-items:center;gap:10px;font-weight:600;font-size:clamp(15px,2.2vh,18px);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.dot{width:10px;height:10px;border-radius:50%;background:var(--hot);flex:none}
.dot.on{background:var(--good);box-shadow:0 0 0 4px rgba(52,211,153,.18)}
.tabs{margin:0 auto;display:flex;gap:6px;padding:4px;background:var(--card);border:1px solid var(--edge);border-radius:999px;flex:none}
.tabs a{padding:clamp(6px,1vh,8px) clamp(12px,1.6vw,20px);border-radius:999px;font-size:clamp(13px,1.9vh,15px);color:var(--faint);text-decoration:none}
.tabs .on{background:var(--accent);color:#04121c;font-weight:600}
.clock{text-align:right;line-height:1.1;flex:none}
.clock b{font-size:clamp(20px,3.3vh,28px);font-weight:600}
.clock small{display:block;font-size:12px;color:var(--faint)}
.main{display:grid;grid-template-columns:minmax(0,1.25fr) minmax(0,1fr) minmax(0,1.25fr);gap:14px;min-height:0}
.card{background:linear-gradient(180deg,var(--card2),var(--card));border:1px solid var(--edge);border-radius:22px;padding:clamp(12px,2.2vh,18px);min-height:0;min-width:0;overflow:hidden}
h2{margin:0 0 12px;font-size:12px;letter-spacing:.09em;text-transform:uppercase;color:var(--faint);font-weight:600}
.now{display:grid;grid-template-rows:auto auto auto 1fr}
.art{display:flex;gap:16px;align-items:center;min-width:0}
.cover{width:clamp(90px,21vh,168px);aspect-ratio:1;border-radius:16px;flex:none;object-fit:cover;
 background:conic-gradient(from 210deg at 70% 30%,#f472b6,#a78bfa,#38bdf8,#34d399,#f472b6)}
.meta{min-width:0}
.meta .t{font-size:clamp(16px,2.6vh,22px);font-weight:650;line-height:1.2;display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden}
.meta .a{margin-top:6px;color:var(--faint);font-size:14px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.src{display:inline-block;margin-top:12px;font-size:12px;padding:4px 9px;border-radius:999px;background:rgba(56,189,248,.12);color:var(--accent);max-width:100%;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.bar{margin:18px 0 6px;height:6px;border-radius:3px;background:var(--edge);overflow:hidden}
.bar i{display:block;height:100%;width:0;background:linear-gradient(90deg,var(--accent),var(--accent2))}
.times{display:flex;justify-content:space-between;font-size:12px;color:var(--faint);min-height:1.2em}
.ctl{display:flex;justify-content:center;align-items:center;gap:clamp(12px,2vw,22px);align-self:end}
.btn{width:clamp(48px,7.2vh,58px);aspect-ratio:1;border-radius:50%;display:grid;place-items:center;background:var(--card);border:1px solid var(--edge);color:var(--ink);padding:0}
.btn.p{width:clamp(64px,9.8vh,78px);background:var(--ink);border:0}
.btn svg{width:42%;height:42%;fill:var(--ink)}
.btn.p svg{fill:#080c1a}
.btn[disabled]{opacity:.35}
.idle{color:var(--faint);font-size:15px;padding:8px 0}
.mixer{display:grid;grid-template-rows:auto 1fr}
.sliders{display:grid;grid-auto-flow:column;grid-auto-columns:minmax(0,1fr);gap:10px;min-height:0}
.ch{display:grid;grid-template-rows:1fr auto auto auto;justify-items:center;gap:6px;min-height:0;min-width:0}
.track{width:min(44px,90%);height:100%;min-height:0;border-radius:14px;background:var(--edge);position:relative;overflow:hidden;touch-action:none}
.track i{position:absolute;left:0;right:0;bottom:0;border-radius:14px;background:linear-gradient(0deg,var(--accent),var(--accent2))}
.ch.mute .track i{background:#3a4660}
.ico{width:34px;height:34px;border-radius:10px;display:grid;place-items:center;font-size:13px;font-weight:700;color:#04121c}
.ch small{font-size:11px;color:var(--faint);text-align:center;line-height:1.2;width:100%;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.ch b{font-size:13px}
.ch.mute b{color:var(--hot)}
.ch.live small{color:var(--ink)}
.sys{display:grid;grid-template-rows:auto auto 1fr;gap:0}
.gauges{display:grid;grid-template-columns:1fr 1fr;gap:12px}
.g{display:flex;align-items:center;gap:12px;background:var(--card);border:1px solid var(--edge);border-radius:16px;padding:12px;min-width:0}
.ring{width:clamp(56px,9.5vh,76px);aspect-ratio:1;border-radius:50%;display:grid;place-items:center;flex:none;
 background:conic-gradient(var(--c) calc(var(--v)*1%),var(--edge) 0)}
.ring span{width:78%;aspect-ratio:1;border-radius:50%;background:var(--card);display:grid;place-items:center;font-weight:650;font-size:clamp(13px,2.1vh,17px)}
.g .k{font-size:11px;color:var(--faint);letter-spacing:.04em;text-transform:uppercase;overflow-wrap:anywhere}
.g .v{font-size:clamp(14px,2.2vh,18px);font-weight:600;margin-top:4px;white-space:nowrap}
.rows{margin-top:12px;display:grid;gap:10px}
.row{display:grid;grid-template-columns:minmax(70px,.8fr) 1.6fr auto;gap:10px;align-items:center;font-size:13px}
.row .l{color:var(--faint)}
.mini{height:8px;border-radius:4px;background:var(--edge);overflow:hidden}
.mini i{display:block;height:100%;width:0;background:var(--accent)}
.net{margin-top:12px;background:var(--card);border:1px solid var(--edge);border-radius:16px;padding:10px 12px;display:grid;grid-template-columns:auto 1fr;gap:12px;align-items:center}
.net .n{font-size:13px;line-height:1.5;white-space:nowrap}
.net .n b{font-size:16px}
.net svg{width:100%;height:54px}
.top3{margin-top:12px;display:grid;gap:8px;font-size:13px;align-content:start}
.top3 div{display:grid;grid-template-columns:1fr auto auto;gap:14px;padding:8px 12px;border-radius:12px;background:var(--card);border:1px solid var(--edge)}
.top3 span:first-child{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.l{color:var(--faint)}
.cap{font-size:12px;letter-spacing:.09em;text-transform:uppercase;color:var(--faint)}
#away{position:fixed;inset:0;display:grid;place-content:center;text-align:center;gap:10px;padding:24px;background:rgba(8,12,26,.88);z-index:5}
#away[hidden]{display:none}
#away b{font-size:22px}
#away span{color:var(--faint);max-width:34em}
@media (orientation:portrait){
 .page{grid-template-rows:auto 1fr}
 .main{grid-template-columns:1fr 1fr;grid-template-rows:minmax(0,1fr) minmax(0,1fr)}
 .now{grid-column:1/3}
 .top{flex-wrap:wrap}
}
</style></head><body>
<div class="page">
 <div class="top">
  <div class="pc"><span class="dot" id="dot"></span><span id="host">PC</span></div>
  <nav class="tabs"><a class="on" href="/pc" id="tab-pc">PC</a><a href="/" id="tab-home">Maison</a><a href="/secondary-display" id="tab-desk">Bureau Windows</a></nav>
  <div class="clock"><b id="time">--:--</b><small id="date"></small></div>
 </div>
 <div class="main">
  <section class="card now">
   <h2 id="h-now">En cours de lecture sur le PC</h2>
   <div class="art"><img class="cover" id="cover" alt=""><div class="meta">
    <div class="t" id="title"></div><div class="a" id="artist"></div><span class="src" id="app" hidden></span></div></div>
   <div><div class="bar"><i id="progress"></i></div><div class="times"><span id="pos"></span><span id="end"></span></div></div>
   <div style="align-self:end">
    <div class="ctl">
     <button class="btn" id="prev" aria-label="previous"><svg viewBox="0 0 24 24"><path d="M6 5h2v14H6zM20 5v14L9 12z"/></svg></button>
     <button class="btn p" id="play" aria-label="play"><svg viewBox="0 0 24 24"><path id="playicon" d="M8 5v14l11-7z"/></svg></button>
     <button class="btn" id="next" aria-label="next"><svg viewBox="0 0 24 24"><path d="M16 5h2v14h-2zM4 5v14l11-7z"/></svg></button>
    </div>
   </div>
  </section>
  <section class="card mixer"><h2 id="h-mix">Volume par application</h2><div class="sliders" id="sliders"></div></section>
  <section class="card sys">
   <h2 id="h-sys">État du PC</h2>
   <div class="gauges">
    <div class="g"><div class="ring" id="cpuring" style="--v:0;--c:#38bdf8"><span id="cpu">--</span></div><div><div class="k" id="k-cpu">Processeur</div><div class="v" id="cpuv"></div></div></div>
    <div class="g"><div class="ring" id="gpuring" style="--v:0;--c:#a78bfa"><span id="gpu">--</span></div><div><div class="k" id="k-gpu">Carte graphique</div><div class="v" id="gpuv"></div></div></div>
   </div>
   <div>
    <div class="rows">
     <div class="row"><span class="l" id="k-ram">Mémoire</span><div class="mini"><i id="ramb"></i></div><span id="ram"></span></div>
     <div class="row" id="vramrow"><span class="l" id="k-vram">Vidéo (GPU)</span><div class="mini"><i id="vramb" style="background:#a78bfa"></i></div><span id="vram"></span></div>
     <div class="row"><span class="l" id="k-disk">Disque</span><div class="mini"><i id="diskb" style="background:#34d399"></i></div><span id="disk"></span></div>
    </div>
    <div class="net"><div class="n"><span class="l" id="k-net">Réseau</span><br>↓ <b id="down">-</b><br>↑ <b id="up">-</b></div>
     <svg viewBox="0 0 300 54" preserveAspectRatio="none"><polyline id="sdown" fill="none" stroke="#38bdf8" stroke-width="2.5" points=""/><polyline id="sup" fill="none" stroke="#a78bfa" stroke-width="2" points=""/></svg></div>
    <div class="top3" id="top3"></div>
   </div>
  </section>
 </div>
</div>
<div id="away"><b id="away-t">Le PC n'est pas connecté</b><span id="away-s">Ouvrez Portall Display sur le PC et connectez-vous : cette page se remplit toute seule.</span></div>
<script>
'use strict';
const fr=(navigator.language||'fr').toLowerCase().startsWith('fr');
const T=fr?{}:{"h-now":"Now playing on the PC","h-mix":"Volume per application","h-sys":"PC status",
 "k-cpu":"Processor","k-gpu":"Graphics","k-ram":"Memory","k-vram":"Video (GPU)","k-disk":"Disk","k-net":"Network",
 "tab-home":"Home","tab-desk":"Windows desktop","away-t":"The PC is not connected",
 "away-s":"Open Portall Display on the PC and connect: this page fills itself in."};
for(const k in T){const e=document.getElementById(k);if(e)e.textContent=T[k];}
const W={idle:fr?'Rien ne joue sur le PC':'Nothing is playing on the PC',mute:fr?'muet':'muted',
 pc:'PC',live:fr?'en direct':'live',top:fr?'Les plus gourmands':'Busiest',gb:fr?'Go':'GB',mb:fr?'Mo':'MB',
 rate:fr?'Mo/s':'MB/s'};
const $=id=>document.getElementById(id);
function tick(){const d=new Date();$('time').textContent=d.toLocaleTimeString(navigator.language||'fr',{hour:'2-digit',minute:'2-digit'});
 $('date').textContent=d.toLocaleDateString(navigator.language||'fr',{weekday:'long',day:'numeric',month:'long'});
 setTimeout(tick,60000-d.getSeconds()*1000-d.getMilliseconds()+50);}
tick();
function act(body){fetch('/pc/act',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}).catch(()=>{});}
$('prev').onclick=()=>act({do:'media',what:'previous'});
$('next').onclick=()=>act({do:'media',what:'next'});
$('play').onclick=()=>{act({do:'media',what:'playpause'});if(media)media.status=media.status==='playing'?'paused':'playing';drawMedia();};
function num(v,d){return v.toLocaleString(navigator.language||'fr',{maximumFractionDigits:d,minimumFractionDigits:d});}
function gb(b){return num(b/1073741824,b<10737418240?1:0);}
function rate(b){return num(b/1048576,b<10485760?1:0);}
function clock(s){s=Math.max(0,Math.floor(s));const h=Math.floor(s/3600),m=Math.floor(s%3600/60),x=s%60;
 return (h?h+':'+String(m).padStart(2,'0'):m)+':'+String(x).padStart(2,'0');}
let media=null, mediaAt=0, coverId=0;
function drawMedia(){
 const m=media, idle=!m;
 $('title').textContent=idle?W.idle:(m.title||m.app);
 $('artist').textContent=idle?'':m.artist;
 $('app').hidden=idle||!m.app; if(!idle)$('app').textContent=m.app;
 $('playicon').setAttribute('d',m&&m.status==='playing'?'M7 5h4v14H7zM13 5h4v14h-4z':'M8 5v14l11-7z');
 $('play').disabled=idle; $('prev').disabled=idle||!m.can.previous; $('next').disabled=idle||!m.can.next;
 progress();
}
function progress(){
 const m=media;
 if(!m||m.pos==null){$('progress').style.width='0';$('pos').textContent='';$('end').textContent='';return;}
 let p=m.pos+(m.status==='playing'?(Date.now()-mediaAt)/1000:0);
 if(m.end&&p>m.end)p=m.end;
 $('pos').textContent=clock(p);
 $('end').textContent=m.end?clock(m.end):W.live;
 $('progress').style.width=m.end?Math.min(100,p/m.end*100)+'%':'0';
}
setInterval(()=>{if(media&&media.status==='playing')progress();},1000);
const COLOURS=['#38bdf8','#a78bfa','#818cf8','#34d399','#f472b6','#fbbf24','#2dd4bf','#fb7185'];
function colour(name){let h=0;for(const c of name)h=(h*31+c.charCodeAt(0))>>>0;return COLOURS[h%COLOURS.length];}
// A finger dragged on the panel arrives here as wheel steps (the sender turns
// a drag into a scroll), and a tap as a click: both are understood.
const pending={};
function send(key,body){clearTimeout(pending[key]);pending[key]=setTimeout(()=>act(body),90);}
function channel(item){
 const box=document.createElement('div');box.className='ch';
 const track=document.createElement('div');track.className='track';const fill=document.createElement('i');track.appendChild(fill);
 const val=document.createElement('b');const ico=document.createElement('div');ico.className='ico';
 const name=document.createElement('small');
 box.append(track,val,ico,name);
 box.set=function(it){
  // Just touched: the PC has not reported the new level yet, so what the
  // finger set stays on screen instead of jumping back for a moment.
  if(box.held&&Date.now()<box.held){box.item.playing=it.playing;box.classList.toggle('live',!!it.playing);return;}
  box.item=it; box.classList.toggle('mute',it.mute); box.classList.toggle('live',!!it.playing);
  fill.style.height=Math.round(it.vol*100)+'%'; val.textContent=it.mute?W.mute:Math.round(it.vol*100);
  ico.textContent=it.pid?it.name.slice(0,1).toUpperCase():'PC';
  ico.style.background=it.pid?colour(it.name):'#edf3ff'; name.textContent=it.pid?it.name:W.pc;
 };
 function level(v){const it=box.item;v=Math.max(0,Math.min(100,Math.round(v)));it.vol=v/100;it.mute=false;
  box.held=Date.now()+1500;fill.style.height=v+'%';val.textContent=v;box.classList.remove('mute');
  send(it.pid?'v'+it.pid:'master',it.pid?{do:'volume',pid:it.pid,level:v}:{do:'master',level:v});}
 track.addEventListener('click',e=>{const r=track.getBoundingClientRect();level((r.bottom-e.clientY)/r.height*100);});
 track.addEventListener('wheel',e=>{e.preventDefault();const r=track.getBoundingClientRect();
  level(box.item.vol*100+e.deltaY/r.height*100);},{passive:false});
 const toggle=()=>{const it=box.item;it.mute=!it.mute;box.held=Date.now()+1500;
  val.textContent=it.mute?W.mute:Math.round(it.vol*100);box.classList.toggle('mute',it.mute);
  act(it.pid?{do:'mute',pid:it.pid,mute:it.mute}:{do:'mastermute',mute:it.mute});};
 ico.addEventListener('click',toggle); val.addEventListener('click',toggle);
 box.set(item); return box;
}
const boxes={};let order=[];
function drawMixer(pc){
 // A slider stays where it first appeared: one that moved because another
 // program started playing would be under the finger of somebody else's.
 const byPid={};for(const a of pc.apps)byPid[a.pid]=a;
 order=order.filter(pid=>byPid[pid]);
 for(const a of pc.apps.slice().sort((a,b)=>(b.playing-a.playing)||a.name.localeCompare(b.name)))
  if(!order.includes(a.pid))order.push(a.pid);
 const list=[];
 if(pc.master)list.push(Object.assign({pid:0,name:'PC'},pc.master));
 for(const pid of order)list.push(byPid[pid]);
 const max=Math.max(1,Math.floor($('sliders').clientWidth/58));
 const shown=list.slice(0,max), keep=new Set();
 shown.forEach((it,i)=>{const k='p'+it.pid;keep.add(k);let b=boxes[k];
  if(!b){b=boxes[k]=channel(it);}else b.set(it);
  const at=$('sliders').children[i];if(at!==b)$('sliders').insertBefore(b,at||null);});
 for(const k in boxes)if(!keep.has(k)){boxes[k].remove();delete boxes[k];}
}
const hist={d:[],u:[]};
function spark(id,vals,max){const n=vals.length;$(id).setAttribute('points',vals.map((v,i)=>
 (n<2?0:i*300/(n-1)).toFixed(1)+','+(52-v/max*48).toFixed(1)).join(' '));}
function bar(id,label,pair,unit){const row=$(id+'b');if(!pair){row.style.width='0';$(id).textContent='-';return;}
 row.style.width=(pair[0]/pair[1]*100).toFixed(1)+'%';$(id).textContent=gb(pair[0])+' / '+gb(pair[1])+' '+W.gb+(label?' '+label:'');}
function drawSys(pc){
 const ring=(id,v)=>{$(id+'ring').style.setProperty('--v',v==null?0:v.toFixed(0));$(id).textContent=v==null?'--':v.toFixed(0)+'%';};
 ring('cpu',pc.cpu);ring('gpu',pc.gpu);
 $('cpuv').textContent='';$('gpuv').textContent='';
 bar('ram','',pc.ram);bar('vram','',pc.vram);$('vramrow').hidden=!pc.vram;
 bar('disk','',pc.disk);$('k-disk').textContent=(fr?'Disque':'Disk')+(pc.disk&&pc.disk[2]?' '+pc.disk[2]:'');
 if(pc.net){hist.d.push(pc.net[0]);hist.u.push(pc.net[1]);if(hist.d.length>40){hist.d.shift();hist.u.shift();}
  $('down').textContent=rate(pc.net[0])+' '+W.rate;$('up').textContent=rate(pc.net[1])+' '+W.rate;
  const max=Math.max(65536,...hist.d,...hist.u);spark('sdown',hist.d,max);spark('sup',hist.u,max);}
 const top=$('top3');top.textContent='';
 if(pc.top.length){const cap=document.createElement('span');cap.className='cap';cap.textContent=W.top;top.appendChild(cap);}
 for(const t of pc.top.slice(0,2)){const row=document.createElement('div');
  const a=document.createElement('span');a.textContent=t.name;const b=document.createElement('span');b.className='l';
  b.textContent=t.mem>=1073741824?gb(t.mem)+' '+W.gb:Math.round(t.mem/1048576)+' '+W.mb;
  const c=document.createElement('b');c.textContent=Math.round(t.cpu)+' %';row.append(a,b,c);top.appendChild(row);}
}
function draw(s){
 const pc=s.pc;
 $('dot').classList.toggle('on',!!s.connected);
 $('away').hidden=!!s.connected;
 if(!pc)return;
 $('host').textContent=pc.host||'PC';
 media=pc.media;mediaAt=Date.now();
 if(s.cover&&s.cover!==coverId&&media&&media.cover===s.cover){coverId=s.cover;$('cover').src='/pc/cover?id='+s.cover;}
 if(!media||!media.cover){coverId=0;$('cover').removeAttribute('src');}
 drawMedia();drawMixer(pc);drawSys(pc);
}
let version=0;
async function poll(){
 try{const r=await fetch('/pc/state.json?v='+version,{cache:'no-store'});
  if(r.ok){const s=await r.json();version=s.v;draw(s);}
  else await new Promise(ok=>setTimeout(ok,2000));}
 catch(e){await new Promise(ok=>setTimeout(ok,2000));}
 poll();
}
poll();
</script></body></html>"""
