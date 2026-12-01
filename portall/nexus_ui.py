"""Experimental tablet launcher and shared launcher quick panel."""
CSS = """
 body.dashboard.nexus { display:flex; flex-direction:column; --assistant-width: clamp(95px, 17vmin, 155px); background-image:none; }
 .nexus header { position:relative; height:auto; min-height:0; display:grid;
   grid-template-columns: minmax(0,1fr) auto; gap:8px; padding: 14px 3vw;
   background:transparent; border:0; }
 .nexus .identity { grid-column:1; grid-row:1; font-size:clamp(18px,3vmin,30px); }
 .nexus .identity > span::after { content:' NEXUS'; font-size:.55em; letter-spacing:.12em; opacity:.7; }
 .nexus header > .appearance-open { grid-column:2; grid-row:1; margin:0; justify-self:end; }
 .nexus .now { grid-column:1/-1; display:flex; align-items:center; gap:14px; padding:10px 16px;
   border-radius:18px; background:color-mix(in srgb,var(--ground) 82%,transparent); }
 .nexus .when { flex:1; } .nexus .time { font-size:clamp(36px,7vmin,66px); }
 .nexus .date { font-size:clamp(13px,2.1vmin,20px); }
 .nexus .dashboard-assistant { flex:none; width:var(--assistant-width); min-height:0; }
 .nexus .dashboard-assistant:empty { display:none; }
 .nexus .wx { margin-left:auto; align-self:center; font-size:clamp(21px,4vmin,36px); }
 .nexus main { padding:8px 3vw 24px; flex:1; }
 .nexus .dashboard-heading { display:none; }
 .nexus .aurora-content { display:grid; grid-template-columns:minmax(0, 3fr) minmax(175px,1fr); gap:14px; align-items:start; }
 .nexus .aurora-content.no-controls { grid-template-columns:minmax(0,1fr); }
 .nexus .aurora-apps,.nexus .aurora-side { min-width:0; }
 .nexus .group { gap:10px; }
 .nexus h2 { font-size:clamp(13px,2vmin,18px); font-weight:650; }
 .nexus a.tile { min-height:clamp(78px,17vmin,145px); border-radius:16px;
   background:color-mix(in srgb,var(--card) 90%,transparent); border:1px solid var(--edge);
   box-shadow:none; backdrop-filter:none; }
 .nexus .in { padding:10px 5px; gap:7px; }
 .nexus .icon { --side:clamp(30px,7vmin,66px); }
 .nexus .name { font-size:clamp(12px,2vmin,19px); }
 .nexus .desc { font-size:clamp(11px,1.7vmin,15px); }
 .nexus .aurora-side .group { grid-template-columns:minmax(0,1fr); }
 .nexus .aurora-side a.tile { min-height:80px; }
 .nexus .aurora-side .in { flex-direction:row; text-align:left; justify-content:flex-start; padding:12px; }
 .nexus .aurora-side .state { display:block; }
 .nexus .aurora-scenes .group { grid-template-columns:repeat(auto-fit,minmax(min(130px,100%),1fr)); }
 @media (orientation:portrait), (max-width:700px) {
   .nexus .aurora-content { grid-template-columns:minmax(0,1fr); }
   .nexus .aurora-apps .group { grid-template-columns:repeat(3,minmax(0,1fr)); }
   .nexus .aurora-side .group { grid-template-columns:repeat(2,minmax(0,1fr)); }
 }
 @media (max-width:400px) {
   .nexus .aurora-apps .group { grid-template-columns:repeat(2,minmax(0,1fr)); }
   .nexus .now { flex-wrap:wrap; }
 }
"""

QUICK_CSS = """
 #quick-open { position:fixed; z-index:20; bottom:12px; left:12px; border:1px solid var(--edge);
   background:var(--card); color:var(--ink); padding:10px 14px; border-radius:14px; font:inherit; }
 #quick-panel { color:var(--ink); background:var(--ground); border:1px solid var(--edge);
   border-radius:20px; width:min(480px, 90vw); max-height:80vh; padding:18px; overflow:auto; }
 #quick-panel::backdrop { background:#0008; }
 #quick-panel button { font:inherit; background:var(--card); color:var(--ink);
   border:1px solid var(--edge); border-radius:12px; padding:14px; min-height:48px; }
 #quick-panel .q-head { display:flex; align-items:center; justify-content:space-between; gap:12px; margin-bottom:12px; }
 #quick-panel .q-grid { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:10px; }
 #quick-panel h2 { margin:0; font-size:20px; }
 #quick-panel p { color:var(--faint); }
"""

def quick_html(speedtest=False):
    """Reuse the original entity action handlers; no new API or credentials."""
    network = '<button id="q-network">Test réseau</button>' if speedtest else ''
    return """
<button id="quick-open" type="button" aria-haspopup="dialog" aria-controls="quick-panel">⚙ <span>Contrôles</span></button>
<dialog id="quick-panel" aria-labelledby="q-title">
 <div class="q-head"><h2 id="q-title">Contrôles rapides</h2><button id="q-close" type="button" aria-label="Close">×</button></div>
 <div class="q-grid" id="q-grid"><button id="q-appearance">Apparence</button>""" + network + """</div>
 <p id="q-note">Commandes des entités configurées sur cet écran.</p>
</dialog>
<script>
(() => {
 const panel=document.getElementById('quick-panel'), trigger=document.getElementById('quick-open');
 const grid=document.getElementById('q-grid');
 const fr=/^fr/i.test(navigator.language||'');
 if(!fr){trigger.querySelector('span').textContent='Controls'; document.getElementById('q-title').textContent='Quick controls';
 document.getElementById('q-appearance').textContent='Appearance'; document.getElementById('q-note').textContent='Controls for configured entities on this screen.';}
 const open=()=>{if(!panel.open && !document.querySelector('dialog[open]')) panel.showModal();};
 trigger.addEventListener('click',open);
 document.getElementById('q-close').addEventListener('click',()=>panel.close());
 document.getElementById('q-appearance').addEventListener('click',()=>{panel.close();document.getElementById('appearance-open')?.click();});
 const network=document.getElementById('q-network');
 if(network){if(!fr)network.textContent='Network test';network.addEventListener('click',()=>{location.href='/network-test';});}
 document.querySelectorAll('a.tile.acts').forEach(tile=>{
   const button=document.createElement('button'); button.type='button';
   button.textContent=tile.querySelector('.name')?.textContent||tile.dataset.entity;
   button.addEventListener('click',()=>{panel.close();tile.click();});grid.append(button);
 });
 let start=null;
 document.addEventListener('touchstart',e=>{const t=e.touches[0];start=e.touches.length===1&&t.clientY<20?[t.clientX,t.clientY]:null;},{passive:true});
 document.addEventListener('touchend',e=>{const t=e.changedTouches[0];if(start&&t.clientY-start[1]>65&&Math.abs(t.clientX-start[0])<45)open();start=null;},{passive:true});
 document.addEventListener('touchcancel',()=>{start=null;},{passive:true});
 // The physical Portall sender replays many drags as wheel events.
 let wheelSum=0, wheelAt=0;
 document.addEventListener('wheel',e=>{if(e.clientY>24||e.deltaY>=0||Math.abs(e.deltaX)>Math.abs(e.deltaY)||e.target.closest('#av')){wheelSum=0;return;}const now=performance.now();if(now-wheelAt>350)wheelSum=0;wheelAt=now;wheelSum-=e.deltaY;if(wheelSum>65){wheelSum=0;open();}},{passive:true});
})();
</script>"""
