# SPDX-License-Identifier: MIT
"""Manage the independently built UxPlay reference on the selected panel.
No upstream code is imported or linked. Loopback-only control and frame relay.
"""
import atexit
import json
import os
import pathlib
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.request
from airplay_lab.service import route_source,select_lan

PATH="/airplay-native"
STATE=PATH+"/state"
FRAME=PATH+"/frame"
WORKER=pathlib.Path(__file__).with_name("native_airplay_worker.py")
BASE="http://127.0.0.1:7262"
OPENER=urllib.request.build_opener(urllib.request.ProxyHandler({}))

class Receiver:
    native=True
    def __init__(self,config,route_host,sink,worker=WORKER):
        if not sink or not re.fullmatch(r"[a-zA-Z0-9 _-]{1,48}",config["name"]):
            raise ValueError("native AirPlay needs valid name and unique audio sink")
        if config.get("bind") or config.get("peer"):
            raise ValueError("native AirPlay uses automatic LAN selection; remove legacy overrides")
        self.config=config
        self.route_host=route_host
        self.sink=sink
        self.worker=pathlib.Path(worker)
        if not self.worker.is_file() or not shutil.which("uxplay"):
            raise OSError("native AirPlay worker or executable unavailable")
        self.lock=threading.RLock()
        self.process=None
        self.cleanup=None
        self.last_exit=None
        self.start_error=False
        atexit.register(self.stop)

    def enabled(self):
        with self.lock:
            if self.process is None:
                return False
            code=self.process.poll()
            if code is not None and self.last_exit is None:
                self.last_exit=code
                print(f"Native AirPlay: worker stopped with status {code}; see process diagnostic above",flush=True)
            return code is None

    def start(self):
        with self.lock:
            if self.enabled():
                return
            if self.cleanup and self.cleanup.is_alive():
                raise OSError("AirPlay is stopping; retry shortly")
            self.start_error=False
            self.last_exit=None
            print("Native AirPlay: ON request received from dashboard",flush=True)
            try:
                bind,_=select_lan(self.config,self.route_host)
                if str(route_source("224.0.0.251"))!=bind:
                    raise OSError("multicast route does not match selected panel LAN")
                env=dict(os.environ,PORTALL_AIRPLAY_EMBEDDED="1",
                         REFERENCE_NAME=self.config["name"],REFERENCE_SINK=self.sink)
                self.process=subprocess.Popen([sys.executable,"-u",str(self.worker)],
                                              env=env,start_new_session=True)
            except (OSError,ValueError):
                self.start_error=True
                print("Native AirPlay: startup request failed (LAN selection or process launch)",flush=True)
                raise OSError("native AirPlay startup failed") from None
            print("Native AirPlay: starting on selected panel LAN",flush=True)

    @staticmethod
    def _finish(process):
        try:
            process.wait(timeout=12)
        except subprocess.TimeoutExpired:
            try:os.killpg(process.pid,signal.SIGKILL)
            except ProcessLookupError:pass
            process.wait()

    def stop(self):
        with self.lock:
            process,self.process=self.process,None
            self.last_exit=None
            self.start_error=False
            if process is not None:
                print("Native AirPlay: OFF request received from dashboard",flush=True)
                if process.poll() is None:
                    try:process.terminate()
                    except ProcessLookupError:pass
                self.cleanup=threading.Thread(target=self._finish,args=(process,),daemon=True)
                self.cleanup.start()

    def state(self):
        if not self.enabled():
            return {"enabled":False,"registered":False,"pin":"","active":False}
        try:
            with OPENER.open(BASE+"/state",timeout=.4) as response:
                data=json.loads(response.read(4096))
            return {"enabled":True,"registered":bool(data["registered"]),
                    "pin":str(data["pin"])[:1024],"active":bool(data["active"]),
                    "session":bool(data.get("session")),
                    "media":data.get("media") if data.get("media") in ("video","audio","hls") else "",
                    "frame_ready":bool(data.get("frame_ready"))}
        except (OSError,ValueError,TypeError,KeyError):
            return {"enabled":True,"registered":False,"pin":"","active":False}

    def status(self):
        # No PIN, client details or raw process output in settings state.
        with self.lock:
            if self.cleanup and self.cleanup.is_alive():
                return "stopping"
            if self.start_error:
                return "error"
            if not self.enabled():
                return "error" if self.last_exit is not None else "off"
            state=self.state()
            if state["active"]:
                return "connected"
            if state["registered"]:
                return "ready"
            return "starting"

    def frame(self):
        if not self.enabled():
            return None
        try:
            with OPENER.open(BASE+"/frame",timeout=.5) as response:
                frame=response.read(2_000_001)
            if len(frame)<=2_000_000 and frame.startswith(b"\xff\xd8") and frame.endswith(b"\xff\xd9"):
                return frame
        except OSError:
            pass
        return None

