"""Experimental, local JPEG bridge for a future wireless-display receiver.

No Miracast listener or advertisement here. One configured panel, one latest
frame, no network listener beyond the launcher's existing loopback server.
"""
import atexit
import hmac
import html
import io
import json
import os
import pathlib
import re
import secrets
import shutil
import tempfile
import threading
import time

PATH = "/secondary-display"
FRAME = PATH + "/frame"
PAIR = PATH + "/pair"
VIEW = PATH + "/view"
VIEW_TTL = 2.0
MAX_BYTES = 2 * 1024 * 1024
MAX_AGE = 2.0


def valid_token(token):
    return isinstance(token, str) and re.fullmatch(r"[A-Za-z0-9_-]{32,128}", token) is not None


def bounded(value, default, low, high):
    try:
        return max(low, min(high, int(value)))
    except (TypeError, ValueError, OverflowError):
        return default


def normalized_options(value):
    """Normalize saved options; discard obsolete manual tokens and discovery tests."""
    value = value if isinstance(value, dict) else {}
    return {"enabled": value.get("enabled") is True,
            "panel": str(value.get("panel") or "").strip(),
            "name": str(value.get("name") or "Portall").strip()[:64] or "Portall",
            "portall_display": value.get("portall_display") is True,
            "display_audio": value.get("display_audio") is True,
            "display_fps": bounded(value.get("display_fps"), 15, 1, 30),
            "display_width": bounded(value.get("display_width"), 1280, 320, 1920),
            "display_quality": bounded(value.get("display_quality"), 65, 20, 90)}


def migrate_options(options):
    """Materialize missing saved fields without enabling or touching other settings."""
    wanted = normalized_options(options.get("secondary_display"))
    if options.get("secondary_display") == wanted:
        return False
    options["secondary_display"] = wanted
    return True


def for_screens(config, screens):
    """Refuse shared homes: the PC picture must never go to another panel."""
    config = normalized_options(config)
    if not config["enabled"]:
        return None
    target = config["panel"].casefold()
    if not target or len(screens) != 1 or str(screens[0]).strip().casefold() != target:
        return None
    return Bridge(secrets.token_urlsafe(32), name=config["name"])


def receiver_key_file(bridge):
    """Private, per-process key for a trusted local test producer."""
    folder = pathlib.Path(tempfile.mkdtemp(prefix="portall-display-"))
    try:
        path = folder / "receiver.key"
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "wb") as stream:
            stream.write(bridge._token + b"\n")
    except OSError:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    atexit.register(shutil.rmtree, folder, ignore_errors=True)
    return path


class Bridge:
    def __init__(self, token, clock=time.monotonic, name="Portall"):
        if not valid_token(token):
            raise ValueError("Invalid secondary-display token")
        self._token = token.encode("ascii")
        self.name = name
        self.pairing = None
        self.pairing_control = None
        self.pc = None             # portall_pc.State while Portall Display runs
        self._clock = clock
        self._lock = threading.Lock()
        self._frame = None
        self._sequence = 0
        self._received = 0.0
        self._viewer = None
        self._viewer_until = 0.0

    def viewer(self, viewer_id, active):
        if not isinstance(viewer_id, str) or not re.fullmatch(r"[a-f0-9]{32}", viewer_id):
            return False
        with self._lock:
            if active:
                self._viewer = viewer_id
                self._viewer_until = self._clock() + VIEW_TTL
            elif self._viewer == viewer_id:
                self._viewer = None
                self._viewer_until = 0.0
                self._frame = None
            return True

    def viewer_active(self):
        with self._lock:
            if self._viewer is not None and self._clock() < self._viewer_until:
                return True
            self._viewer = None
            self._frame = None
            return False

    def authorized(self, value):
        try:
            return hmac.compare_digest(value.encode("ascii"), b"Bearer " + self._token)
        except (AttributeError, UnicodeError):
            return False

    def publish(self, frame, require_viewer=False):
        if not isinstance(frame, bytes) or not 4 <= len(frame) <= MAX_BYTES:
            return False
        if not frame.startswith(b"\xff\xd8") or not frame.endswith(b"\xff\xd9"):
            return False
        # The sender is authenticated, but still constrain dimensions and type
        # before letting the browser decode the picture.
        try:
            from PIL import Image
        except ImportError:
            return False
        try:
            with Image.open(io.BytesIO(frame)) as image:
                if image.format != "JPEG" or not (1 <= image.width <= 1920
                        and 1 <= image.height <= 1920
                        and image.width * image.height <= 1920 * 1080):
                    return False
                image.verify()
        except (OSError, ValueError, Image.DecompressionBombError):
            return False
        with self._lock:
            if require_viewer and (self._viewer is None or self._clock() >= self._viewer_until):
                # Valid but obsolete frame already in flight; never store it.
                self._frame = None
                return True
            self._sequence += 1
            self._frame = frame
            self._received = self._clock()
        return True

    def latest(self, after=0):
        with self._lock:
            if self._frame is None or self._clock() - self._received > MAX_AGE:
                self._frame = None
                return None, self._sequence, True
            return (self._frame if self._sequence != after else None,
                    self._sequence, False)


PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Portall Secondary Display (experimental)</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#111827;color:#f8fafc;font:18px system-ui}
#frame{position:fixed;inset:0;width:100%;height:100%;object-fit:contain;background:#000}
#status{position:fixed;inset:0;display:grid;place-content:center;text-align:center;padding:24px}
#status[hidden],#frame[hidden],#home[hidden]{display:none}
a{position:fixed;top:12px;left:12px;z-index:2;background:#172033dd;color:white;
padding:10px 18px;border-radius:12px;text-decoration:none}
small{max-width:38em;color:#cbd5e1}#code{font-size:clamp(36px,8vw,72px);letter-spacing:.16em;margin:8px}button{font:inherit;padding:12px 24px;margin:6px;border-radius:12px;cursor:pointer}#confirm{background:#166534;color:white}#reject{background:#7f1d1d;color:white}#pairbox[hidden]{display:none}
</style></head><body>
<img id="frame" hidden alt=""><section id="status"><h1 id="heading">Écran secondaire</h1>
<p id="receiver">PORTALL_RECEIVER_NAME</p>
<p id="waiting">En attente du pont vidéo expérimental</p>
<small id="detail">Miracast et Windows + K ne sont pas disponibles. Utilisez le client Portall Display.</small>
<p id="pairing">PORTALL_PAIRING_TEXT</p><div id="pairbox" hidden><p id="compare">Comparez ce code avec celui du PC</p><p id="code"></p><button id="confirm">Autoriser</button><button id="reject">Refuser</button></div></section>
<a href="/" id="home">Accueil</a>
<script>
const fr=(navigator.language||'').toLowerCase().startsWith('fr');
if(!fr){document.getElementById('heading').textContent='Secondary display';
document.getElementById('waiting').textContent='Waiting for the experimental video bridge';
document.getElementById('detail').textContent='Miracast and Windows + K are unavailable. Use the Portall Display client.';
document.getElementById('home').textContent='Home';document.getElementById('compare').textContent='Compare this code with the PC';document.getElementById('confirm').textContent='Allow';document.getElementById('reject').textContent='Reject';}
let seq=0, previous=null, alive=true, pending=null;
const viewer=Array.from(crypto.getRandomValues(new Uint8Array(16)),b=>b.toString(16).padStart(2,'0')).join('');
let generation=0, timer=null;
function leave(){
 alive=false;generation++;clearTimeout(timer);clear();
 fetch('/secondary-display/view',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id:viewer,active:false}),keepalive:true}).catch(()=>{});
}
function enter(){
 if(alive)return;
 alive=true;generation++;seq=0;poll();pairPoll();
}
const pairbox=document.getElementById('pairbox');
async function pairPoll(){
 if(!alive)return;
 const g=generation;
 try{const r=await fetch('/secondary-display/pair',{cache:'no-store',signal:AbortSignal.timeout(2000)});
 if(r.ok){const s=await r.json();if(!alive||g!==generation)return;pending=s.pending;document.getElementById('pairing').textContent=s.address||'';pairbox.hidden=!pending;document.getElementById('code').textContent=pending?pending.code:'';}}
 catch(e){pending=null;pairbox.hidden=true;}
 if(alive&&g===generation)setTimeout(pairPoll,500);
}
async function decide(allow){if(!pending)return;const id=pending.id;pending=null;pairbox.hidden=true;try{await fetch('/secondary-display/pair',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id,allow})});}catch(e){}}
document.getElementById('confirm').onclick=()=>decide(true);document.getElementById('reject').onclick=()=>decide(false);
const img=document.getElementById('frame'), status=document.getElementById('status'), home=document.getElementById('home');
let homeTimer=null;
img.onclick=()=>{home.hidden=false;clearTimeout(homeTimer);homeTimer=setTimeout(()=>{if(!img.hidden)home.hidden=true;},3000);};
function clear(){img.hidden=true;status.hidden=false;home.hidden=false;clearTimeout(homeTimer);img.removeAttribute('src');
if(previous){URL.revokeObjectURL(previous);previous=null;}}
async function poll(){
 if(!alive)return;
 const g=generation;
 try{
  const response=await fetch('/secondary-display/frame?after='+seq+'&viewer='+viewer,{cache:'no-store',signal:AbortSignal.timeout(2000)});
  if(!alive||g!==generation)return;
  if(response.headers.get('X-Frame-Stale')==='1'){clear();}
  else if(response.status===200){
   const next=URL.createObjectURL(await response.blob());
   if(!alive||g!==generation){URL.revokeObjectURL(next);return;}
   const decoded=new Image();decoded.src=next;
   try{await decoded.decode();}catch(e){URL.revokeObjectURL(next);throw e;}
   if(!alive||g!==generation){URL.revokeObjectURL(next);return;}
   if(img.hidden)home.hidden=true;
   img.src=next;img.hidden=false;status.hidden=true;
   if(previous)URL.revokeObjectURL(previous);
   previous=next;seq=Number(response.headers.get('X-Frame-Sequence'))||0;
  }else if(response.status!==204){clear();}
 }catch(e){if(alive&&g===generation)clear();}
 if(alive&&g===generation)timer=setTimeout(poll,34);
}
addEventListener('pagehide',leave);
addEventListener('pageshow',()=>{if(!document.hidden)enter();});
addEventListener('visibilitychange',()=>{if(document.hidden)leave();else enter();});
if(document.hidden)alive=false;else{poll();pairPoll();}
</script></body></html>""".encode("utf-8")


def handle(handler, bridge, post=False):
    """Called only for the two reserved paths on the loopback launcher."""
    from urllib.parse import parse_qs, urlsplit
    path = urlsplit(handler.path)
    if path.path not in (PATH, FRAME, PAIR, VIEW):
        return False
    if bridge is None:
        handler.send_error(404)
        return True
    expected = f"127.0.0.1:{handler.server.server_address[1]}"
    if (handler.headers.get("Host") != expected
            or handler.headers.get("Origin") not in (None, "http://" + expected)
            or handler.headers.get("Sec-Fetch-Site") not in (None, "same-origin", "none")):
        handler.send_error(403)
        return True
    if path.path == VIEW:
        if (not post or path.query or handler.headers.get("Origin") != "http://" + expected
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
            payload = json.loads(handler.rfile.read(size))
            if (not isinstance(payload, dict) or payload.get("active") is not False
                    or not bridge.viewer(payload.get("id"), False)):
                raise ValueError
        except (OSError, ValueError):
            handler.send_error(400)
            return True
        handler.send_response(204)
        handler.end_headers()
        return True
    if path.path == PAIR:
        control = bridge.pairing_control
        if post:
            if (control is None or handler.headers.get("Origin") != "http://" + expected
                    or handler.headers.get_content_type() != "application/json" or path.query
                    or handler.headers.get("Transfer-Encoding")
                    or len(handler.headers.get_all("Content-Length", [])) != 1):
                handler.send_error(403)
                return True
            try:
                size = int(handler.headers.get("Content-Length", "0"))
                if not 0 < size <= 256:
                    raise ValueError
                handler.connection.settimeout(2)
                payload = json.loads(handler.rfile.read(size))
                if (not isinstance(payload, dict) or not isinstance(payload.get("id"), str)
                        or type(payload.get("allow")) is not bool):
                    raise ValueError
                ok = control.decide(payload["id"], payload["allow"])
            except (OSError, ValueError):
                handler.send_error(400)
                return True
            handler.send_response(204 if ok else 409)
            handler.end_headers()
        else:
            address = bridge.pairing[0] + ":7251" if bridge.pairing else ""
            data = {"address": address, "pending": control.status() if control else None}
            handler._reply(json.dumps(data).encode(), "application/json")
        return True
    if post:
        if path.path != FRAME or path.query:
            handler.send_error(404)
        elif (handler.headers.get("Origin") is not None
              or handler.headers.get("Sec-Fetch-Site") is not None
              or not bridge.authorized(handler.headers.get("Authorization", ""))):
            handler.send_error(403)
        elif handler.headers.get_content_type() != "image/jpeg":
            handler.send_error(415)
        else:
            try:
                size = int(handler.headers.get("Content-Length", "0"))
            except ValueError:
                size = 0
            if (not 0 < size <= MAX_BYTES or handler.headers.get("Transfer-Encoding")
                    or len(handler.headers.get_all("Content-Length", [])) != 1):
                handler.send_error(413)
                return True
            try:
                handler.connection.settimeout(2)
                frame = handler.rfile.read(size)
            except OSError:
                handler.close_connection = True
                return True
            if len(frame) != size or not bridge.publish(frame):
                handler.send_error(400)
            else:
                handler.send_response(204)
                handler.end_headers()
        return True
    if path.path == PATH:
        pairing = bridge.pairing
        label = f"{pairing[0]}:7251" if pairing else ""
        page = PAGE.replace(b"PORTALL_RECEIVER_NAME", html.escape(bridge.name).encode("utf-8"))
        page = page.replace(b"PORTALL_PAIRING_TEXT", html.escape(label).encode("utf-8"))
        handler._reply(page, "text/html; charset=utf-8",
                       {"Content-Security-Policy": "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src blob:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'",
                        "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"})
    else:
        try:
            query = parse_qs(path.query)
            after = int((query.get("after") or ["0"])[0])
            if "viewer" in query and not bridge.viewer(query["viewer"][0], True):
                raise ValueError
        except ValueError:
            handler.send_error(400)
            return True
        frame, seq, stale = bridge.latest(after)
        if frame is not None:
            handler._reply(frame, "image/jpeg", {"X-Frame-Sequence": str(seq),
                                                  "X-Content-Type-Options": "nosniff"})
        else:
            handler.send_response(204)
            handler.send_header("Cache-Control", "no-store")
            handler.send_header("X-Frame-Stale", "1" if stale else "0")
            handler.end_headers()
    return True
