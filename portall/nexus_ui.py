"""Experimental tablet launcher and shared launcher quick panel."""
CSS = """
 body.dashboard.nexus {
   display:flex; flex-direction:column; min-height:100vh;
   --assistant-width: clamp(95px, 17vmin, 155px); --nexus-scale:1;
   background-image:none;
 }
 .nexus header {
   position:relative; height:auto; min-height:0; display:grid;
   grid-template-columns:minmax(0,1fr) auto; gap:0 12px;
   padding:14px 3vw 8px; background:transparent; border:0;
 }
 .nexus .identity {
   grid-column:1; grid-row:1; font-size:clamp(17px,2.7vmin,28px);
   text-shadow:0 1px 5px #0009;
 }
 .nexus .identity > span::after { content:' NEXUS'; font-size:.55em; letter-spacing:.12em; opacity:.8; }
 .nexus header > .appearance-open { grid-column:2; grid-row:1; margin:0; justify-self:end; }
 .nexus .now {
   grid-column:1/-1; display:flex; align-items:center; gap:14px; padding:6px 0;
   margin:0; background:none; border:0; border-radius:0;
   text-shadow:0 1px 6px #000b;
 }
 .nexus.plain .now,.nexus.plain .identity { text-shadow:none; }
 .nexus .when { flex:1; }
 .nexus .time { font-size:clamp(40px,7vmin,72px); font-weight:550; }
 .nexus .date { font-size:clamp(14px,2.1vmin,21px); }
 .nexus .wx { margin-left:auto; align-self:center; font-size:clamp(24px,4.2vmin,42px); }
 .nexus main { display:flex; flex-direction:column; flex:1; min-width:0; padding:4px 3vw 0; gap:12px; }
 .nexus .dashboard-heading { display:none; }
 .nexus .nexus-content { display:grid; grid-template-columns:minmax(0,2.35fr) minmax(185px,1fr); gap:14px; align-items:start; }
 .nexus .nexus-content.no-controls { grid-template-columns:minmax(0,1fr); }
 .nexus .nexus-apps,.nexus .nexus-side { min-width:0; }
 .nexus .nexus-apps section,.nexus .nexus-side section { margin:0 0 8px; }
 .nexus .group { gap:10px; zoom:1; }
 .nexus h2 { font-size:clamp(14px,2.1vmin,20px); font-weight:700; border:0; padding:0; margin:0 0 8px; color:var(--ink); text-shadow:0 1px 5px #0009; }
 .nexus.plain h2 { text-shadow:none; }
 .nexus a.tile {
   min-height:clamp(95px,calc(19vmin * var(--nexus-scale)),175px); border-radius:18px;
   background:color-mix(in srgb,var(--card) 92%,transparent); border:1px solid var(--edge);
   box-shadow:none; backdrop-filter:none;
 }
 .nexus .in { padding:10px 6px; gap:8px; }
 .nexus .icon { --side:clamp(38px,calc(9vmin * var(--nexus-scale)),74px); }
 .nexus .name { font-size:clamp(13px,calc(2.2vmin * var(--nexus-scale)),21px); }
 .nexus .desc { font-size:clamp(11px,1.65vmin,15px); }
 .nexus .nexus-side .group { grid-template-columns:minmax(0,1fr); }
 .nexus .nexus-side a.tile { min-height:clamp(88px,13vmin,122px); }
 .nexus .nexus-side .in { flex-direction:row; text-align:left; justify-content:flex-start; padding:12px; }
 .nexus .nexus-side .icon { --side:clamp(36px,6vmin,58px); }
 .nexus .nexus-side .state { display:block; }
 .nexus .nexus-assistant {
   display:flex; align-items:center; gap:18px; margin-top:auto;
   min-height:calc(var(--assistant-width) * 142 / 174 + 12px);
   padding:6px 18px; border-radius:18px;
   background:color-mix(in srgb,var(--card) 92%,transparent);
   border:1px solid var(--edge);
 }
 .nexus .nexus-assistant .brand-mark { flex:none; }
 .nexus .nexus-assistant .brand-mark #av svg > path:first-of-type { stroke: revert; }
 .nexus .nexus-assistant .brand-mark #av svg > rect:nth-of-type(1),
 .nexus .nexus-assistant .brand-mark #av svg > rect:nth-of-type(3),
 .nexus .nexus-assistant .brand-mark #av svg > rect:nth-of-type(4) { fill:revert; stroke:revert; }
 .nexus .nexus-assistant strong { font-size:clamp(16px,2.5vmin,25px); }
 .nexus .nexus-assistant p { margin:4px 0 0; font-size:clamp(12px,1.9vmin,18px); color:var(--faint); }
 .nexus .nexus-nav {
   position:sticky; bottom:0; z-index:10; margin:0 -3vw;
   display:flex; justify-content:space-evenly; gap:4px;
   padding:7px 3vw; background:var(--ground); border-top:1px solid var(--edge);
 }
 .nexus .nexus-nav button {
   display:flex; flex-direction:column; align-items:center; justify-content:center;
   gap:3px; flex:1; min-width:0; min-height:48px; border:0; border-radius:10px;
   background:transparent; color:var(--ink); font:inherit; font-size:clamp(11px,1.9vmin,17px);
 }
 .nexus .nexus-nav button:focus-visible { outline:2px solid var(--ring); }
 .nexus .nexus-nav button:active { background:var(--card); }
 .nexus .nexus-nav svg { width:23px; height:23px; fill:none; stroke:currentColor; stroke-width:1.8; stroke-linecap:round; stroke-linejoin:round; }
 .nexus .nexus-nav button:first-child { color:#72b9ff; }
 .nexus #quick-open { display:none; }
 @media (orientation:portrait), (max-width:700px) {
   .nexus .nexus-content { grid-template-columns:minmax(0,1fr); }
   .nexus .nexus-apps .group { grid-template-columns:repeat(3,minmax(0,1fr)); }
   .nexus .nexus-side .group { grid-template-columns:repeat(2,minmax(0,1fr)); }
 }
 @media (max-width:400px) {
   .nexus .nexus-apps .group { grid-template-columns:repeat(2,minmax(0,1fr)); }
   .nexus .now { flex-wrap:wrap; }
 }
"""

