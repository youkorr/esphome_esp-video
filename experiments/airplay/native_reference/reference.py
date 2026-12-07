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
NAME_PATTERN = re.compile(r"[A-Za-z0-9 _-]{1,48}")
# The 1.71 reference prints eight rows of four monospace digits.
# Retain the displayed art, not the upstream font or source.
PIN_ROW = re.compile(r" {10}[ 8dbPY o\".]{52}")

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
        self.rows=[]
        self.pin=""
        self.until=0
        self.active=False
        self.registered=False
        self.frame=None
        self.seq=0
        self.last_frame=0

    def line(self,line):
        line=line.rstrip("\r\n")
        with self.lock:
            if PIN_ROW.fullmatch(line):
                self.rows.append(line)
                if len(self.rows)==8:
                    self.pin="\n".join(self.rows)
                    self.until=self.clock()+PIN_TTL
                    self.rows.clear()
                return
            self.rows.clear()
            if 'register_dnssd: advertised AirPlay service' in line:
                self.registered=True
                print("Native reference: UxPlay reports DNS-SD registration",flush=True)
            if any(marker in line for marker in ("dnssd_register_raop failed","dnssd_register_airplay failed","No DNS-SD Server found","kDNSServiceErr_NameConflict","Could not initialize dnssd library")):
                print("Native reference: UxPlay DNS-SD registration error",flush=True)
            if "registered new client:" in line:
                self.pin=""
            if "raop_rtp_mirror starting mirroring" in line or "ct=" in line and "audioFormat=" in line:
                self.pin=""
                self.active=True
            if ("Open connections: 0" in line or "lost connection with client" in line
                    or "raop_rtp_mirror stopping" in line):
                self.pin=""
                self.active=False

    def snapshot(self):
        with self.lock:
            if self.pin and self.clock()>=self.until:
                self.pin=""
            return {"name":self.name,"pin":self.pin,"active":self.active,"registered":self.registered}

    def push(self,frame):
        with self.lock:
            self.frame=frame
            self.seq+=1
            self.last_frame=self.clock()

def jpeg_frames(stream,limit=2_000_000):
    data=bytearray()
    while chunk:=stream.read(65536):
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
    # The CI bridge override is for a dedicated, isolated network only.
    # An installed add-on uses the automatic default route.
    override=os.environ.get("REFERENCE_TEST_INTERFACE")
    if override:
        if not re.fullmatch(r"[a-zA-Z0-9_.-]{1,15}",override) or override=="lo":
            raise RuntimeError("invalid test interface")
        addresses=json.loads(subprocess.check_output(["ip","-j","-4","addr","show","dev",override]))
        if len(addresses)!=1 or not addresses[0].get("addr_info"):
            raise RuntimeError("test interface has no IPv4 address")
        return override
    routes=json.loads(subprocess.check_output(["ip","-j","-4","route","show","default"]))
    if not routes:
        raise RuntimeError("no IPv4 default route")
    best=min(int(r.get("metric",0)) for r in routes)
    choices={r.get("dev") for r in routes if int(r.get("metric",0))==best}
    if len(choices)!=1:
        raise RuntimeError("ambiguous default route")
    iface=choices.pop()
    if not iface or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,15}",iface) or iface=="lo":
        raise RuntimeError("invalid LAN interface")
    return iface

