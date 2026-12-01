"""Bounded read-only sender metrics. Never store raw log lines or URLs."""
from collections import deque
import re
import threading
import time

_LOCK = threading.Lock()
_PANELS = {}
_LIMIT = 120
_FIELDS = {
    "fps": r"^(\d+(?:\.\d+)?) pictures/s",
    "made_fps": r", (\d+(?:\.\d+)?) made/s",
    "video_kib_s": r", (\d+(?:\.\d+)?) KiB/s",
    "panel_wait_pct": r", panel wait (\d+)%",
    "skipped": r", (\d+) skipped",
    "worst_gap_ms": r", worst gap (\d+) ms",
    "loop_hz": r", loop (\d+(?:\.\d+)?) Hz",
    "quality_min": r", quality (\d+)",
    "quality_max": r", quality \d+-(\d+)",
    "rtt_ms": r"\brtt (\d+(?:\.\d+)?) ms",
    "retrans_total": r"\bretrans_total (\d+)",
    "audio_gap_ms": r"\baudio gap (\d+(?:\.\d+)?) ms",
    "audio_lost": r", (\d+) lost",
    "capture_unstuck": r", (\d+) unstuck",
}
_PATTERNS = {key: re.compile(value) for key, value in _FIELDS.items()}

def configure(names):
    with _LOCK:
        _PANELS.clear()
        for name in names:
            _PANELS[str(name)] = {"state": "starting", "samples": deque(maxlen=_LIMIT)}

def lifecycle(name, state):
    with _LOCK:
        entry = _PANELS.get(str(name))
        if entry is not None:
            entry["state"] = state
            if state == "starting":
                entry["samples"].clear()

def record(name, line):
    if not _PATTERNS["fps"].match(line):
        return
    sample = {"ts": time.time()}
    for key, pattern in _PATTERNS.items():
        match = pattern.search(line)
        if match:
            sample[key] = float(match.group(1))
    with _LOCK:
        entry = _PANELS.get(str(name))
        if entry is not None:
            entry["state"] = "reporting"
            entry["samples"].append(sample)

def snapshot():
    now = time.time()
    with _LOCK:
        return {"panels": [{"name": name, "state": entry["state"],
                "stale": not entry["samples"] or now-entry["samples"][-1]["ts"] > 15,
                "samples": list(entry["samples"])} for name, entry in _PANELS.items()]}

PAGE = """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Portall Diagnostics</title><style>
:root{color-scheme:light dark}*{box-sizing:border-box}body{font:16px system-ui;margin:0;padding:24px;max-width:1000px;margin:auto}
article{border:1px solid #8794a566;border-radius:16px;padding:18px;margin:12px 0}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:12px}
.metric{border:1px solid #8794a544;border-radius:10px;padding:12px}strong{display:block;font-size:24px}
small{opacity:.7}canvas{width:100%;height:100px}button{font:inherit;padding:10px}
</style></head><body><a href="./" id="back">Portall</a><h1>Portall Diagnostics</h1>
<p id="intro"></p><button id="export">Export JSON</button><p id="status" role="status"></p><main id="panels"></main>
<script>
(()=>{const fr=/^fr/i.test(navigator.language||''),root=document.getElementById('panels'),status=document.getElementById('status');
document.getElementById('intro').textContent=fr?'Mesures du serveur, pas du P4. Activez debug.stats pour les statistiques.':'Server-side metrics, not P4 telemetry. Enable debug.stats for streaming samples.';
let data=null;
const labels=[['fps','Images/s','Pictures/s'],['made_fps','Capture/s','Capture/s'],['video_kib_s','Vidéo KiB/s','Video KiB/s'],['panel_wait_pct','Attente %','Panel wait %'],['skipped','Images ignorées','Skipped pictures'],['quality_min','JPEG min','JPEG min'],['quality_max','JPEG max','JPEG max'],['rtt_ms','TCP RTT ms','TCP RTT ms'],['retrans_total','Retransmissions','Retransmissions'],['worst_gap_ms','Intervalle max ms','Worst gap ms'],['audio_gap_ms','Intervalle audio ms','Audio gap ms'],['audio_lost','Audio perdu','Audio lost'],['capture_unstuck','Capture relancée','Capture unstuck']];
function el(tag,text,parent){const n=document.createElement(tag);if(text!==null)n.textContent=text;if(parent)parent.append(n);return n;}
function draw(){root.replaceChildren();if(!data)return;
 for(const p of data.panels){const a=el('article',null,root);el('h2',p.name,a);const s=p.samples.at(-1)||{};
 el('p',(fr?{starting:'Démarrage / attente',reporting:'Mesures reçues',stopped:'Processus arrêté'}:{starting:'Starting / waiting',reporting:'Samples received',stopped:'Process stopped'})[p.state]+(p.stale?(fr?' · données absentes ou anciennes':' · missing or stale data'):''),a);
 const g=el('div',null,a);g.className='grid';for(const [k,f,e] of labels){const m=el('div',null,g);m.className='metric';el('small',fr?f:e,m);el('strong',p.stale||s[k]==null?'—':s[k].toLocaleString(),m);}
 if(p.samples.length>1){el('p',fr?'Historique images/s (120 échantillons maximum)':'Pictures/s history (up to 120 samples)',a);const c=el('canvas',null,a);c.width=800;c.height=100;const ctx=c.getContext('2d');const v=p.samples.map(x=>x.fps||0),max=Math.max(60,...v);ctx.strokeStyle='#4b91ee';ctx.lineWidth=2;ctx.beginPath();v.forEach((y,i)=>{const x=i*800/(v.length-1),h=99-y/max*95;i?ctx.lineTo(x,h):ctx.moveTo(x,h);});ctx.stroke();}
 }}
async function refresh(){try{const r=await fetch('diagnostics-data',{cache:'no-store'});if(!r.ok)throw Error();data=await r.json();draw();status.textContent='';}catch{status.textContent=fr?'Données indisponibles':'Data unavailable';}finally{setTimeout(refresh,5000);}}
document.getElementById('export').onclick=()=>{if(!data)return;const u=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));const a=document.createElement('a');a.href=u;a.download='portall-diagnostics.json';a.click();setTimeout(()=>URL.revokeObjectURL(u),1000);};
refresh();})();
</script></body></html>"""