PAGE="""<!doctype html><html lang="fr"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>AirPlay · Portall</title><style>
html,body{margin:0;width:100%;height:100%;overflow:hidden;background:#101827;color:white;font:22px system-ui}
main{position:fixed;inset:0;display:grid;place-items:center}
img{width:100%;height:100%;object-fit:contain}
section{position:fixed;inset:0;display:grid;place-content:center;text-align:center;background:#101827}
section[hidden],img[hidden]{display:none}
pre{font:bold clamp(44px,12vw,144px)/1.15 system-ui;letter-spacing:.14em;color:white;margin:.25em 0;white-space:pre}
a{position:fixed;right:16px;top:16px;color:#fff;padding:12px;background:#21324a;border-radius:12px;text-decoration:none}
</style><main><img id="frame" hidden alt="AirPlay"><section id="wait"><h1>AirPlay</h1>
<pre id="pin"></pre><p id="status">Connexion…</p></section><a href="/">Accueil</a></main>
<script>
const frame=document.getElementById('frame'),wait=document.getElementById('wait'),pin=document.getElementById('pin'),status=document.getElementById('status');
let active=false,busy=false,frameBusy=false;
async function state(){
 if(busy)return;busy=true;
 try{
  const r=await fetch('/airplay-native/state',{cache:'no-store'});if(!r.ok)throw Error();
  const s=await r.json();pin.textContent=s.pin||'';active=!!s.active&&!s.pin&&s.media!=='audio';
  const visible=active&&!!frame.getAttribute('src');
  wait.hidden=visible;frame.hidden=!visible;
  if(!active){const old=frame.src;frame.removeAttribute('src');if(old.startsWith('blob:'))URL.revokeObjectURL(old);}
  status.textContent=s.pin?'Saisissez ces quatre chiffres comme mot de passe AirPlay sur votre iPhone.':s.media==='audio'?'Audio AirPlay · aucune vidéo reçue':s.media==='hls'?'YouTube · chargement de la vidéo…':s.session?'Connexion établie · en attente de la vidéo…':s.registered?'En attente de connexion':'Démarrage AirPlay…';
 }catch(_){active=false;wait.hidden=false;frame.hidden=true;frame.removeAttribute('src');pin.textContent='';status.textContent='AirPlay indisponible';}
 finally{busy=false;}
}
async function picture(){
 if(!active||frameBusy)return;frameBusy=true;
 try{
  const r=await fetch('/airplay-native/frame',{cache:'no-store'});
  if(!r.ok||!active)return;
  const blob=await r.blob();if(!active)return;
  const url=URL.createObjectURL(blob),old=frame.src;
  frame.src=url;if(old.startsWith('blob:'))URL.revokeObjectURL(old);
  wait.hidden=true;frame.hidden=false;
 }catch(_){}finally{frameBusy=false;}
}
state();setInterval(state,350);setInterval(picture,67);
</script></html>"""

