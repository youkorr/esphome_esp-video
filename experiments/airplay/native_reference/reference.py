#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Standalone reference receiver; the independent UxPlay binary owns AirPlay.
Never forward receiver logs, client IDs, public keys or PINs to the journal.
Only the local Portall browser can read the diagnostic page.
"""
import contextlib
import http.server
import json
import os
import pathlib
import re
import signal
import socket
import subprocess
import threading
import time

WIDTH, HEIGHT, FPS = 1280, 720, 15
VIEW_PORT = 7262
AIRPLAY_PORT = 35000
PIN_TTL = 120
# Report only fixed protocol stage names, never request bodies, URL queries,
# client identifiers or keys. Keep a last-stage breadcrumb for native crashes.
RTSP_STAGE = re.compile(r"Handling request (GET|POST|OPTIONS|SETUP|RECORD|FLUSH|TEARDOWN|GET_PARAMETER|SET_PARAMETER) with URL (\S+)")
STAGE_PATHS = {"/info","/pair-pin-start","/pair-setup-pin","/pair-setup",
               "/pair-verify","/fp-setup","/feedback","/audioMode","/server-info",
               "/reverse","/play","/stop","/action","/playback-info","/scrub","/rate"}
NAME_PATTERN = re.compile(r"[A-Za-z0-9 _-]{1,48}")
# Pinned UxPlay 1.74 emits a dedicated native PIN event after the art.
# Consume its private stdout; never print the event or persist the code.
PIN_EVENT = re.compile(r'\*\*\* CLIENT MUST NOW ENTER PIN = "([0-9]{4})" AS AIRPLAY PASSWORD')

PAGE = """<!doctype html><html lang="fr"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Portall — test AirPlay natif</title>
<style>body{margin:0;background:#101827;color:white;font:22px system-ui}
main{position:fixed;inset:0;display:grid;place-items:center}
img{width:100%;height:100%;object-fit:contain}
section{position:fixed;inset:0;display:grid;place-content:center;text-align:center;background:#101827}
section[hidden],img[hidden]{display:none}
pre{font:clamp(7px,1.3vw,20px)/1.1 monospace;white-space:pre;color:white}
small{color:#cbd5e1}</style>
<main><img id="video" hidden alt="Vidéo AirPlay"><section id="waiting">
<h1 id="title">AirPlay · référence</h1><pre id="pin"></pre>
<p id="status">Sélectionnez Portall-reference sur votre iPhone.</p>
<small>Test natif indépendant · vidéo locale</small></section></main>
<script>
const status=document.querySelector('#status'),pin=document.querySelector('#pin'),
waiting=document.querySelector('#waiting'),video=document.querySelector('#video');
let busy=false,showing=false;
async function refresh(){
 if(busy)return;busy=true;
 try{
  const response=await fetch('/state',{cache:'no-store'});
  if(!response.ok)throw Error();
  const data=await response.json();pin.textContent=data.pin||'';
  const visible=data.active&&!data.pin;
  if(visible!==showing){
   showing=visible;video.hidden=!visible;waiting.hidden=visible;
   if(visible)video.src='/video';else video.removeAttribute('src');
  }
  status.textContent=data.pin?'Saisissez ce code sur votre iPhone.':
   data.active?'Connexion AirPlay':'Sélectionnez '+data.name+' sur votre iPhone.';
 }catch(_){showing=false;video.hidden=true;waiting.hidden=false;video.removeAttribute('src');pin.textContent='';status.textContent='Récepteur indisponible';}
 finally{busy=false;}
}
refresh();setInterval(refresh,500);
</script></html>"""

class State:
    def __init__(self,name,clock=time.monotonic):
        self.name=name
        self.clock=clock
        self.lock=threading.Lock()
        self.pin=""
        self.until=0
        self.active=False
        self.media=""
        self.negotiating_until=0
        self.frame_reported=False
        self.registered=False
        self.frame=None
        self.seq=0
        self.last_frame=0
        self.last_stage="startup"
        self.video_id=""
        self.pending_video_id=""
        self.pending_video_until=0

    def line(self,line):
        line=line.rstrip("\r\n")
        with self.lock:
            request=RTSP_STAGE.fullmatch(line)
            if request:
                method,path=request.groups()
                path=path.split("?",1)[0]
                stage=method+" "+(path if path in STAGE_PATHS else "other")
                if stage != self.last_stage:
                    self.last_stage=stage
                    print("Native AirPlay: protocol stage "+stage,flush=True)
            match=PIN_EVENT.fullmatch(line)
            if match:
                self.pin=match.group(1)
                self.until=self.clock()+PIN_TTL
                print("Native AirPlay: pairing code ready for local display",flush=True)
                return
            if 'register_dnssd: advertised AirPlay service' in line:
                self.registered=True
                print("Native reference: UxPlay reports DNS-SD registration",flush=True)
            if any(marker in line for marker in ("dnssd_register_raop failed","dnssd_register_airplay failed","No DNS-SD Server found","kDNSServiceErr_NameConflict","Could not initialize dnssd library")):
                print("Native reference: UxPlay DNS-SD registration error",flush=True)
            if "client sent PAIR-PIN-START request" in line:
                print("Native AirPlay: pairing request received",flush=True)
            if "registered new client:" in line or "Client authentication success" in line:
                self.pin=""
                self.negotiating_until=self.clock()+25
                print("Native AirPlay: client authenticated; waiting for media",flush=True)
            if "Portall HLS session authorized" in line:
                self.negotiating_until=self.clock()+25
                print("Native AirPlay: YouTube session authorized",flush=True)
            meta=re.fullmatch(r"Portall YouTube metadata: ([A-Za-z0-9_-]{11}|none)",line)
            if meta:
                self.video_id=""
                self.pending_video_id="" if meta.group(1)=="none" else meta.group(1)
                self.pending_video_until=self.clock()+20
                return
            if "on_video_play: location =" in line:
                self.video_id=(self.pending_video_id if self.clock()<self.pending_video_until else "")
                self.pending_video_id=""
                self.pending_video_until=0
                print("Native AirPlay: "+("explicit YouTube video ID available" if self.video_id else "no explicit YouTube video ID; retaining HLS"),flush=True)
                self.pin=""
                self.active=True
                self.media="hls"
                self.frame_reported=False
                print("Native AirPlay: direct HLS playback requested",flush=True)
            elif "on_video_stop" in line or "hls video has sent EOS" in line or "video_reset: type = HLS_Shutdown" in line:
                if self.media=="hls":
                    self.video_id=self.pending_video_id=""
                    self.pending_video_until=0
                    self.active=False
                    self.media=""
                    self.frame=None
                    self.negotiating_until=self.clock()+5
                    print("Native AirPlay: direct HLS playback ended",flush=True)
            elif "raop_rtp_mirror starting mirroring" in line or "Mirroring initialized successfully" in line:
                self.video_id=self.pending_video_id=""
                self.pending_video_until=0
                self.pin=""
                if self.media!="video":
                    print("Native AirPlay: mirroring stream requested",flush=True)
                    self.frame_reported=False
                self.media="video"
                self.active=True
            elif "ct=" in line and "audioFormat=" in line:
                self.pin=""
                if not self.active:
                    self.media="audio"
                    print("Native AirPlay: audio stream requested",flush=True)
                self.active=True
            if ("Open connections: 0" in line or "lost connection with client" in line) and self.media!="hls":
                # The sender can close the initial RTSP connection while
                # its password dialog is open, then reconnect for pair-setup.
                # A pending code is not a media session. Keep it until expiry,
                # a replacement code, successful pairing or receiver shutdown.
                if self.active:
                    print("Native AirPlay: media session ended",flush=True)
                    self.negotiating_until=0
                self.active=False
                self.media=""
                self.frame_reported=False
                self.frame=None
            elif "video_reset: type = RTP_Shutdown" in line or "raop_rtp_mirror stopping" in line:
                # A renderer reset can happen during a stream transition.
                if self.media=="video":
                    self.media=""
                    self.active=False
                    self.negotiating_until=self.clock()+8

    def snapshot(self):
        with self.lock:
            if self.pin and self.clock()>=self.until:
                self.pin=""
            return {"name":self.name,"pin":self.pin,"active":self.active,"registered":self.registered,
                    "session":bool(self.pin or self.active or self.clock()<self.negotiating_until),
                    "media":self.media,
                    "video_id":self.video_id if self.active and self.media=="hls" and not self.pin else "",
                    "frame_ready":bool(self.active and self.media in ("video","hls") and self.frame
                                       and self.clock()-self.last_frame<3)}

    def push(self,frame):
        with self.lock:
            self.frame=frame
            self.seq+=1
            self.last_frame=self.clock()
            if self.active and self.media in ("video","hls") and not self.frame_reported:
                self.frame_reported=True
                print("Native AirPlay: local JPEG capture available",flush=True)

def jpeg_frames(stream,limit=2_000_000):
    data=bytearray()
    # BufferedReader.read(n) can wait for 64 KiB even when several small
    # JPEGs are already available (e.g. an idle or mostly black X display).
    read=getattr(stream,"read1",stream.read)
    while chunk:=read(65536):
        data.extend(chunk)
        while True:
            start=data.find(b"\xff\xd8")
            if start<0:
                data[:]=data[-1:]
                break
            if start:
                del data[:start]
            end=data.find(b"\xff\xd9",2)
            if end<0:
                if len(data)>limit:
                    data.clear()
                break
            frame=bytes(data[:end+2])
            del data[:end+2]
            if len(frame)<=limit:
                yield frame

def local_server(state):
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self,*args):
            pass
        def do_GET(self):
            if (self.headers.get("Host")!=f"127.0.0.1:{VIEW_PORT}"
                or self.headers.get("Sec-Fetch-Site") not in (None,"same-origin","none")):
                self.send_error(403)
                return
            if self.path=="/video":
                self.send_response(200)
                self.send_header("Content-Type","multipart/x-mixed-replace; boundary=frame")
                self.send_header("Cache-Control","no-store")
                self.end_headers()
                self.connection.settimeout(3)
                seen=-1
                try:
                    while state.snapshot()["active"]:
                        with state.lock:
                            frame,seq=state.frame,state.seq
                        if frame and seq!=seen:
                            self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "+
                                             str(len(frame)).encode()+b"\r\n\r\n"+frame+b"\r\n")
                            seen=seq
                        time.sleep(.025)
                except OSError:
                    pass
                return
            if self.path=="/":
                body,mime=PAGE.encode(),"text/html; charset=utf-8"
            elif self.path=="/state":
                body,mime=json.dumps(state.snapshot()).encode(),"application/json"
            elif self.path=="/frame":
                with state.lock:
                    body=(state.frame if state.active and state.media in ("video","hls") and not state.pin
                          and state.clock()-state.last_frame<3 else None)
                if body is None:
                    self.send_error(404)
                    return
                mime="image/jpeg"
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type",mime)
            self.send_header("Content-Length",str(len(body)))
            self.send_header("Cache-Control","no-store")
            self.send_header("Content-Security-Policy","default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'")
            self.send_header("X-Content-Type-Options","nosniff")
            self.end_headers()
            self.wfile.write(body)
    server=http.server.ThreadingHTTPServer(("127.0.0.1",VIEW_PORT),Handler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    return server

def lan_interface():
    # Use the actual default route, not a user-entered address.
    # Match the upstream mDNS responder's IPv4 multicast route selection.
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as route:
        route.connect(("224.0.0.251",5353))
        source=route.getsockname()[0]
    import ipaddress
    ip=ipaddress.IPv4Address(source)
    if not any(ip in ipaddress.IPv4Network(n) for n in
               ("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16")):
        raise RuntimeError("mDNS default route is not a private IPv4 LAN")
    addresses=json.loads(subprocess.check_output(["ip","-j","-4","addr","show"]))
    matches=[i["ifname"] for i in addresses
             if any(a.get("local")==source for a in i.get("addr_info",[]))]
    if len(matches)!=1 or matches[0]=="lo":
        raise RuntimeError("no unique multicast interface")
    return matches[0]


# Classify errors without exposing raw UxPlay logs, client addresses,
# keys, passwords or PINs. The process name and exit status are always logged.
ERROR_MARKERS=(
    ("resource temporarily unavailable","resource unavailable"),
    ("cannot allocate memory","out of memory"),
    ("out of memory","out of memory"),
    ("permission denied","permission denied"),
    ("address already in use","port already in use"),
    ("cannot open display","cannot open X display"),
    ("unable to open display","cannot open X display"),
    ("failed to open display","cannot open X display"),
    ("no element","missing GStreamer element"),
    ("no such element","missing GStreamer element"),
    ("not-negotiated","GStreamer negotiation failed"),
    ("internal data stream error","GStreamer stream error"),
    ("error initializing","initialization failed"),
    ("failed to configure","configuration failed"),
    ("broken pipe","broken pipe"),
    ("connection refused","connection refused"),
    ("segmentation fault","segmentation fault"),
    ("assertion","assertion failure"),
    ("xio:","X server connection lost"),
)
def diagnostic_kind(line):
    lower=line.lower()
    # Report this fixed assertion without forwarding raw native logs.
    if "assertion" in lower and "lang_system.empty" in lower:
        return "HLS language preference missing"
    return next((label for needle,label in ERROR_MARKERS if needle in lower),None)

def run():
    embedded=os.environ.get("PORTALL_AIRPLAY_EMBEDDED")=="1"
    config=pathlib.Path("/data/options.json")
    name=(os.environ.get("REFERENCE_NAME","Portall") if embedded else
          json.loads(config.read_text()).get("name","Portall-reference") if config.exists()
          else os.environ.get("REFERENCE_NAME","Portall-reference"))
    if not NAME_PATTERN.fullmatch(name):
        raise ValueError("invalid receiver name")
    state=State(name)
    children=[]
    names={}
    done=threading.Event()
    for sig in (signal.SIGTERM,signal.SIGINT):
        signal.signal(sig,lambda *_:done.set())
    env=dict(os.environ,UXPLAYRC="/dev/null")
    # HLS initialization in UxPlay requires a nonempty language choice.
    # LANGUAGE is a preference list, not an installed libc locale.
    if not env.get("LANGUAGE","").strip():
        env["LANGUAGE"]="fr:en" if env.get("LANG","").lower().startswith("fr") else "en:fr"
    if not embedded:
        env["HOME"]="/tmp/portall-reference"
        pathlib.Path(env["HOME"]).mkdir(mode=0o700,exist_ok=True)
    def track(child,name,diagnostic_stream=None):
        children.append(child)
        names[child]=name
        print(f"Native AirPlay: started {name}",flush=True)
        if diagnostic_stream is not None:
            def drain():
                seen=set()
                for line in diagnostic_stream:
                    if isinstance(line,bytes):
                        line=line.decode("utf-8","replace")
                    label=diagnostic_kind(line)
                    if label and label not in seen:
                        seen.add(label)
                        print(f"Native AirPlay: {name}: {label}",flush=True)
            threading.Thread(target=drain,daemon=True).start()
        return child
    def spawn(args,**kw):
        child=subprocess.Popen(args,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,**kw)
        return track(child,args[0],child.stderr)
    def failed():
        return [(child,names[child],child.poll()) for child in children if child.poll() is not None]
    def failure_message(exits):
        return ", ".join(f"{name} exited with status {code}" for _,name,code in exits)
    def wait_ready(predicate,seconds=8):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            if predicate():
                return
            exits=failed()
            if exits:
                raise RuntimeError("Native AirPlay startup: "+failure_message(exits))
            time.sleep(.1)
        raise RuntimeError("reference startup deadline")
    server=None
    try:
        iface=lan_interface()
        # UxPlay 1.74 owns its mDNS socket directly. No Avahi or system
        # D-Bus daemon is required for DNS-SD; do not start either service.
        print(f"Native reference: internal mDNS on route {iface}",flush=True)
        # Allocate an isolated X display; never use the host desktop.
        read_fd,write_fd=os.pipe()
        try:
            xvfb=spawn(["Xvfb","-displayfd",str(write_fd),"-screen","0",f"{WIDTH}x{HEIGHT}x24","-nolisten","tcp"],pass_fds=(write_fd,))
            os.close(write_fd)
            write_fd=-1
            import select
            if not select.select([read_fd],[],[],8)[0]:
                raise RuntimeError("Xvfb startup deadline")
            display=os.read(read_fd,16).decode().strip()
            if not display.isdigit():
                raise RuntimeError("invalid X display")
            env["DISPLAY"]=":"+display
        finally:
            os.close(read_fd)
            if write_fd>=0:os.close(write_fd)
        spawn(["openbox","--sm-disable"])
        if embedded:
            # Use only the selected sender's existing PulseAudio sink. Never
            # fall back to another panel's default output.
            sink=os.environ["REFERENCE_SINK"]
            if not re.fullmatch(r"portall_[a-zA-Z0-9_]{1,32}",sink):
                raise RuntimeError("invalid selected audio sink")
            def sink_ready():
                result=subprocess.run(["pactl","list","short","sinks"],env=env,
                    capture_output=True,text=True,timeout=2)
                return result.returncode==0 and any(
                    len(fields:=line.split())>=2 and fields[1]==sink
                    for line in result.stdout.splitlines())
            wait_ready(sink_ready,seconds=8)
            env["PULSE_SINK"]=sink
        else:
            env["PULSE_RUNTIME_PATH"]="/tmp/portall-reference/pulse"
            pathlib.Path(env["PULSE_RUNTIME_PATH"]).mkdir(mode=0o700,exist_ok=True)
            spawn(["pulseaudio","--daemonize=no","--exit-idle-time=-1","--disallow-exit","-n",
                   "-L","module-native-protocol-unix","-L","module-null-sink sink_name=reference_audio"])
            env["PULSE_SINK"]="reference_audio"
            wait_ready(lambda:subprocess.run(["pactl","info"],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode==0)
        server=local_server(state)
        ux=subprocess.Popen(["stdbuf","-oL","-eL","uxplay","-n",name,"-nh","-pw","-hls","3","-p",str(AIRPLAY_PORT),
                             "-s",f"{WIDTH}x{HEIGHT}@30","-fps","30","-vs","ximagesink","-fs",
                             "-as","pulsesink","-nofreeze","-d","1"],env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                            text=True,errors="replace")
        track(ux,"UxPlay")
        def read_ux():
            seen=set()
            for line in ux.stdout:
                state.line(line)
                label=diagnostic_kind(line)
                if label and label not in seen:
                    seen.add(label)
                    print(f"Native AirPlay: UxPlay: {label}",flush=True)
        threading.Thread(target=read_ux,daemon=True).start()
        def start_capture():
            # The shared HA host already runs Chromium and Portall senders.
            # Avoid FFmpeg's automatic per-core encoder/filter thread pools.
            capture=subprocess.Popen(["ffmpeg","-nostdin","-loglevel","error","-filter_threads","1",
                "-f","x11grab","-framerate",str(FPS),"-video_size",f"{WIDTH}x{HEIGHT}",
                "-i",env["DISPLAY"],"-an","-c:v","mjpeg","-threads","1","-q:v","5",
                "-f","image2pipe","pipe:1"],env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
            track(capture,"FFmpeg capture",capture.stderr)
            def read_frames():
                for frame in jpeg_frames(capture.stdout):
                    state.push(frame)
            threading.Thread(target=read_frames,daemon=True).start()
            return capture
        capture=start_capture()
        capture_retries=0
        wait_ready(lambda:state.seq>0 and state.snapshot()["registered"],seconds=20)
        print(f"Native reference started on {iface}; local viewer http://127.0.0.1:{VIEW_PORT}/",flush=True)
        print("Trusted LAN only; stop receiver when not testing.",flush=True)
        while not done.wait(.5):
            exits=failed()
            if exits and all(child is capture for child,_,_ in exits) and capture_retries<2:
                # A failed capture is recoverable without invalidating the
                # receiver/PIN. Never restart UxPlay silently or lose pairing.
                print("Native AirPlay: "+failure_message(exits)+"; retry capture",flush=True)
                children.remove(capture)
                names.pop(capture,None)
                capture.wait()
                with state.lock:
                    state.frame=None
                capture_retries+=1
                if done.wait(.5):
                    break
                capture=start_capture()
            elif exits:
                with state.lock:
                    stage=state.last_stage
                raise RuntimeError("Native AirPlay: "+failure_message(exits)+
                                   "; last protocol stage "+stage+"; stopping receiver")
    finally:
        if server:
            server.shutdown()
            server.server_close()
        for child in reversed(children):
            if child.poll() is None:
                child.terminate()
        for child in reversed(children):
            with contextlib.suppress(subprocess.TimeoutExpired):
                child.wait(timeout=2)
            if child.poll() is None:
                child.kill()
                child.wait()

if __name__=="__main__":
    run()