def size_rules(size):
    # Scale content, never the whole grid: tiny keeps a comfortable touch target.
    factor = {"tiny": .78, "small": .9, "medium": 1, "large": 1.12, "huge": 1.22}.get(str(size).lower(), 1)
    return f" body.dashboard.nexus {{ --nexus-scale: {factor}; }}"

def groups(grouped, dark, tile, entities):
    """Nexus has one continuous app grid, plus actual configured HA widgets."""
    apps, controls = [], []
    for entries in grouped.values():
        for entry in entries:
            (controls if entities and entities.entity_of(entry.get("url")) else apps).append(entry)
    def section(entries, cls, label, title):
        if not entries:
            return ""
        return (f'<section id="{cls}"><h2 data-nexus-label="{label}">{title}</h2><div class="group">'
                + "".join(tile(entry, dark, True) for entry in entries) + "</div></section>")
    return ('<div class="nexus-content' + ('' if controls else ' no-controls') + '">'
            + '<div class="nexus-apps">' + section(apps, "nexus-apps", "apps", "Applications") + '</div>'
            + ('<aside class="nexus-side">' + section(controls, "nexus-home", "home", "Smart home") + '</aside>' if controls else '')
            + '</div>')

def assistant_card(robot, voice):
    return ('<section class="nexus-assistant" id="nexus-assistant">'
            + robot + '<div><strong>Portall Assistant</strong>'
            + '<p id="nexus-assistant-state" aria-live="polite" data-voice="' + ('1' if voice else '0')
            + '"></p></div></section>')

def navigation(has_groups, speedtest):
    icons = {
        "top": '<path d="M3 10l9-7 9 7v11h-6v-7H9v7H3z"/>',
        "apps": '<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/>',
        "quick": '<path d="M4 6h16M4 12h16M4 18h16"/><circle cx="9" cy="6" r="2"/><circle cx="15" cy="12" r="2"/><circle cx="9" cy="18" r="2"/>',
        "network": '<path d="M3 18a9 9 0 1 1 18 0M12 14l5-5"/><circle cx="12" cy="16" r="1"/>',
        "settings": '<circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3M5 5l2 2M17 17l2 2M19 5l-2 2M7 17l-2 2"/><circle cx="12" cy="12" r="7"/>',
    }
    tabs = [("top", "Home")]
    if has_groups:
        tabs.append(("apps", "Applications"))
    tabs.append(("quick", "Controls"))
    if speedtest:
        tabs.append(("network", "Network"))
    tabs.append(("settings", "Settings"))
    return ('<nav class="nexus-nav" aria-label="Portall">'
            + ''.join(f'<button type="button" data-nexus-nav="{key}"><svg viewBox="0 0 24 24" aria-hidden="true">{icons[key]}</svg><span>{label}</span></button>'
                      for key, label in tabs) + '</nav>')

NEXUS_JS = """<script>
(() => {
 const fr=/^fr/i.test(navigator.language||'');
 const labels=fr?{top:'Accueil',apps:'Applications',quick:'Contrôles',network:'Réseau',settings:'Réglages',home:'Maison'}:
 {top:'Home',apps:'Applications',quick:'Controls',network:'Network',settings:'Settings',home:'Smart home'};
 document.querySelectorAll('[data-nexus-label]').forEach(n=>n.textContent=labels[n.dataset.nexusLabel]);
 document.querySelectorAll('[data-nexus-nav]').forEach(n=>{
   const k=n.dataset.nexusNav;n.querySelector('span').textContent=labels[k];
   n.onclick=()=>{
     if(k==='top')window.scrollTo(0,0);
     if(k==='apps')document.getElementById('nexus-apps')?.scrollIntoView({block:'start'});
     if(k==='quick')document.getElementById('quick-open')?.click();
     if(k==='network')location.href='/network-test';
     if(k==='settings')document.getElementById('appearance-open')?.click();
   };
   if(k==='apps'&&!document.getElementById('nexus-apps'))n.hidden=true;
 });
 const av=document.getElementById('av'), state=document.getElementById('nexus-assistant-state');
 if(av&&state){
   const mood=()=>{const v=av.dataset.voice;
     const words=fr?{listen:'Je t’écoute…',think:'Je réfléchis…',speak:'Je te réponds…',neutral:'En attente',suspicious:'Je n’ai pas compris'}:
     {listen:'Listening…',think:'Thinking…',speak:'Speaking…',neutral:'Ready',suspicious:'I did not understand'};
     state.textContent=state.dataset.voice==='1'?(words[v]||words.neutral):(fr?'Ton compagnon Portall':'Your Portall companion');
   };mood();new MutationObserver(mood).observe(av,{attributes:true,attributeFilter:['data-voice']});
 }
})();
</script>"""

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

def quick_html(speedtest=False, nexus=False):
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