# Independent fallback on the selected launcher's own dashboard/saver.
# No PIN is embedded in the HTML or written to storage; only local state.
PROMPT="""<style>
#native-airplay-prompt{position:fixed;inset:0;z-index:2147483640;margin:auto;width:min(88vw,580px);max-height:88vh;box-sizing:border-box;border:1px solid #7188b5;border-radius:22px;padding:24px;background:#172238;color:#fff;text-align:center;box-shadow:0 12px 70px #0008;font:inherit}
#native-airplay-prompt::backdrop{background:#070b18bb}
#native-airplay-prompt h2{margin:0 0 16px;font-size:26px}
#native-airplay-code{font:bold clamp(44px,12vw,110px)/1.15 system-ui;letter-spacing:.14em;margin:20px 0}
#native-airplay-prompt.video{width:100vw;height:100vh;max-width:100vw;max-height:100vh;padding:0;border:0;border-radius:0;background:#101827}
#native-airplay-picture{width:100%;height:100%;object-fit:contain;display:block}
#native-airplay-picture[hidden],#native-airplay-copy[hidden]{display:none}
</style><dialog id="native-airplay-prompt" aria-labelledby="native-airplay-title">
<div id="native-airplay-copy"><h2 id="native-airplay-title">AirPlay · Portall</h2>
<p id="native-airplay-hint"></p><div id="native-airplay-code"></div></div>
<img id="native-airplay-picture" hidden alt="AirPlay">
</dialog><script>
(()=>{
 const dialog=document.getElementById('native-airplay-prompt'), code=document.getElementById('native-airplay-code');
 const fr=(navigator.language||'').toLowerCase().startsWith('fr');
 const hint=document.getElementById('native-airplay-hint'),picture=document.getElementById('native-airplay-picture'),copy=document.getElementById('native-airplay-copy');
 let busy=false,frameBusy=false,video=false;
 function clearPicture(){
  const old=picture.src;picture.removeAttribute('src');if(old.startsWith('blob:'))URL.revokeObjectURL(old);
  picture.hidden=true;copy.hidden=false;dialog.classList.remove('video');
 }
 function hide(){video=false;clearPicture();if(dialog.open)dialog.close();code.textContent='';}
 async function refresh(){
  if(busy)return;busy=true;
  try{
   const r=await fetch('/airplay-native/state',{cache:'no-store',credentials:'same-origin'});
   if(!r.ok){hide();return;}
   const s=await r.json(),hasPin=/^[0-9]{4}$/.test(s.pin||'');
   if(!s.enabled||!(hasPin||s.session||s.active)){hide();return;}
   video=!!s.active&&!hasPin&&s.media!=='audio';
   if(!video)clearPicture();
   code.textContent=hasPin?s.pin:'';
   hint.textContent=hasPin?(fr?'Saisissez ce code comme mot de passe AirPlay sur votre iPhone.':'Enter this code on your iPhone.'):
      s.media==='audio'?(fr?'Audio AirPlay · aucune vidéo reçue':'AirPlay audio · no video received'):
      s.media==='hls'?(fr?'YouTube · chargement de la vidéo…':'YouTube · loading video…'):
      (fr?'Connexion établie · en attente de la vidéo…':'Connected · waiting for video…');
   if(!dialog.open)dialog.showModal();
  }catch(_){hide();}finally{busy=false;}
 }
 async function draw(){
  if(!video||frameBusy)return;frameBusy=true;
  try{
   const r=await fetch('/airplay-native/frame',{cache:'no-store'});
   if(!r.ok||!video)return;
   const blob=await r.blob();if(!video)return;
   const old=picture.src;picture.src=URL.createObjectURL(blob);
   if(old.startsWith('blob:'))URL.revokeObjectURL(old);
   picture.hidden=false;copy.hidden=true;dialog.classList.add('video');
  }catch(_){}finally{frameBusy=false;}
 }
 dialog.addEventListener('cancel',e=>e.preventDefault());
 refresh();setInterval(refresh,350);setInterval(draw,67);
})();
</script>"""
