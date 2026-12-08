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
CARPLAY_DIAGNOSTICS = CARPLAY_PATH + "/diagnostics"
CARPLAY_CONTROL = CARPLAY_PATH + "/control"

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
*{box-sizing:border-box}
html,body{margin:0;width:100%;height:100%;overflow:hidden;background:#101827;color:#f5f7ff;font:clamp(14px,2.1vmin,20px) system-ui}
main{height:100%;display:flex;flex-direction:column;align-items:center;text-align:center;padding:clamp(10px,2.5vmin,24px);gap:clamp(6px,1.3vmin,12px);overflow-y:auto;overscroll-behavior:contain}
header{width:100%;display:flex;align-items:center;justify-content:space-between;gap:12px;flex-shrink:0}
header a{padding:10px 14px;background:#253549;color:white;text-decoration:none;border-radius:12px;white-space:nowrap}
header svg{width:clamp(32px,6vmin,60px);height:auto;flex-shrink:0}
header h1{font-size:clamp(24px,4vmin,36px);margin:0;flex:1;text-align:left}
p{max-width:680px;margin:6px auto;color:#c2d0df;overflow-wrap:anywhere}
small{color:#8ed6ad;font-size:clamp(11px,1.7vmin,16px)}
#status{font-weight:600;color:#f5f7ff}
#detail{font-size:.9em}
details{width:min(680px,100%);background:#152235;border-radius:12px;padding:10px;text-align:left;flex-shrink:0}
summary{cursor:pointer;padding:6px;font-weight:600}
dl{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:5px 12px;text-align:left;margin:10px 0;font-size:clamp(11px,1.8vmin,16px)}
dd{margin:0;text-align:right;overflow-wrap:anywhere}dt{color:#c2d0df;overflow-wrap:anywhere}
#controls{width:min(680px,100%);padding:clamp(10px,2vmin,18px);border:1px solid #35475d;border-radius:18px;background:#1a293b;flex-shrink:0}
#commands{display:flex;flex-wrap:wrap;justify-content:center;gap:8px}
#controls button{font:inherit;font-weight:600;color:white;background:#245b91;border:0;border-radius:12px;padding:10px 16px;min-height:44px;cursor:pointer}
#controls button:disabled{opacity:.4}#controls button.danger{background:#713d48}
#pairing{position:fixed;inset:0;z-index:10;background:#101827;display:flex;align-items:center;justify-content:center;padding:12px;overflow:auto}
#pair-card{width:min(560px,100%);max-height:100%;overflow:auto;background:#1a293b;border:1px solid #35475d;border-radius:20px;padding:clamp(12px,3vmin,28px)}
#pair-title{font-size:clamp(20px,4vmin,32px);margin:0 0 8px}
#pair-code{font-size:clamp(32px,9vmin,68px);font-variant-numeric:tabular-nums;letter-spacing:.08em;color:#8dc8ff;margin:8px 0}
#pair-actions{display:flex;justify-content:center;gap:10px;flex-wrap:wrap;margin-top:12px}
#pair-actions button{flex:1;min-width:110px}
[hidden]{display:none!important}
</style><main><header><a href="/">Accueil</a>
<svg viewBox="0 0 64 64" aria-hidden="true"><rect width="64" height="64" rx="15" fill="#146c48"/><rect x="10" y="13" width="44" height="38" rx="8" fill="white"/><path d="M30 43l9-21 9 21-9-5z" fill="#146c48"/></svg>
<h1>CarPlay</h1><small id="lab">LABORATOIRE</small></header><p id="status">Récepteur sans fil indisponible.</p>
<p id="detail">L'interface Portall est prête. L'authentification Apple et la connexion iPhone ne sont pas encore implémentées.</p>
<section id="controls" hidden>
 <div id="pairing" hidden role="dialog" aria-modal="true" aria-labelledby="pair-title">
  <div id="pair-card"><h2 id="pair-title"></h2><p id="pair-help"></p>
   <div id="pair-code"></div><small id="pair-expiry"></small>
   <div id="pair-actions"><button id="pair-reject" class="danger"></button><button id="pair-accept" disabled></button></div>
  </div>
 </div>
 <div id="commands"><button id="discover" hidden></button><button id="stop" class="danger" hidden></button><button id="forget" class="danger" hidden></button></div>
 <p id="control-note" role="status"></p>
</section>
<details id="advanced"><summary id="diag-title">Diagnostics</summary><dl id="diagnostics" hidden></dl><small id="probe-note"></small></details>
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
async function diagnostics(){
 const box=document.getElementById('diagnostics'),note=document.getElementById('probe-note');
 try{
  const r=await fetch('/carplay/diagnostics',{cache:'no-store'});if(!r.ok)throw Error();
  const d=await r.json();
  const ap=fr?{supported:'Détecté',not_reported:'Non signalé',unknown:'Inconnu'}:{supported:'Detected',not_reported:'Not reported',unknown:'Unknown'};
  const wifi=fr?{online:'En ligne',offline:'Hors ligne',unknown:'Inconnu'}:{online:'Online',offline:'Offline',unknown:'Unknown'};
  const hci=fr?{ready:'Transport actif',not_ready:'Non disponible',disabled:'Désactivé',unsupported:'Non pris en charge',not_reported:'Capteur HCI à ajouter',unknown:'Inconnu'}:{ready:'Transport active',not_ready:'Not available',disabled:'Disabled',unsupported:'Unsupported',not_reported:'HCI sensor needed',unknown:'Unknown'};
  const iap2=fr?{link_sync:'Négociation iAP2',link_ready:'Lien iAP2 synchronisé',auth_required:'Certificat MFi requis',control_seen:'Message de contrôle iAP2 reçu',link_timeout:'Synchronisation iAP2 expirée',control_timeout:'Message de contrôle absent',link_bad_frame:'Trame iAP2 invalide',link_reset:'Lien réinitialisé',link_unsupported:'Négociation non prise en charge',link_closed:'Lien fermé',bt_authenticated:'Authentification Bluetooth observée',confirm_pairing:'Comparer le code sur les deux écrans',pairing_confirmed:'Confirmation envoyée',paired:'Jumelage Bluetooth réussi',pairing_failed:'Jumelage Bluetooth refusé',registering:'Création des services SDP',discoverable:'Découverte Bluetooth (180 s)',sdp_failed:'Recherche SDP en échec',idle:'En attente du test',waiting_hci:'HCI indisponible',bad_peer:'Adresse invalide',initializing:'Initialisation',searching:'Recherche SDP',not_found:'Service non trouvé',ambiguous:'Service ambigu',connecting:'Connexion RFCOMM',rfcomm_open:'RFCOMM ouvert',detect_ok:'Réponse iAP2 reçue (test terminé)',bad_reply:'Réponse inattendue',failed:'Échec',timeout:'Délai dépassé',blocked:'Redémarrage requis',cancelled:'Annulé',unknown:'Module non signalé'}:{link_sync:'iAP2 negotiation',link_ready:'iAP2 link synchronized',auth_required:'MFi certificate required',control_seen:'iAP2 control message received',link_timeout:'iAP2 synchronization timed out',control_timeout:'No control message',link_bad_frame:'Invalid iAP2 frame',link_reset:'Link reset',link_unsupported:'Unsupported negotiation',link_closed:'Link closed',bt_authenticated:'Bluetooth authentication observed',confirm_pairing:'Compare code on both screens',pairing_confirmed:'Confirmation sent',paired:'Bluetooth pairing succeeded',pairing_failed:'Bluetooth pairing refused',registering:'Registering SDP services',discoverable:'Bluetooth discovery (180 s)',sdp_failed:'SDP search failed',idle:'Waiting for test',waiting_hci:'HCI unavailable',bad_peer:'Invalid address',initializing:'Initializing',searching:'SDP search',not_found:'Service not found',ambiguous:'Ambiguous service',connecting:'RFCOMM connection',rfcomm_open:'RFCOMM open',detect_ok:'iAP2 reply received (test ended)',bad_reply:'Unexpected reply',failed:'Failed',timeout:'Timed out',blocked:'Restart required',cancelled:'Cancelled',unknown:'Module not reported'};
  const rows=[
   [fr?'Écran ESPHome (réseau)':'ESPHome panel (network)',wifi[d.panel_wifi]||wifi.unknown],
   [fr?'Écran : Bluetooth USB HCI':'Panel: USB Bluetooth HCI',hci[d.panel_hci]||hci.unknown],
   [fr?'Écran : test iAP2':'Panel: iAP2 test',iap2[d.panel_iap2]||iap2.unknown],
   [fr?'Serveur : interfaces Wi-Fi':'Server: Wi-Fi interfaces',d.wifi_phys],
   [fr?'Serveur : contrôleurs Bluetooth':'Server: Bluetooth controllers',d.bluetooth_controllers],
   [fr?'Serveur : mode point d’accès Wi-Fi':'Server: Wi-Fi AP mode',ap[d.wifi_ap_mode]||ap.unknown],
   [fr?'Serveur : socket D-Bus':'Server: D-Bus socket',d.system_bus_socket?(fr?'Visible':'Visible'):(fr?'Non visible':'Not visible')],
   [fr?'Serveur : I²C (droits apparents)':'Server: I²C (apparent access)',d.i2c_nodes_rw],
   [fr?'Authentification Apple MFi':'Apple MFi authentication',fr?'Non vérifiée':'Unverified'],
   [fr?'Récepteur natif':'Native receiver',fr?'Non installé':'Not installed']
  ];
  box.replaceChildren(...rows.flatMap(([label,value])=>{
   const dt=document.createElement('dt'),dd=document.createElement('dd');dt.textContent=label;dd.textContent=String(value);return [dt,dd];
  }));
  box.hidden=false;
  note.textContent=fr?'Diagnostic en lecture seule. Transport HCI actif ne signifie pas récepteur CarPlay prêt.':'Read-only diagnostic. Active HCI transport does not mean CarPlay receiver readiness.';
 }catch(_){box.hidden=true;note.textContent=fr?'Diagnostic indisponible.':'Diagnostic unavailable.';}
}
const $=id=>document.getElementById(id);
$('pair-title').textContent=fr?'Demande de jumelage':'Pairing request';
$('pair-help').textContent=fr?'Le code est-il identique à celui affiché sur votre iPhone ? Si oui, confirmez sur les deux appareils.':'Does this code match the one displayed on your iPhone? If so, confirm on both devices.';
$('pair-expiry').textContent=fr?'Demande valable 25 secondes':'Request valid for 25 seconds';
$('pair-accept').textContent=fr?'Codes identiques':'Codes match';
$('pair-reject').textContent=fr?'Refuser':'Reject';
$('discover').textContent=fr?'Découvrir CarPlay':'Discover CarPlay';
$('stop').textContent=fr?'Arrêter la découverte':'Stop discovery';
$('forget').textContent=fr?'Oublier le dernier appareil':'Forget last device';
let controlBusy=false, submitting=false, activeCode='', allowed=[], feedback='', feedbackUntil=0;
function paintControls(d){
 activeCode=d.code||'';allowed=Array.isArray(d.actions)?d.actions:[];
 $('controls').hidden=false;
 $('pairing').hidden=!activeCode;
 $('pair-code').textContent=activeCode;
 $('pair-accept').disabled=submitting||!allowed.includes('confirm')||!activeCode;
 $('pair-reject').disabled=submitting||!allowed.includes('stop');
 for(const key of ['discover','stop','forget']){
  $(key).hidden=!allowed.includes(key)||(key==='stop'&&!!activeCode);
  $(key).disabled=submitting;
 }
 $('control-note').textContent=Date.now()<feedbackUntil?feedback:
  !d.available?(fr?'Commandes ESPHome indisponibles. Vérifiez le panneau et les entités.':'ESPHome controls unavailable. Check the panel and entities.'):
  !allowed.length?(fr?'En attente du firmware ou des entités CarPlay.':'Waiting for firmware or CarPlay entities.'):
  activeCode?(fr?'Le code expire après 25 secondes.':'The code expires after 25 seconds.'):
  d.stage==='auth_required'?(fr?'iAP2 établi : certificat Apple MFi requis.':'iAP2 established: Apple MFi certificate required.'):
  d.stage==='link_sync'?(fr?'Négociation du lien iAP2…':'Negotiating iAP2 link…'):
  d.stage==='link_ready'?(fr?'Lien iAP2 synchronisé, attente du contrôle.':'iAP2 link synchronized, waiting for control.'):
  d.stage==='control_seen'?(fr?'Message iAP2 reçu. Authentification non implémentée.':'iAP2 message received. Authentication not implemented.'):
  d.stage==='paired'?(fr?'Bluetooth jumelé. La session CarPlay reste à implémenter.':'Bluetooth paired. CarPlay session is not implemented.'):
  d.stage==='detect_ok'?(fr?'Transport iAP2 détecté. Récepteur CarPlay non disponible.':'iAP2 transport detected. CarPlay receiver unavailable.'):
  (fr?'Test Bluetooth uniquement — pas encore de session CarPlay.':'Bluetooth test only — no CarPlay session yet.');
}
async function controlSync(){
 if(controlBusy||submitting)return;controlBusy=true;
 try{
  const r=await fetch('/carplay/control',{cache:'no-store'});
  if(!r.ok)throw Error();
  const data=await r.json();if(!submitting)paintControls(data);
 }catch(_){if(!submitting)paintControls({available:false});}
 finally{controlBusy=false;}
}
async function sendAction(action){
 if(submitting||!allowed.includes(action))return;
 const payload={action};
 if(action==='confirm'){
  if(!activeCode)return;
  // The user explicitly attests both displayed codes match. The server
  // re-reads the live comparison and verifies this exact code again.
  payload.code=activeCode;
 }
 if(action==='forget'&&!window.confirm(fr?'Oublier uniquement le dernier appareil CarPlay observé ?':'Forget only the last observed CarPlay device?'))return;
 submitting=true;for(const id of ['pair-accept','pair-reject','discover','stop','forget'])$(id).disabled=true;
 try{
  const r=await fetch('/carplay/control',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
  if(!r.ok)throw Error();
  feedback=fr?'Commande envoyée. Attendez la réponse du firmware.':'Command sent. Wait for firmware status.';
 }catch(_){feedback=fr?'Commande refusée, expirée ou indisponible.':'Command rejected, expired or unavailable.';}
 finally{
  feedbackUntil=Date.now()+4000;submitting=false;
  paintControls({available:true});controlSync();
 }
}
$('pair-accept').onclick=()=>sendAction('confirm');
$('pair-reject').onclick=()=>sendAction('stop');
for(const key of ['discover','stop','forget'])$(key).onclick=()=>sendAction(key);
sync();setInterval(sync,1000);diagnostics();setInterval(diagnostics,30000);
controlSync();setInterval(controlSync,1500);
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