def run():
    config=pathlib.Path("/data/options.json")
    name=json.loads(config.read_text()).get("name","Portall-reference") if config.exists() else os.environ.get("REFERENCE_NAME","Portall-reference")
    if not NAME_PATTERN.fullmatch(name):
        raise ValueError("invalid receiver name")
    state=State(name)
    children=[]
    done=threading.Event()
    for sig in (signal.SIGTERM,signal.SIGINT):
        signal.signal(sig,lambda *_:done.set())
    env=dict(os.environ,HOME="/tmp/portall-reference",UXPLAYRC="/dev/null")
    pathlib.Path(env["HOME"]).mkdir(mode=0o700,exist_ok=True)
    def spawn(args,**kw):
        child=subprocess.Popen(args,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,**kw)
        children.append(child)
        return child
    def wait_ready(predicate,seconds=8):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            if predicate():
                return
            if any(child.poll() is not None for child in children):
                raise RuntimeError("reference service exited during startup")
            time.sleep(.1)
        raise RuntimeError("reference startup deadline")
    server=None
    try:
        iface=lan_interface()
        # This is a private container D-Bus instance; never touch host D-Bus.
        pathlib.Path("/run/dbus").mkdir(exist_ok=True)
        subprocess.run(["dbus-uuidgen","--ensure=/etc/machine-id"],check=True)
        spawn(["dbus-daemon","--system","--nofork","--nopidfile"])
        wait_ready(lambda:pathlib.Path("/run/dbus/system_bus_socket").exists())
        avahi=pathlib.Path("/tmp/portall-avahi.conf")
        avahi.write_text("[server]\nuse-ipv4=yes\nuse-ipv6=no\nallow-interfaces="+iface+
                         "\nuse-iff-running=no\nenable-dbus=yes\ndisallow-other-stacks=no\n[wide-area]\nenable-wide-area=no\n[publish]\ndisable-publishing=no\ndisable-user-service-publishing=no\npublish-addresses=yes\npublish-hinfo=no\npublish-workstation=no\n")
        avahi_process=subprocess.Popen(["avahi-daemon","--no-chroot","--debug","--file="+str(avahi)],
            env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,errors="replace")
        children.append(avahi_process)
        def read_avahi():
            # Only startup/interface diagnostics, never remote service names.
            for line in avahi_process.stdout:
                if ("Joining mDNS multicast group on interface "+iface+"." in line
                    or "New relevant interface "+iface+"." in line
                    or "Network interface enumeration completed" in line
                    or "Server startup complete" in line
                    or "Failed to" in line and "socket" in line):
                    print("Avahi:",line.strip(),flush=True)
        threading.Thread(target=read_avahi,daemon=True).start()
        wait_ready(lambda:subprocess.run(["avahi-daemon","--check"],env=env,
            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode==0
            and pathlib.Path("/run/avahi-daemon/socket").exists())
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
        # Private sound sink for native audio negotiation; not routed to P4 yet.
        env["PULSE_RUNTIME_PATH"]="/tmp/portall-reference/pulse"
        pathlib.Path(env["PULSE_RUNTIME_PATH"]).mkdir(mode=0o700,exist_ok=True)
        spawn(["pulseaudio","--daemonize=no","--exit-idle-time=-1","--disallow-exit","-n",
               "-L","module-native-protocol-unix","-L","module-null-sink sink_name=reference_audio"])
        env["PULSE_SINK"]="reference_audio"
        wait_ready(lambda:subprocess.run(["pactl","info"],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode==0)
        server=local_server(state)
        ux=subprocess.Popen(["stdbuf","-oL","-eL","uxplay","-n",name,"-nh","-pin","-p",str(AIRPLAY_PORT),
                             "-s",f"{WIDTH}x{HEIGHT}@30","-fps","30","-vs","ximagesink","-fs",
                             "-as","pulsesink","-nofreeze","-d"],env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                            text=True,errors="replace")
        children.append(ux)
        def read_ux():
            for line in ux.stdout:
                state.line(line)
        threading.Thread(target=read_ux,daemon=True).start()
        capture=subprocess.Popen(["ffmpeg","-nostdin","-loglevel","error","-f","x11grab","-framerate",str(FPS),
            "-video_size",f"{WIDTH}x{HEIGHT}","-i",env["DISPLAY"],"-an","-c:v","mjpeg","-q:v","5",
            "-f","image2pipe","pipe:1"],env=env,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
        children.append(capture)
        def read_frames():
            for frame in jpeg_frames(capture.stdout):
                state.push(frame)
        threading.Thread(target=read_frames,daemon=True).start()
        wait_ready(lambda:state.seq>0 and state.snapshot()["registered"],seconds=20)
        print(f"Native reference started on {iface}; local viewer http://127.0.0.1:{VIEW_PORT}/",flush=True)
        print("Trusted LAN only; stop reference when not testing. Audio stays in the private sink.",flush=True)
        while not done.wait(.5):
            if any(child.poll() is not None for child in children):
                raise RuntimeError("reference child exited; stopping all services")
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
