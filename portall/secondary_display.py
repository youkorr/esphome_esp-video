"""Experimental, local JPEG bridge for a future wireless-display receiver.

No Miracast listener or advertisement here. One configured panel, one latest
frame, no network listener beyond the launcher's existing loopback server.
"""
import atexit
import collections
import hmac
import html
import io
import json
import math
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
INPUT = PATH + "/input"
CURSOR = PATH + "/cursor"
CURSOR_TTL = 0.8
VIEW_TTL = 5.0
# Touches on the picture, held for the PC until its next frame is answered.
# The PC answers about thirty frames a second, so a short queue is plenty;
# a full one drops the oldest, like the board's own touch queue, because the
# last event of a gesture is the one that matters.
INPUT_HELD = 64
INPUT_BATCH = 2048
INPUT_PER_POST = 32
MAX_BYTES = 2 * 1024 * 1024
MAX_AGE = 2.0


def valid_token(token):
    return isinstance(token, str) and re.fullmatch(r"[A-Za-z0-9_-]{32,128}", token) is not None


def bounded(value, default, low, high):
    try:
        return max(low, min(high, int(value)))
    except (TypeError, ValueError, OverflowError):
        return default


def _unit(value, low=0.0, high=1.0):
    """A finite number in [low, high], or None. Booleans are not numbers."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    if not math.isfinite(value) or not low <= value <= high:
        return None
    return value


def input_line(event):
    """One touch from the page as the line the PC reads, or None.

    tap X Y              a finger lifted where it landed
    move G X Y DX DY     a drag: G names the gesture, X Y where it landed,
                         DX DY the finger's own movement since the last one
    swipe G left|right X Y   that drag became a sideways swipe
    view desktop|widgets     the dock's button: the plain Windows desktop, or
                             the widgets back

    Every coordinate is a fraction of the PC's picture, so neither end needs
    to know the other's size.
    """
    if not isinstance(event, dict):
        return None
    kind = event.get("k")
    if kind == "view":
        return f"view {event['v']}" if event.get("v") in ("desktop", "widgets") else None
    x, y = _unit(event.get("x")), _unit(event.get("y"))
    if x is None or y is None:
        return None
    if kind == "tap":
        return f"tap {x:.4f} {y:.4f}"
    gesture = event.get("g")
    if isinstance(gesture, bool) or not isinstance(gesture, int) \
            or not 0 <= gesture < 1_000_000_000:
        return None
    if kind == "move":
        dx, dy = _unit(event.get("dx"), -2.0, 2.0), _unit(event.get("dy"), -2.0, 2.0)
        if dx is None or dy is None:
            return None
        return f"move {gesture} {x:.4f} {y:.4f} {dx:.4f} {dy:.4f}"
    if kind == "swipe" and event.get("d") in ("left", "right"):
        return f"swipe {gesture} {event['d']} {x:.4f} {y:.4f}"
    return None


def normalized_options(value):
    """Normalize saved options; discard obsolete manual tokens and discovery tests."""
    value = value if isinstance(value, dict) else {}
    return {"enabled": value.get("enabled") is True,
            "panel": str(value.get("panel") or "").strip(),
            "name": str(value.get("name") or "Portall").strip()[:64] or "Portall",
            "portall_display": value.get("portall_display") is True,
            "display_audio": value.get("display_audio") is True,
            "display_fps": bounded(value.get("display_fps"), 15, 1, 60),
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
        self.poll_fps = 30
        self._clock = clock
        self._lock = threading.Lock()
        self._frame = None
        self._sequence = 0
        self._received = 0.0
        self._viewer = None
        self._viewer_until = 0.0
        self._enabled = True
        self._input = collections.deque(maxlen=INPUT_HELD)
        self._input_sessions = 0
        self._view = None
        self.cursor_port = 0
        self._cursor_token = None
        self._cursor_attached = False
        self._cursor_state = (0, 0, 0)
        self._cursor_received = 0.0
        self._cursor_stream = None
        self._cursor_changed = threading.Condition(self._lock)

    def enabled(self):
        with self._lock:
            return self._enabled

    def set_enabled(self, enabled):
        if type(enabled) is not bool:
            raise ValueError("receiver enabled must be boolean")
        with self._cursor_changed:
            self._enabled = enabled
            if not enabled:
                self._viewer = None
                self._viewer_until = 0.0
                self._frame = None
                self._input.clear()
                self._cursor_state = (0, 0, 0)
                self._cursor_received = 0.0
                self._cursor_changed.notify_all()

    def begin_cursor(self):
        with self._cursor_changed:
            self._cursor_token = secrets.token_bytes(32)
            self._cursor_attached = False
            self._cursor_state = (0, 0, 0)
            self._cursor_changed.notify_all()
            return self._cursor_token

    def end_cursor(self, token):
        with self._cursor_changed:
            if self._cursor_token == token:
                self._cursor_token = None
                self._cursor_attached = False
                self._cursor_state = (0, 0, 0)
                self._cursor_changed.notify_all()

    def cursor_enabled(self):
        with self._lock:
            return self._cursor_token is not None

    def attach_cursor(self, token):
        with self._lock:
            if self._cursor_token is None or self._cursor_attached or not hmac.compare_digest(token, self._cursor_token):
                return False
            self._cursor_attached = True
            return True

    def update_cursor(self, token, shape, x, y):
        if not (0 <= shape <= 10 and 0 <= x <= 65535 and 0 <= y <= 65535):
            return False
        with self._cursor_changed:
            if self._cursor_token != token or not self._cursor_attached:
                return False
            state = (shape, x, y) if self._viewer is not None and self._clock() < self._viewer_until else (0, 0, 0)
            self._cursor_received = self._clock()
            if state != self._cursor_state:
                self._cursor_state = state
                self._cursor_changed.notify_all()
            return True

    def detach_cursor(self, token):
        with self._cursor_changed:
            if self._cursor_token == token:
                self._cursor_attached = False
                self._cursor_state = (0, 0, 0)
                self._cursor_changed.notify_all()

    def _cursor_now(self, viewer):
        # Called with the bridge lock held. A cursor stream never renews the
        # viewer lease; only the real video page can do that.
        if (self._cursor_token is None or not self._cursor_attached or viewer != self._viewer
                or self._clock() >= self._viewer_until or self._clock() - self._cursor_received > CURSOR_TTL):
            return (0, 0, 0)
        return self._cursor_state

    def cursor_state(self, viewer):
        with self._lock:
            return self._cursor_now(viewer)

    def claim_cursor_stream(self, viewer):
        with self._lock:
            if self._cursor_token is None or viewer != self._viewer or self._clock() >= self._viewer_until or self._cursor_stream is not None:
                return None
            self._cursor_stream = object()
            return self._cursor_stream

    def next_cursor(self, viewer, claim, previous):
        with self._cursor_changed:
            if self._cursor_stream != claim or self._cursor_token is None or viewer != self._viewer or self._clock() >= self._viewer_until:
                return None
            state = self._cursor_now(viewer)
            if state == previous:
                self._cursor_changed.wait(0.1)
            if self._cursor_stream != claim or self._cursor_token is None or viewer != self._viewer or self._clock() >= self._viewer_until:
                return None
            return self._cursor_now(viewer)

    def release_cursor_stream(self, claim):
        with self._cursor_changed:
            if self._cursor_stream == claim:
                self._cursor_stream = None

    def set_view(self, code):
        """What the PC says it shows on the Portall screen (PD06): 1 its
        widgets, 2 the plain desktop, 3 no widgets at all."""
        with self._lock:
            self._view = {1: "widgets", 2: "desktop", 3: "none"}.get(code)

    def view(self):
        with self._lock:
            return self._view if self._input_sessions else None

    def input_session(self, on):
        """A PC that reads touches has connected (True) or gone (False)."""
        with self._lock:
            self._input_sessions = max(0, self._input_sessions + (1 if on else -1))
            if not self._input_sessions:
                self._input.clear()
                self._view = None

    def takes_input(self):
        with self._lock:
            return self._input_sessions > 0

    def queue_input(self, viewer_id, events):
        """Touches from the page that is watching, for the PC. Returns how
        many were kept: none unless a PC that reads them is connected and
        this viewer is the one being shown."""
        if not isinstance(events, list) or not 0 < len(events) <= INPUT_PER_POST:
            return 0
        lines = [line for line in map(input_line, events) if line is not None]
        with self._lock:
            if (not self._input_sessions or viewer_id != self._viewer
                    or self._clock() >= self._viewer_until):
                return 0
            self._input.extend(lines)
        return len(lines)

    def take_input(self):
        """What the PC is owed with this answer: whole lines, oldest first,
        at most INPUT_BATCH bytes."""
        out, size = [], 0
        with self._lock:
            while self._input and size + len(self._input[0]) + 1 <= INPUT_BATCH:
                line = self._input.popleft()
                out.append(line)
                size += len(line) + 1
        return "\n".join(out).encode("ascii")

    def viewer(self, viewer_id, active):
        if not isinstance(viewer_id, str) or not re.fullmatch(r"[a-f0-9]{32}", viewer_id):
            return False
        with self._lock:
            if active and not self._enabled:
                return False
            if active:
                self._viewer = viewer_id
                self._viewer_until = self._clock() + VIEW_TTL
            elif self._viewer == viewer_id:
                print("Portall secondary: viewer explicitly closed or hidden", flush=True)
                self._viewer = None
                self._viewer_until = 0.0
                self._frame = None
                self._input.clear()
                self._cursor_state = (0, 0, 0)
                self._cursor_changed.notify_all()
            return True

    def renew_viewer(self, viewer_id):
        # A late heartbeat cannot open an absent viewer or steal another page.
        # Initial activation remains with the real frame request.
        if not isinstance(viewer_id, str) or not re.fullmatch(r"[a-f0-9]{32}", viewer_id):
            return False
        with self._lock:
            if not self._enabled:
                return False
            if self._viewer == viewer_id and self._clock() < self._viewer_until:
                self._viewer_until = self._clock() + VIEW_TTL
            return True

    def viewer_active(self):
        with self._lock:
            if self._enabled and self._viewer is not None and self._clock() < self._viewer_until:
                return True
            if self._viewer is not None:
                print("Portall secondary: viewer heartbeat expired", flush=True)
            self._viewer = None
            self._frame = None
            self._input.clear()
            self._cursor_state = (0, 0, 0)
            self._cursor_changed.notify_all()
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
            if not self._enabled:
                return require_viewer  # acknowledge/drop in-flight PC frames; never store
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
#remoteCursor{position:fixed;left:0;top:0;width:25px;height:25px;z-index:2;pointer-events:none;will-change:transform;overflow:visible}
#remoteCursor[hidden]{display:none}
#remoteCursor path{fill:#fff;stroke:#111;stroke-width:1.2;stroke-linecap:round;stroke-linejoin:round}
#status{position:fixed;inset:0;display:grid;place-content:center;text-align:center;padding:24px}
#status[hidden],#frame[hidden],#home[hidden]{display:none}
a{position:fixed;top:12px;left:12px;z-index:2;background:#172033dd;color:white;
padding:10px 18px;border-radius:12px;text-decoration:none}
#dock{position:fixed;left:12px;top:12px;z-index:3;display:flex;gap:6px;padding:6px;border-radius:18px;background:#0b1220d0;box-shadow:0 4px 18px #0008}
#dock[hidden],#dview[hidden]{display:none}
#dock a,#dock button{position:static;display:flex;align-items:center;gap:9px;height:50px;margin:0;padding:0 18px;border:0;border-radius:13px;
background:#1e293b;color:#f8fafc;font:600 18px system-ui;text-decoration:none;cursor:pointer}
#dock button{background:#0369a1}
#dock svg{width:24px;height:24px;fill:none;stroke:currentColor;stroke-width:2;stroke-linecap:round;stroke-linejoin:round}
small{max-width:38em;color:#cbd5e1}#code{font-size:clamp(36px,8vw,72px);letter-spacing:.16em;margin:8px}button{font:inherit;padding:12px 24px;margin:6px;border-radius:12px;cursor:pointer}#confirm{background:#166534;color:white}#reject{background:#7f1d1d;color:white}#pairbox[hidden]{display:none}
</style></head><body>
<img id="frame" hidden alt=""><svg id="remoteCursor" viewBox="0 0 24 24" hidden aria-hidden="true"><path id="cursorShape"/></svg><section id="status"><h1 id="heading">Écran secondaire</h1>
<p id="receiver">PORTALL_RECEIVER_NAME</p>
<p id="waiting">En attente du pont vidéo expérimental</p>
<small id="detail">Miracast et Windows + K ne sont pas disponibles. Utilisez le client Portall Display.</small>
<p id="pairing">PORTALL_PAIRING_TEXT</p><div id="pairbox" hidden><p id="compare">Comparez ce code avec celui du PC</p><p id="code"></p><button id="confirm">Autoriser</button><button id="reject">Refuser</button></div></section>
<a href="/" id="home">Accueil</a>
<nav id="dock" hidden><a href="/" id="dhome"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 11l9-7 9 7"/><path d="M5 10v10h14V10"/></svg><span id="dhomet">Accueil</span></a>
<button type="button" id="dview" hidden><svg viewBox="0 0 24 24" aria-hidden="true"><g id="dicon"></g></svg><span id="dviewt"></span></button></nav>
<script>
const fr=(navigator.language||'').toLowerCase().startsWith('fr');
if(!fr){document.getElementById('heading').textContent='Secondary display';
document.getElementById('waiting').textContent='Waiting for the experimental video bridge';
document.getElementById('detail').textContent='Miracast and Windows + K are unavailable. Use the Portall Display client.';
document.getElementById('home').textContent='Home';document.getElementById('dhomet').textContent='Home';document.getElementById('compare').textContent='Compare this code with the PC';document.getElementById('confirm').textContent='Allow';document.getElementById('reject').textContent='Reject';}
let seq=0, previous=null, alive=true, pending=null, shownOnce=false;
const viewer=Array.from(crypto.getRandomValues(new Uint8Array(16)),b=>b.toString(16).padStart(2,'0')).join('');
let generation=0, timer=null, heartbeatTimer=null, heartbeatBusy=false;
const pollPeriod=1000/PORTALL_POLL_FPS;
async function heartbeat(){
 if(!alive||heartbeatBusy)return;
 heartbeatBusy=true;
 try{await fetch('/secondary-display/view',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id:viewer,active:true}),signal:AbortSignal.timeout(1500)});}catch(e){}
 finally{heartbeatBusy=false;}
}
function startHeartbeat(){clearInterval(heartbeatTimer);heartbeatTimer=setInterval(heartbeat,500);}
function leave(){
 alive=false;generation++;clearTimeout(timer);clearInterval(heartbeatTimer);clear();
 fetch('/secondary-display/view',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id:viewer,active:false}),keepalive:true}).catch(()=>{});
}
function enter(){
 if(alive)return;
 alive=true;generation++;seq=0;shownOnce=false;poll();pairPoll();startHeartbeat();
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
const remoteCursor=document.getElementById('remoteCursor'), cursorShape=document.getElementById('cursorShape');
// Common Windows cursor families; these are local vector approximations,
// not a transfer of arbitrary custom cursor bitmaps.
const CURSORS={
 1:['M2 1L2 20 7 15 11 23 14 21 10 13 18 13Z',2,1],
 2:['M7 2H17V4H13V20H17V22H7V20H11V4H7Z',12,12],
 3:['M7 2H17V5L14 12 17 19V22H7V19L10 12 7 5Z',12,12],
 4:['M10 1H14V10H23V14H14V23H10V14H1V10H10Z',12,12],
 5:['M8 11V3Q10 0 12 3V10L15 9 18 11 21 13V18L17 23H9L3 15Q2 12 5 12L8 15Z',10,3],
 6:['M1 12L7 6V10H17V6L23 12 17 18V14H7V18Z',12,12],
 7:['M12 1L6 7H10V17H6L12 23 18 17H14V7H18Z',12,12],
 8:['M3 3H10L7 6 18 17 21 14V21H14L17 18 6 7 3 10Z',12,12],
 9:['M21 3V10L18 7 7 18 10 21H3V14L6 17 17 6 14 3Z',12,12],
 10:['M12 1L18 7H14V10H17V6L23 12 17 18V14H14V17H18L12 23 6 17H10V14H7V18L1 12 7 6V10H10V7H6Z',12,12]};
let cursorEvents=null,cursorState=[0,0,0],cursorShapeId=0,cursorSeen=0;
function hideCursor(){cursorState=[0,0,0];remoteCursor.setAttribute('hidden','');}
function stopCursor(){if(cursorEvents){cursorEvents.close();cursorEvents=null;}hideCursor();}
function paintCursor(){
 const [shape,x,y]=cursorState,c=CURSORS[shape],nw=img.naturalWidth,nh=img.naturalHeight;
 if(!alive||img.hidden||!c||!nw||!nh||performance.now()-cursorSeen>1100){remoteCursor.setAttribute('hidden','');return;}
 const s=Math.min(innerWidth/nw,innerHeight/nh),w=nw*s,h=nh*s;
 // Coordinates describe the normalized native monitor hotspot. Keep the
 // overlay within the letterboxed image and underneath the touch dock.
 const size=Math.max(16,Math.min(40,24*s)), px=(innerWidth-w)/2+x*w/65535,py=(innerHeight-h)/2+y*h/65535;
 if(cursorShapeId!==shape){cursorShape.setAttribute('d',c[0]);cursorShapeId=shape;}
 remoteCursor.style.width=size+'px';remoteCursor.style.height=size+'px';
 remoteCursor.style.transform='translate3d('+(px-c[1]*size/24)+'px,'+(py-c[2]*size/24)+'px,0)';
 remoteCursor.removeAttribute('hidden');
}
function startCursor(){
 if(cursorEvents||!alive)return;
 const source=new EventSource('/secondary-display/cursor?viewer='+viewer);
 cursorEvents=source;
 source.onmessage=e=>{if(cursorEvents!==source||!alive)return;try{
 const state=JSON.parse(e.data);
 if(Array.isArray(state)&&state.length===3&&state.every(Number.isInteger)&&state[0]>=0&&state[0]<=10&&state[1]>=0&&state[1]<=65535&&state[2]>=0&&state[2]<=65535){
 cursorState=state;cursorSeen=performance.now();paintCursor();
 }}catch(err){hideCursor();}};
 source.onerror=()=>{if(cursorEvents===source)hideCursor();};
}
addEventListener('resize',paintCursor);
let homeTimer=null, takesInput=false, view='', asked=null, askedFrom='', askedAt=0, dockUntil=0, dockTimer=null;
// The dock, where Accueil always was: at the top, for a few seconds after
// any touch and when the picture arrives. Home, and beside it the plain
// Windows desktop or the widgets back -- its label follows what the PC says
// it shows (X-View), so it is the way across in both directions. The touch
// that brings it up still reaches the PC.
const dock=document.getElementById('dock'), dview=document.getElementById('dview');
const ICONS={desktop:'<rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/>',
 widgets:'<rect x="3" y="3" width="8" height="8" rx="2"/><rect x="13" y="3" width="8" height="8" rx="2"/><rect x="3" y="13" width="8" height="8" rx="2"/><rect x="13" y="13" width="8" height="8" rx="2"/>'};
const WORDS=fr?{desktop:'Bureau',widgets:'Widgets'}:{desktop:'Desktop',widgets:'Widgets'};
function reveal(){
 dockUntil=performance.now()+4000;clearTimeout(dockTimer);dockTimer=setTimeout(drawDock,4050);drawDock();
}
function drawDock(){
 dock.hidden=!takesInput||img.hidden||performance.now()>dockUntil;
 // What was just pressed shows at once, until the PC says anything new.
 if(asked&&(view!==askedFrom||performance.now()-askedAt>2000))asked=null;
 const shown=asked||view;
 const go=shown==='widgets'?'desktop':shown==='desktop'?'widgets':'';
 dview.hidden=!go;
 if(go&&dview.dataset.go!==go){dview.dataset.go=go;document.getElementById('dicon').innerHTML=ICONS[go];document.getElementById('dviewt').textContent=WORDS[go];}
}
dview.addEventListener('click',()=>{
 const go=dview.dataset.go;if(!go)return;
 asked=go;askedFrom=view;askedAt=performance.now();
 send({k:'view',v:go});reveal();
});
// Touches go to the PC's widgets when its client reads them (X-Input: 1):
// a tap where it lifted, a drag as the finger's own movement, and a drag
// that goes sideways far enough as a swipe -- pages, then the Windows desktop,
// like an Android home screen. Coordinates are fractions of the PC's picture.
// With an older client a tap only shows the way home, as it always did.
const SWIPE=0.12;
let gesture=0, moving=null, lastWheel=0, queue=[], flushTimer=null;
function where(cx,cy){
 const nw=img.naturalWidth, nh=img.naturalHeight;
 if(img.hidden||!nw||!nh)return null;
 const s=Math.min(innerWidth/nw,innerHeight/nh), w=nw*s, h=nh*s;
 const x=(cx-(innerWidth-w)/2)/w, y=(cy-(innerHeight-h)/2)/h;
 return x<0||x>1||y<0||y>1?null:{x,y,w,h};
}
function send(e){
 const last=queue[queue.length-1];
 if(e.k==='move'&&last&&last.k==='move'&&last.g===e.g){last.dx+=e.dx;last.dy+=e.dy;}
 else queue.push(e);
 if(!flushTimer)flushTimer=setTimeout(flush,25);
}
async function flush(){
 flushTimer=null;
 if(!queue.length||!alive)return;
 const events=queue.splice(0,32).map((e)=>e.k==='move'?Object.assign({},e,{dx:Math.max(-2,Math.min(2,e.dx)),dy:Math.max(-2,Math.min(2,e.dy))}):e);
 try{await fetch('/secondary-display/input',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id:viewer,events})});}catch(e){}
 if(queue.length&&!flushTimer)flushTimer=setTimeout(flush,25);
}
img.addEventListener('click',(e)=>{
 if(takesInput){const p=where(e.clientX,e.clientY);if(p)send({k:'tap',x:p.x,y:p.y});reveal();return;}
 home.hidden=false;clearTimeout(homeTimer);homeTimer=setTimeout(()=>{if(!img.hidden)home.hidden=true;},3000);
});
// The panel moves the pointer to where a finger lands, then turns the drag
// into wheel steps: a pointer move therefore starts a new gesture.
addEventListener('pointermove',()=>{moving=null;},{passive:true});
addEventListener('wheel',(e)=>{
 if(!takesInput||img.hidden||e.target.closest('#dock'))return;
 e.preventDefault();
 const now=performance.now();
 if(!moving||now-lastWheel>300){
  const p=where(e.clientX,e.clientY);
  if(!p){moving=null;return;}
  gesture=(gesture+1)%1000000000;
  moving={g:gesture,x:p.x,y:p.y,w:p.w,h:p.h,sx:0,sy:0,swiped:false};
  reveal();
 }
 lastWheel=now;
 const unit=e.deltaMode===1?16:(e.deltaMode===2?innerHeight:1);
 // A wheel is the page's movement; the finger moved the other way.
 const dx=-e.deltaX*unit/moving.w, dy=-e.deltaY*unit/moving.h;
 moving.sx+=dx;moving.sy+=dy;
 send({k:'move',g:moving.g,x:moving.x,y:moving.y,dx,dy});
 if(!moving.swiped&&Math.abs(moving.sx)>=SWIPE&&Math.abs(moving.sx)>1.5*Math.abs(moving.sy)){
  moving.swiped=true;
  send({k:'swipe',g:moving.g,d:moving.sx<0?'left':'right',x:moving.x,y:moving.y});
 }
},{passive:false});
function clear(){stopCursor();img.hidden=true;status.hidden=false;home.hidden=false;clearTimeout(homeTimer);img.removeAttribute('src');
if(previous){URL.revokeObjectURL(previous);previous=null;}}
async function poll(){
 if(!alive)return;
 const g=generation, started=performance.now();
 let idle=false;
 try{
  const response=await fetch('/secondary-display/frame?after='+seq+'&viewer='+viewer,{cache:'no-store',signal:AbortSignal.timeout(2000)});
  if(!alive||g!==generation)return;
  takesInput=response.headers.get('X-Input')==='1';
  view=response.headers.get('X-View')||'';
  if(response.headers.get('X-Cursor')==='1'&&!img.hidden)startCursor();else if(response.headers.get('X-Cursor')!=='1')stopCursor();
  if(takesInput&&!img.hidden){home.hidden=true;clearTimeout(homeTimer);}
  if(response.headers.get('X-Frame-Stale')==='1'){idle=true;clear();}
  else if(response.status===200){
   const next=URL.createObjectURL(await response.blob());
   if(!alive||g!==generation){URL.revokeObjectURL(next);return;}
   const decoded=new Image();decoded.src=next;
   try{await decoded.decode();}catch(e){URL.revokeObjectURL(next);throw e;}
   if(!alive||g!==generation){URL.revokeObjectURL(next);return;}
   if(img.hidden)home.hidden=true;
   img.src=next;img.hidden=false;status.hidden=true;
   if(response.headers.get('X-Cursor')==='1')startCursor();
   if(takesInput){home.hidden=true;if(!shownOnce){shownOnce=true;reveal();}}
   if(previous)URL.revokeObjectURL(previous);
   previous=next;seq=Number(response.headers.get('X-Frame-Sequence'))||0;
  }else if(response.status!==204){clear();}
 }catch(e){idle=true;if(alive&&g===generation)clear();}
 paintCursor();drawDock();
 // One request/decode at a time; pace from request start, not after decoding.
 // Back off without a frame, but keep the viewer lease alive.
 if(alive&&g===generation)timer=setTimeout(poll,idle?100:Math.max(4,pollPeriod-(performance.now()-started)));
}
addEventListener('pagehide',leave);
addEventListener('pageshow',()=>{if(!document.hidden)enter();});
addEventListener('visibilitychange',()=>{if(document.hidden)leave();else enter();});
if(document.hidden)alive=false;else{poll();pairPoll();startHeartbeat();}
</script></body></html>""".encode("utf-8")


