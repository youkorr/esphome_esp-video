# SPDX-License-Identifier: MIT
"""Per-launcher receiver switches, separate from appearance/reset.

The HA master configuration remains authoritative for provisioning a receiver.
Switching a provisioned Windows receiver off clears the viewer and prevents
new frames/touches. It does not shut down the authenticated TCP listener.
AirPlay stays unavailable until a genuine authenticated backend is installed.
"""
import json
import os
import tempfile
import threading
import re

PATH = "/receiver-settings.json"
CARPLAY_PATH = "/carplay"
CARPLAY_STATE = CARPLAY_PATH + "/state"

def carplay_options(value):
    """Provision UI only; never start a radio or claim an Apple receiver."""
    if not isinstance(value,dict) or value.get("enabled") is not True:
        return None
    panel=value.get("panel")
    name=value.get("name","Portall CarPlay")
    if not isinstance(panel,str) or not panel.strip() or len(panel)>128:
        return None
    if not isinstance(name,str) or not re.fullmatch(r"[A-Za-z0-9 _-]{1,48}",name):
        return None
    return {"panel":panel.strip(),"name":name}

CARPLAY_PAGE = """<!doctype html><html lang="fr"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>CarPlay · Portall</title>
<style>
*{box-sizing:border-box}html,body{margin:0;height:100%;background:#101827;color:#f5f7ff;font:20px system-ui}
main{min-height:100%;display:grid;place-content:center;text-align:center;padding:24px}
h1{font-size:clamp(28px,5vw,56px);margin:18px 0}
p{max-width:680px;margin:12px auto;color:#c2d0df}
a{position:absolute;top:16px;left:16px;padding:12px;background:#253549;color:white;text-decoration:none;border-radius:12px}
svg{margin:auto;width:min(22vw,140px)}
small{color:#8ed6ad;font-size:16px}
</style><main><a href="/">Accueil</a>
<svg viewBox="0 0 64 64" aria-hidden="true"><rect width="64" height="64" rx="15" fill="#146c48"/><rect x="10" y="13" width="44" height="38" rx="8" fill="white"/><path d="M30 43l9-21 9 21-9-5z" fill="#146c48"/></svg>
<h1>CarPlay</h1><small id="lab">LABORATOIRE</small><p id="status">Récepteur sans fil indisponible.</p>
<p id="detail">L'interface Portall est prête. L'authentification Apple et la connexion iPhone ne sont pas encore implémentées.</p>
</main><script>
const fr=(navigator.language||'').toLowerCase().startsWith('fr');
const status=document.getElementById('status'),detail=document.getElementById('detail');
document.querySelector('a').textContent=fr?'Accueil':'Home';
document.getElementById('lab').textContent=fr?'LABORATOIRE':'LAB';
let busy=false;
async function sync(){
 if(busy)return;busy=true;
 try{
  const r=await fetch('/carplay/state',{cache:'no-store'});if(!r.ok)throw Error();
  const s=await r.json();
  status.textContent=s.enabled?(fr?'Récepteur sans fil indisponible.':'Wireless receiver unavailable.'):(fr?'Interface CarPlay désactivée.':'CarPlay interface disabled.');
  detail.textContent=s.enabled?(fr?"L'interface Portall est prête. L'authentification Apple et la connexion iPhone ne sont pas encore implémentées.":"Portall interface is ready. Apple authentication and iPhone connection are not implemented."):(fr?'Activez CarPlay dans les réglages des récepteurs.':'Enable CarPlay in receiver settings.');
 }catch(_){status.textContent=fr?'CarPlay indisponible.':'CarPlay unavailable.';}
 finally{busy=false;}
}
sync();setInterval(sync,1000);
</script></html>"""


class Settings:
    def __init__(self, bridge, path=None, airplay=None, carplay=None):
        self.bridge = bridge
        self.airplay = airplay
        self.carplay = carplay
        self.carplay_enabled = carplay is not None
        self.path = os.fspath(path) if path else None
        self.lock = threading.RLock()
        self.enabled = bridge is not None
        if self.path and bridge is not None:
            try:
                with open(self.path, encoding="utf-8") as handle:
                    data = json.loads(handle.read(1025))
                if (not isinstance(data, dict) or set(data) != {"secondary_display"}
                        or type(data["secondary_display"]) is not bool):
                    raise ValueError("invalid receiver preferences")
                self.enabled = data["secondary_display"]
            except FileNotFoundError:
                pass  # Existing installations retain their enabled state.
            except (OSError, ValueError, UnicodeError):
                self.enabled = False  # Corrupt/unreadable file fails closed.
        if bridge is not None:
            bridge.set_enabled(self.enabled)

    def snapshot(self):
        with self.lock:
            airplay={"available": self.airplay is not None,
                     "enabled": self.airplay.enabled() if self.airplay else False,
                     "native": bool(getattr(self.airplay,"native",False))}
            if airplay["native"]:
                status=getattr(self.airplay,"status",None)
                airplay["phase"]=status() if status else ("ready" if airplay["enabled"] else "off")
            return {"secondary_display": {"available": self.bridge is not None,
                                          "enabled": self.enabled},
                    "airplay": airplay,
                    "carplay":{"available":self.carplay is not None,
                               "enabled":self.carplay_enabled,
                               "phase":"unavailable" if self.carplay_enabled else "off",
                               "backend_ready":False,"connected":False}}

    def _save(self, enabled):
        if self.path is None:
            return
        directory = os.path.dirname(os.path.abspath(self.path))
        os.makedirs(directory, mode=0o700, exist_ok=True)
        name = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8",
                                             dir=directory, delete=False) as handle:
                name = handle.name
                json.dump({"secondary_display": enabled}, handle)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(name, self.path)
        finally:
            if name is not None and os.path.exists(name):
                os.unlink(name)

    def update(self, payload):
        if isinstance(payload,dict) and set(payload)=={"carplay"} and type(payload["carplay"]) is bool:
            with self.lock:
                if self.carplay is None:
                    raise ValueError("CarPlay not provisioned")
                self.carplay_enabled=payload["carplay"]
                return self.snapshot()
        if isinstance(payload,dict) and set(payload)=={"airplay"} and type(payload["airplay"]) is bool:
            with self.lock:
                if self.airplay is None:
                    raise ValueError("AirPlay not provisioned")
                if payload["airplay"]:
                    self.airplay.start()
                else:
                    self.airplay.stop()
                # Diagnostic service always starts OFF after restart.
                return self.snapshot()
        if (not isinstance(payload, dict) or set(payload) != {"secondary_display"}
                or type(payload["secondary_display"]) is not bool):
            raise ValueError("invalid or unavailable receiver setting")
        with self.lock:
            if self.bridge is None:
                raise ValueError("receiver not provisioned for this launcher")
            enabled = payload["secondary_display"]
            self._save(enabled)
            self.bridge.set_enabled(enabled)
            self.enabled = enabled
            return self.snapshot()

    def visible_links(self, links, secondary_path):
        with self.lock:
            from airplay_lab.service import PATH
            hidden=set()
            if not self.enabled or self.bridge is None:
                hidden.add(secondary_path)
            # AirPlay is a receiver, not a manually launched application.
            hidden.add(PATH)
            if self.carplay is None:
                hidden.add(CARPLAY_PATH)
            return [link for link in links if not isinstance(link,dict) or link.get("url") not in hidden]
