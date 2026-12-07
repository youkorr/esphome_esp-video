"""Private local pairing dashboard for the controlled AirPlay lab.

Standalone loopback page, not yet wired to Portall's launcher. The PIN is
only shown to the local UI, not in logs, not to the LAN sender.
"""
import argparse
import html
import http.server
import json
import threading
import urllib.parse

from .control import serve
from .enrollment import Enrollment,KeyStore

PAGE = """<!doctype html><html lang="fr"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Portall — AirPlay Lab</title><style>
*{box-sizing:border-box}body{margin:0;background:#10131f;color:#f6f7ff;font:20px system-ui}
main{max-width:760px;margin:6vh auto;padding:24px}section{background:#20263a;border-radius:20px;padding:24px}
h1{font-size:30px}small,p{color:#b8c5dd}#pin{font-size:clamp(32px,8vw,72px);font-weight:700;letter-spacing:.07em;margin:24px 0}
button{border:0;border-radius:12px;padding:16px;margin:6px;color:white;background:#49338c;font:inherit;min-height:56px}
#close{background:#354275}#forget{background:#8a304e}button:disabled{opacity:.5}
</style><main><h1>AirPlay — laboratoire</h1><section><p>Appairage HAP de test</p>
<div id="pin">—</div><p id="status"></p><button id="open">Autoriser un appareil</button>
<button id="close">Annuler</button><button id="forget">Oublier les appareils</button>
<p><small>La recopie iPhone et la réception multimédia ne sont pas encore disponibles.</small></p>
</section></main><script>
const pin=document.querySelector('#pin'),status=document.querySelector('#status');
const buttons=Array.from(document.querySelectorAll('button'));
let busy=false;
async function read(action){
 if(busy)return;busy=true;
 buttons.forEach(button=>button.disabled=true);
 try{
  const response=await fetch('/pairing',action?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action})}:{cache:'no-store'});
  if(!response.ok)throw Error('request');
  const data=await response.json();pin.textContent=data.pin||'—';
  status.textContent=(data.pin?data.remaining+' s · '+data.attempts+' tentative(s) · ':'')+data.peers+' appareil(s) autorisé(s)';
 }catch(_){pin.textContent='—';status.textContent='Récepteur indisponible';}
 finally{busy=false;buttons.forEach(button=>button.disabled=false);}
}
document.querySelector('#open').onclick=()=>read('open');
document.querySelector('#close').onclick=()=>read('close');
document.querySelector('#forget').onclick=()=>{if(confirm('Oublier tous les appareils autorisés ?'))read('forget');};
read();setInterval(()=>read(),1000);
</script></html>"""