def handle(handler, bridge, post=False):
    """Called only for the two reserved paths on the loopback launcher."""
    from urllib.parse import parse_qs, urlsplit
    path = urlsplit(handler.path)
    if path.path not in (PATH, FRAME, PAIR, VIEW, INPUT, CURSOR):
        return False
    if bridge is None or not bridge.enabled():
        handler.send_error(404)
        return True
    expected = f"127.0.0.1:{handler.server.server_address[1]}"
    if (handler.headers.get("Host") != expected
            or handler.headers.get("Origin") not in (None, "http://" + expected)
            or handler.headers.get("Sec-Fetch-Site") not in (None, "same-origin", "none")):
        handler.send_error(403)
        return True
    if path.path == CURSOR:
        viewer = (parse_qs(path.query).get("viewer") or [""])[0]
        if post or not re.fullmatch(r"[a-f0-9]{32}", viewer):
            handler.send_error(403)
            return True
        claim = bridge.claim_cursor_stream(viewer)
        if claim is None:
            # EventSource retries a normally closed stream; no new viewer
            # lease or unbounded additional stream can be established here.
            handler._reply(b"retry: 250\n\n", "text/event-stream")
            return True
        try:
            handler.connection.settimeout(1.0)
            handler.send_response(200)
            handler.send_header("Content-Type", "text/event-stream")
            handler.send_header("Cache-Control", "no-store")
            handler.send_header("Connection", "close")
            handler.end_headers()
            handler.close_connection = True
            handler.wfile.write(b"retry: 150\n\n")
            previous = None
            last = 0.0
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                state = bridge.next_cursor(viewer, claim, previous)
                if state is None:
                    break
                now = time.monotonic()
                if state != previous or now - last >= 0.25:
                    handler.wfile.write(("data: " + json.dumps(state, separators=(",", ":")) + "\n\n").encode("ascii"))
                    handler.wfile.flush()
                    previous, last = state, now
        except OSError:
            pass
        finally:
            bridge.release_cursor_stream(claim)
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
            if not isinstance(payload, dict) or type(payload.get("active")) is not bool:
                raise ValueError
            valid = (bridge.renew_viewer(payload.get("id")) if payload["active"]
                     else bridge.viewer(payload.get("id"), False))
            if not valid:
                raise ValueError
        except (OSError, ValueError):
            handler.send_error(400)
            return True
        handler.send_response(204)
        handler.end_headers()
        return True
    if path.path == INPUT:
        if (not post or path.query or handler.headers.get("Origin") != "http://" + expected
                or handler.headers.get_content_type() != "application/json"
                or handler.headers.get("Transfer-Encoding")
                or len(handler.headers.get_all("Content-Length", [])) != 1):
            handler.send_error(403)
            return True
        try:
            size = int(handler.headers.get("Content-Length", "0"))
            if not 0 < size <= 4096:
                raise ValueError
            handler.connection.settimeout(2)
            payload = json.loads(handler.rfile.read(size))
            if not isinstance(payload, dict) or not isinstance(payload.get("id"), str):
                raise ValueError
            kept = bridge.queue_input(payload["id"], payload.get("events"))
        except (OSError, ValueError):
            handler.send_error(400)
            return True
        handler.send_response(204 if kept else 409)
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
        page = page.replace(b"PORTALL_POLL_FPS", str(max(30, min(60, bridge.poll_fps))).encode("ascii"))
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
        takes = "1" if bridge.takes_input() else "0"
        view = bridge.view() or ""
        cursor = "1" if bridge.cursor_enabled() else "0"
        if frame is not None:
            handler._reply(frame, "image/jpeg", {"X-Frame-Sequence": str(seq),
                                                  "X-Input": takes, "X-View": view, "X-Cursor": cursor,
                                                  "X-Content-Type-Options": "nosniff"})
        else:
            handler.send_response(204)
            handler.send_header("Cache-Control", "no-store")
            handler.send_header("X-Frame-Stale", "1" if stale else "0")
            handler.send_header("X-Input", takes)
            handler.send_header("X-View", view)
            handler.send_header("X-Cursor", cursor)
            handler.end_headers()
    return True