def start_panel(enrollment,port=7261):
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self,*args):
            pass
        def permitted(self,post=False):
            expected=f"127.0.0.1:{self.server.server_address[1]}"
            return (self.headers.get("Host")==expected
                    and self.headers.get("Sec-Fetch-Site") in (None,"same-origin","none")
                    and self.headers.get("Origin") in (None,"http://"+expected)
                    and (not post or self.headers.get("Origin")=="http://"+expected))
        def respond(self,body,mime):
            self.send_response(200)
            self.send_header("Content-Type",mime)
            self.send_header("Content-Length",str(len(body)))
            self.send_header("Cache-Control","no-store")
            self.send_header("X-Content-Type-Options","nosniff")
            self.send_header("Content-Security-Policy","default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'")
            self.end_headers()
            self.wfile.write(body)
        def state(self):
            self.respond(json.dumps(enrollment.status()).encode(),"application/json")
        def do_GET(self):
            if not self.permitted():
                self.send_error(403)
            elif self.path=="/":
                self.respond(PAGE.encode(),"text/html; charset=utf-8")
            elif self.path=="/pairing":
                self.state()
            else:
                self.send_error(404)
        def do_POST(self):
            if not self.permitted(True) or self.path!="/pairing":
                self.send_error(403);return
            if (self.headers.get_content_type()!="application/json" or self.headers.get("Transfer-Encoding")
                    or len(self.headers.get_all("Content-Length",[]))!=1):
                self.send_error(400);return
            try:
                n=int(self.headers["Content-Length"])
                if not 0<n<=128:
                    raise ValueError
                self.connection.settimeout(2)
                data=json.loads(self.rfile.read(n))
                if not isinstance(data,dict) or set(data)!={"action"}:
                    raise ValueError
                action=data["action"]
                if action=="open": enrollment.open()
                elif action=="close": enrollment.close()
                elif action=="forget": enrollment.forget()
                else: raise ValueError
            except (ValueError,TypeError):
                self.send_error(400);return
            except OSError:
                self.send_error(500);return
            self.state()
    server=http.server.HTTPServer(("127.0.0.1",port),Handler)
    server.timeout=1
    threading.Thread(target=server.serve_forever,daemon=True,name="airplay-lab-panel").start()
    return server


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--store",required=True)
    p.add_argument("--bind",default="127.0.0.1")
    p.add_argument("--peer")
    p.add_argument("--port",type=int,default=7260)
    p.add_argument("--panel-port",type=int,default=7261)
    p.add_argument("--device-id",default="02:50:4F:52:54:01")
    p.add_argument("--apple-discovery-probe",action="store_true")
    args=p.parse_args()
    enrollment=Enrollment(KeyStore(args.store))
    server=start_panel(enrollment,args.panel_port)
    print("Local pairing panel: http://127.0.0.1:"+str(server.server_address[1])+"/",flush=True)
    try:
        serve(args.bind,args.port,identity=args.device_id,peer=args.peer,
              apple_probe=args.apple_discovery_probe,enrollment=enrollment)
    except KeyboardInterrupt:
        pass
    finally:
        enrollment.close()
        server.shutdown()
        server.server_close()

# Local launcher only: a modal overlay preserves the current dashboard view.
# The API still rejects non-loopback origins and never puts the PIN in logs.
PROMPT = """<style>
#airplay-prompt{position:fixed;inset:0;z-index:2147483640;margin:auto;width:min(90vw,540px);max-height:90vh;border:1px solid #7188b5;border-radius:22px;padding:28px;background:#172238;color:#fff;text-align:center;box-shadow:0 12px 70px #0008;font:inherit}
#airplay-prompt::backdrop{background:#070b18aa}
#airplay-prompt h2{margin:0 0 16px;font-size:26px}
#airplay-prompt-code{font-size:clamp(28px,6vw,58px);letter-spacing:.06em;font-weight:700;margin:20px 0}
#airplay-prompt-cancel{border:0;border-radius:12px;padding:12px 24px;min-height:48px;color:white;background:#405584;font:inherit}
</style><dialog id="airplay-prompt" aria-labelledby="airplay-prompt-title">
<h2 id="airplay-prompt-title">AirPlay</h2><p id="airplay-prompt-hint"></p>
<div id="airplay-prompt-code"></div><p id="airplay-prompt-status"></p>
<button type="button" id="airplay-prompt-cancel"></button></dialog><script>
(()=>{
 const dlg=document.getElementById('airplay-prompt'), code=document.getElementById('airplay-prompt-code'), status=document.getElementById('airplay-prompt-status'), cancel=document.getElementById('airplay-prompt-cancel');
 const fr=(navigator.language||'').toLowerCase().startsWith('fr');
 document.getElementById('airplay-prompt-hint').textContent=fr?'Demande de connexion · code de test HAP':'Connection request · HAP test code';
 cancel.textContent=fr?'Annuler':'Cancel';
 let busy=false;
 function hide(){if(dlg.open)dlg.close();code.textContent='';}
 async function refresh(action){
  if(busy)return;busy=true;
  try{
   const response=await fetch('/airplay-lab/pairing',action?{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},body:JSON.stringify({action})}:{cache:'no-store',credentials:'same-origin'});
   if(!response.ok){hide();return;}
   const data=await response.json();
   if(!data.pin||data.remaining<=0||data.attempts<=0){hide();return;}
   code.textContent=data.pin;status.textContent=data.remaining+' s';
   if(!dlg.open)dlg.showModal();
  }catch(_){hide();}finally{busy=false;}
 }
 cancel.onclick=()=>refresh('close');
 dlg.addEventListener('cancel',e=>{e.preventDefault();refresh('close');});
 refresh();setInterval(refresh,750);
})();</script>"""
