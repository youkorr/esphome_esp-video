// Portall Guition | Carte de contrôle du test Bluetooth et iAP2
// SPDX-License-Identifier: MIT
// No external resources. Uses the active Home Assistant session.
(() => {
  "use strict";
  // ha_send wraps this file with the exact, pre-approved URLs for this panel.
  if (window !== window.top) return;
  const pages = new Map();
  for (const link of links) {
    try {
      const url = new URL(link);
      if (url.origin === location.origin)
        pages.set(url.href, url.hash.slice("#portall-carplay:".length));
    } catch { /* Ignore a malformed launcher link. */ }
  }
  if (!pages.size) return;
  const NAME = "portall-carplay-panel";
  const norm = s => String(s || "").normalize("NFD").replace(/[\u0300-\u036f]/g,"")
    .toLowerCase().replace(/[^a-z0-9]/g,"");
  const roles = {
    etat: ["sensor", "carplayetatiap2", "carplaytatiap2"],
    bluetooth: ["sensor", "portallbluetoothhci", "carplayclebluetooth", "carplayclbluetooth"],
    jumeler: ["button", "carplayjumelageparsaisie"],
    rechercher: ["button", "carplayrechercheruniphone"],
    arreter: ["button", "carplayarreter", "carplayarrter"],
    code: ["text", "carplaycodedeliphone"]
  };
  const labels = { etat:"état iAP2", bluetooth:"Bluetooth HCI", jumeler:"jumelage par saisie",
    rechercher:"rechercher un iPhone", arreter:"arrêter", code:"code de l’iPhone" };
  const prompts = new Set(["enter_passkey","confirm_pairing"]);
  const live = new Set(["initializing","registering","discoverable","passkey_discoverable","bt_authenticated",
    ...prompts,"passkey_sent","pairing_confirmed","paired","rfcomm_open","detect_ok","link_sync","link_ready",
    "identification_requested","identification_sent"]);
  const views = {
    idle:["Connexion sans fil","Préparez votre iPhone","Touchez « Jumeler » pour une première connexion ou « Rechercher » pour un iPhone déjà associé."],
    cancelled:["Test arrêté","Prêt pour un essai","La recherche est arrêtée. Vos jumelages enregistrés sont conservés."],
    waiting_hci:["Bluetooth","Recherche en attente","Une fois la clé prête, terminez les autres recherches Bluetooth, puis relancez le test."],
    discoverable:["Recherche en cours","Sélectionnez le Guition","Sur l’iPhone, ouvrez Réglages → Bluetooth et touchez le nom du Guition."],
    passkey_discoverable:["Jumelage par saisie","Sélectionnez le Guition","Sur l’iPhone déverrouillé, ouvrez Réglages → Bluetooth. Touchez le Guition puis attendez les six chiffres."],
    enter_passkey:["Jumelage par saisie","Code de l’iPhone","Recopiez les six chiffres affichés sur votre iPhone, puis touchez Valider."],
    confirm_pairing:["Comparaison Bluetooth","Code de l’iPhone","Recopiez les six chiffres de votre iPhone. Validez ici et confirmez sur l’iPhone si demandé."],
    passkey_sent:["Bluetooth","Code transmis","Attendez la confirmation du jumelage par Bluetooth."],
    pairing_confirmed:["Bluetooth","Code vérifié","Confirmez le jumelage sur l’iPhone si nécessaire."],
    passkey_timeout:["Délai écoulé","Saisie expirée","La fenêtre de 25 secondes est terminée. Relancez le jumelage pour obtenir un nouveau code."],
    pairing_failed:["Bluetooth","Jumelage interrompu","Si aucun code ne s’est affiché, essayez « Jumeler » avec l’iPhone déverrouillé."],
    pairing_method_mismatch:["Mode incompatible","Autre méthode demandée","Le téléphone a proposé une autre méthode de jumelage. Essayez « Rechercher »."],
    passkey_not_requested:["Connexion enregistrée possible","Aucun code demandé","Le téléphone a demandé une liaison sans nouvelle saisie. Utilisez « Rechercher »."],
    bt_authenticated:["Bluetooth","Vérification en cours","Gardez l’iPhone déverrouillé. Attendez la prochaine étape."],
    paired:["Bluetooth","iPhone jumelé","Le Guition ouvre maintenant la liaison de données."],
    identification_requested:["Protocole iAP2","Identification demandée","L’iPhone demande la description du Guition."],
    identification_sent:["Protocole iAP2","Description envoyée","Le Guition attend la réponse de l’iPhone."],
    identification_accepted:["Protocole iAP2","Description acceptée","L’iPhone a reconnu la description Bluetooth du Guition. L’authentification de l’accessoire reste distincte."],
    identification_rejected:["Protocole iAP2","Description refusée","Relevez les numéros de champ « iAP2 rejected parameter » dans le journal ESPHome."],
    auth_required:["Fin du test","Certificat MFi requis","L’iPhone demande le certificat de l’accessoire. Le test s’arrête ici. Aucun code à ressaisir."],
    auth_rejected:["Fin du test","Authentification refusée","L’iPhone a refusé l’authentification de l’accessoire."],
    wifi_requested:["Fin du test","Demande Wi-Fi reçue","Le Guition n’a transmis aucun paramètre réseau. Aucune session média n’a démarré."],
    availability_message:["Fin du test","Disponibilité reçue","Le test a reçu le message de disponibilité. Aucune session média n’a démarré."],
    control_seen:["Fin du test","Message iAP2 reçu","Retrouvez son identifiant dans les journaux du Guition."],
    blocked:["Bluetooth","Arrêt incomplet","La fermeture de la connexion a échoué. Redémarrez le Guition avant un nouvel essai."]
  };
  const icons = {
    bt:'<path d="M5 6l13 12-6 4V2l6 4L5 18"/>',
    phone:'<rect x="5" y="2" width="14" height="20" rx="3"/><path d="M10 18h4M10 5h4"/>',
    search:'<circle cx="10.5" cy="10.5" r="7"/><path d="m16 16 5 5"/>',
    stop:'<rect x="5" y="5" width="14" height="14" rx="3" />',
    erase:'<path d="M21 5H8L2 12l6 7h13zM12 9l6 6M18 9l-6 6"/>',
    check:'<path d="m4 12 5 5L20 6"/>',
  };
  const icon = key => '<svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'+icons[key]+'</svg>';
  // Match by registry device first, then by the shared, normalized entity prefix.
  // Never pick the first match across multiple panels.
  function resolve(hass, device) {
    const states = hass.states || {}, registry = hass.entities || {};
    const wanted = norm(device);
    const dev = id => registry[id]?.device_id;
    const ids = Object.keys(states).filter(k=>/^(button|text|sensor)\./.test(k));
    function matches(role) {
      const [domain,...endings] = roles[role];
      return ids.filter(id => id.startsWith(domain+".") && (
        [id,states[id].attributes?.friendly_name,registry[id]?.original_name].some(name=>name && endings.some(s=>norm(name).endsWith(s))) ||
        (role==="etat" && String(states[id].state).startsWith("portall-iap2:"))));
    }
    const panels = matches("etat").filter(id=>{
      if (!wanted) return false;
      const d = hass.devices?.[dev(id)];
      return [id.split(".")[1], states[id].attributes?.friendly_name, d?.name, d?.name_by_user]
        .some(s => s && norm(s).replace(/carplaye?tatiap2$/, "") === wanted);
    });
    if (panels.length !== 1) return {error:panels.length ? "Plusieurs écrans détectés. Vérifiez le nom du Guition dans le lien Portall." :
      "Capteur « CarPlay - état iAP2 » introuvable. Vérifiez le nom du Guition et l’accès aux entités."};
    const etat = panels[0], owner = dev(etat);
    const prefix = norm(etat.split(".")[1]).replace(/carplaye?tatiap2$/,"");
    const result = {etat};
    for (const role of Object.keys(roles).slice(1)) {
      const found = matches(role).filter(id=>{
        if (owner) return dev(id) === owner;
        const suffix = roles[role].slice(1).find(s=>norm(id).endsWith(s));
        return prefix === wanted && !!suffix && norm(id.split(".")[1]).slice(0,-suffix.length)===prefix;
      });
      if (found.length === 1) result[role]=found[0];
    }
    return result;
  }
  const css = `
    :host {display:block;position:fixed;inset:0;z-index:2147483600;background:#07101e;
      overflow:auto;overscroll-behavior:contain;padding:12px;box-sizing:border-box;--ink:#f6fafc;--soft:#aabed2;--a:#5ce6c5;--line:#2c4056;
      --edge:clamp(20px,4vmin,44px);color:var(--ink);font:500 17px/1.4 system-ui,sans-serif;color-scheme:dark}
    *{box-sizing:border-box} [hidden]{display:none!important}
    .page {max-width:1500px;margin:auto;background:#0b1524;color:var(--ink);border-radius:24px;
      min-height:calc(100dvh - 24px);padding:var(--edge);
      display:flex;flex-direction:column;gap:clamp(12px,2.1vmin,26px);container-type:inline-size}
    header,footer,.row,.badge,.brand,.steps,.actions,.buttons {display:flex;align-items:center}
    header,footer,.row {justify-content:space-between;gap:12px}
    .brand {gap:12px;font-size:clamp(24px,3.8vmin,34px);font-weight:730;letter-spacing:-.04em}
    .logo {display:grid;grid-template-columns:repeat(2,11px);gap:3px;transform:rotate(-8deg)}
    .logo i {height:11px;background:var(--a);border-radius:3px}.logo i:last-child{opacity:.42}
    .badge {gap:7px;padding:8px 13px;border:1px solid var(--line);border-radius:30px;font-size:15px;color:var(--soft)}
    .badge[data-ready=yes]{color:var(--a);background:#123336;border-color:#215053}
    .title{margin-top:5px} h1,h2,p{margin:0} h1{font-size:clamp(32px,5.3vmin,52px);letter-spacing:-.045em;line-height:1.13}
    .title p{margin-top:6px;color:var(--soft);font-size:clamp(16px,2.35vmin,22px)}
    .surface {display:grid;gap:2.5cqw;grid-template-columns:1.04fr 1fr;align-items:center;flex:1;
      padding:clamp(22px,3.6vmin,42px);border:1px solid #2a435b;border-radius:22px;
      background:radial-gradient(ellipse at 86% 30%,#183653,#112237 68%);overflow:hidden}
    .eyebrow{display:flex;align-items:center;gap:10px;font-size:14px;letter-spacing:.11em;text-transform:uppercase;
      font-weight:740;color:var(--a);margin:0 0 12px}.eyebrow:before{content:"";height:8px;width:8px;border-radius:100%;background:currentColor}
    [data-warn=yes] .eyebrow{color:#ffcb78}
    h2 {font-size:clamp(29px,4.7vmin,46px);line-height:1.13;letter-spacing:-.035em;text-wrap:balance}
    .copy p{font-size:clamp(17px,2.5vmin,23px);color:#c1d3e3;max-width:42ch;text-wrap:balance;margin:15px 0 0;line-height:1.48}
    .art{width:100%;max-height:32vh;min-height:145px;justify-self:center}
    .steps {gap:6px;list-style:none;padding:0;margin:0;color:#9eb1c8}
    .steps li{flex:1;display:grid;gap:7px;font-size:clamp(14px,2.2vmin,19px)}
    .steps li:before{content:"";background:#31465a;border-radius:4px;height:5px}
    .steps .done{color:#cbfaf0}.steps .done:before{background:var(--a)}
    .steps .here{color:#ffe0a6}.steps .here:before{background:#ffbf65}
    button{line-height:1.1;font-family:inherit;font-weight:650;font-size:clamp(17px,2.5vmin,23px);
      border:1px solid #3b536b;border-radius:16px;min-height:clamp(58px,8.6vmin,88px);padding:10px 12px;
      background:#1b3047;color:var(--ink);display:flex;align-items:center;justify-content:center;gap:10px;
      touch-action:manipulation;cursor:pointer;-webkit-tap-highlight-color:transparent;user-select:none}
    button.close{min-height:44px;font-size:16px;padding:8px 15px;border-radius:22px}
    button:disabled{opacity:.44;cursor:default}button:enabled:active{filter:brightness(.77)}
    button:focus-visible{outline:3px solid white;outline-offset:3px}
    button.primary{background:var(--a);color:#072822;border-color:transparent}
    .actions{gap:14px}.actions button{flex:1}.actions .stop{color:#ffd2c9;background:#3c2228;border-color:#683c42}
    .buttons{display:grid;grid-template-columns:repeat(3,1fr);gap:10px;width:100%;max-width:520px;justify-self:center}
    .buttons button{min-height:clamp(52px,8.1vmin,86px);font-size:clamp(21px,3.5vmin,32px);font-variant-numeric:tabular-nums}
    .buttons .ok{font-size:clamp(16px,2.5vmin,24px);padding:8px;gap:4px}
    .code{display:flex;gap:9px;margin:22px 0 10px}.code i{height:20px;width:20px;border:2px solid #819eba;border-radius:50%}
    .code i.filled{background:var(--a);border-color:var(--a)}
    .timer{font-size:16px;font-variant-numeric:tabular-nums;color:#c4d5e6}
    .note{border-radius:12px;color:#ffe4b6;background:#392d21;padding:12px 16px}
    footer{font-size:14px;color:#9eb1c8;flex-wrap:wrap}
    #detail {font:500 14px/1.4 ui-monospace,monospace;overflow-wrap:anywhere}
    @container(max-width:820px){
      .surface{grid-template-columns:1fr;align-content:center;gap:24px}
      .art{grid-row:1;max-height:27vh}.copy{text-align:center}.copy p{margin:12px auto 0}
      .eyebrow,.code{justify-content:center}.code{margin:15px 0 7px}
      .buttons{max-width:560px}
    }
    @container(max-width:530px){
      .brand{display:none} button.close{font-size:14px;padding:7px}
      .actions {flex-direction:column;gap:9px}.actions button{width:100%}.steps li{font-size:12px}
      .steps{gap:4px}.badge{font-size:13px;padding:7px}.badge svg{display:none}
      .surface{padding:18px 13px}.art{min-height:104px;max-height:20vh}.copy p{font-size:16px}
      .buttons{gap:7px}.buttons button{padding:6px}.ok svg{display:none}.eyebrow{font-size:12px}
    }
    @media (max-width:560px) {
      .page{gap:12px;padding:16px}.steps{display:none}.art{max-height:16vh}
      .surface{gap:14px}.title p{margin-top:3px}
    }
    @media (max-height:720px) {
      .page{gap:11px;padding:16px 21px}.surface{padding:15px 20px}
      .title p,.steps{display:none}.art{max-height:190px}
      .buttons{gap:6px}.buttons button{min-height:46px;padding:7px}
    }
    @media (max-height:880px) {.entering .title,.entering .steps{display:none}}
  `;
  // Original diagram of the phone and display. It represents the test,
  // never a projection of the phone or a simulated success state.
  const art = `<svg class="art" viewBox="0 0 442 252" aria-hidden="true" fill="none">
    <defs>
      <linearGradient id="glass" x2="1" y2="1">
        <stop stop-color="#4184a5"/><stop offset="1" stop-color="#153050"/>
      </linearGradient>
      <linearGradient id="metal" x2="0.9" y2="1">
        <stop stop-color="#9ccadb"/><stop offset="1" stop-color="#426083"/>
      </linearGradient>
    </defs>
    <ellipse cx="227" cy="224" rx="184" ry="15" fill="#071729" opacity=".48"/>
    <g transform="translate(165 39) rotate(-5 128 86)">
      <rect x="4" y="6" width="245" height="174" rx="21" fill="#0b172b"/>
      <rect width="245" height="174" rx="21" fill="#0c2036" stroke="url(#metal)" stroke-width="3"/>
      <rect x="11" y="11" width="223" height="152" rx="13" fill="url(#glass)"/>
      <path d="M11 103Q45 57 112 90T234 53v96q0 14-14 14H24q-13 0-13-14Z" fill="#163a57" opacity=".6"/>
      <g transform="translate(100 61)" fill="#67e8cb">
        <rect width="23" height="23" rx="6"/><rect x="29" width="23" height="23" rx="6"/>
        <rect y="29" width="23" height="23" rx="6"/><rect x="29" y="29" width="23" height="23" rx="6" opacity=".42"/>
      </g>
    </g>
    <g transform="translate(40 43) rotate(7 48 90)">
      <rect x="3" y="3" width="92" height="178" rx="21" fill="#0a1626"/>
      <rect width="92" height="178" rx="21" fill="#0a1a2c" stroke="url(#metal)" stroke-width="3"/>
      <rect x="7" y="7" width="78" height="164" rx="15" fill="url(#glass)"/>
      <path d="M35 16h22M33 162h26" stroke="#122740" stroke-width="6" stroke-linecap="round"/>
      <path d="M31 77l29 26-14 11V65l14 11-29 26" stroke="#baf8ed" stroke-width="5" stroke-linejoin="round" stroke-linecap="round"/>
    </g>
    <g stroke="#70f6d7" stroke-width="6" stroke-linecap="round">
      <path d="M145 116q11 13 0 26"/><path d="M159 103q23 26 0 52" opacity=".75"/>
      <path d="M174 91q36 38 0 76" opacity=".45"/>
    </g></svg>`;
  const markup = `<style>${css}</style><main class="page" lang="fr">
    <header><button class="close" data-k="close" aria-label="Retour au tableau de bord">‹ Tableau de bord</button><div class="brand"><span class="logo"><i></i><i></i><i></i><i></i></span>Portall</div>
      <div class="badge">${icon("bt")}<span id="hci">Bluetooth</span></div></header>
    <div class="title"><h1>CarPlay sans fil</h1><p>Guition · Test de connexion</p></div>
    <section class="surface">
      <div class="copy">
        <div aria-live="polite" aria-atomic="true"><div class="eyebrow"></div><h2></h2><p></p></div>
        <div id="entry" hidden><div class="code" role="img">${"<i></i>".repeat(6)}</div><div class="timer"></div></div>
      </div>
      ${art}
      <div class="buttons" role="group" aria-label="Clavier de jumelage" hidden>
      ${Array.from("123456789").map(k=>'<button data-k="'+k+'">'+k+'</button>').join("")}
      <button data-k="erase" aria-label="Effacer le dernier chiffre">${icon("erase")}</button>
      <button data-k="0">0</button><button class="ok primary" data-k="send">${icon("check")}Valider</button></div>
    </section>
    <ol class="steps" aria-label="Étapes du test"><li>Bluetooth</li><li>iPhone</li><li>Identification</li><li>Certificat</li></ol>
    <div class="note" role="alert" hidden></div>
    <div class="actions">
      <button class="primary" data-k="jumeler">${icon("phone")}Jumeler</button>
      <button data-k="rechercher">${icon("search")}Rechercher</button>
      <button class="stop" data-k="arreter" hidden>${icon("stop")}Arrêter</button>
    </div>
    <footer><span>Essai iAP2 · Sans vidéo ni audio</span><span id="detail"></span></footer>
  </main>`;
  class PortallCarPlay extends HTMLElement {
    #code="";
    #inflight=false;
    #pending=false;
    #epoch=0;
    #identified="";
    #expires=0;
    #last="";
    #result="";
    #t;
    constructor(){
      super();
      this.attachShadow({mode:"open"}).innerHTML=markup;
      this.$=s=>this.shadowRoot.querySelector(s);
      this.shadowRoot.addEventListener("click",e=>{
        const b=e.target.closest("button");
        if (!b || b.disabled) return;
        if (b.dataset.k === "close") {
          history.replaceState(history.state, "", location.pathname + location.search);
          syncPage();
          return;
        }
        // Re-read the live state on every press, even between refreshes.
        syncPage();
        if (this.isConnected && !b.disabled && !b.hidden) this.action(b.dataset.k);
      });
      this.onVisibility=()=>{ if (document.hidden) this.clear(); else this.update(); };
      this.hide=()=>this.clear();
    }
    connectedCallback(){
      document.addEventListener("visibilitychange",this.onVisibility);
      window.addEventListener("pagehide",this.hide);
      this.update();
    }
    disconnectedCallback(){
      document.removeEventListener("visibilitychange",this.onVisibility);
      window.removeEventListener("pagehide",this.hide);
      clearInterval(this.#t);
      this.#last="";this.#identified="";this.clear();
    }
    clear(){ this.#code=""; this.paintDigits(); }
    paintDigits(){
      this.shadowRoot.querySelectorAll(".code i").forEach((el,i)=>el.classList.toggle("filled",i<this.#code.length));
      this.$(".code").setAttribute("aria-label",this.#code.length+" chiffres sur 6");
      this.$(".ok").disabled=this.#code.length!==6 || this.#pending || this.#inflight;
      this.$('[data-k="erase"]').disabled=!this.#code.length || this.#pending || this.#inflight;
    }
    available(id){ const x=this.h?.states?.[id];return !!x && x.state!=="unavailable"; }
    timer(){
      const remaining=Math.max(0,Math.ceil((this.#expires-Date.now())/1000));
      if (!remaining) {
        clearInterval(this.#t); this.clear();
        this.$(".buttons").hidden=true;
        this.$(".timer").textContent="Délai écoulé · En attente du Guition";
      } else {
        this.$(".timer").textContent=this.#pending?"Envoi effectué · En attente du Guition":remaining+" s restantes";
      }
    }
    update(){
      if (!this.device || !this.h?.states || !this.isConnected) return;
      const h=this.h, st=h.states;
      if (!this.binding || this.binding.error || Object.keys(roles).some(k=>!st[this.binding[k]]) ||
          this.registry!==h.entities || this.devices!==h.devices) {
        this.binding=resolve(h,this.device);
        this.registry=h.entities; this.devices=h.devices;
      }
      const m=this.binding;
      const state=st[m.etat], raw=state?.state || "";
      const online=h.connected!==false && (!h.connection || h.connection.connected!==false);
      const seen=online && /^portall-iap2:[a-z0-9_]+$/.test(raw);
      const val=seen?raw.slice("portall-iap2:".length):"";
      const controller=online ? st[m.bluetooth]?.state : "";
      const ready=controller==="portall-hci:ready";
      const missing=Object.keys(roles).filter(k=>!this.available(m[k]));
      const gate=online && !m.error && seen && ready && !missing.length;
      const key=[val,state?.last_changed,controller,online,m.error,missing.join(),...Object.keys(roles).map(k=>m[k])].join("|");
      const change=key!==this.#last;
      if(change) {
        this.#epoch++;
        this.#last=key;this.#result="";this.#pending=false;this.clear();
        clearInterval(this.#t);
        if(prompts.has(val)&&gate){
          const stamp=Date.parse(state.last_changed);
          this.#expires=Number.isFinite(stamp)?Math.min(stamp,Date.now())+25000:Date.now()+25000;
        } else this.#expires=0;
      }
      if (val==="identification_accepted") this.#identified=m.etat;
      else if (!gate || !val.startsWith("auth_")) this.#identified="";
      this.stage=val; this.enabled=gate;
      const entering=gate&&prompts.has(val);
      const active=live.has(val);
      const problem=m.error || (missing.length && online ? "Entités absentes ou indisponibles · "+missing.map(k=>labels[k]).join(", "):"");
      let copy=views[val];
      if (!copy && active) copy=["Connexion en cours","Échange avec l’iPhone","Le Guition prépare la liaison iAP2."];
      if (!copy) copy=["Résultat du test","Liaison interrompue","Consultez le dernier état iAP2 ci-dessous et le journal ESPHome du Guition."];
      if (!ready) copy=["Contrôleur USB","Bluetooth indisponible", controller==="portall-hci:disabled"?
        "Réactivez le Bluetooth du Guition.":"Vérifiez la clé USB du Guition et attendez que le Bluetooth soit prêt."];
      if (!seen) copy=["État indisponible","En attente du Guition","Vérifiez la connexion ESPHome du panneau dans Home Assistant."];
      if (problem) copy=["Configuration","Vérifiez les entités",problem];
      if (!online) copy=["Hors connexion","Home Assistant déconnecté","Les commandes sont suspendues jusqu’au retour de la connexion."];
      const put=(sel,t)=>{const el=this.$(sel); if(el.textContent!==t)el.textContent=t;};
      this.$(".badge").dataset.ready=ready?"yes":"no";
      put("#hci", ready?"Bluetooth prêt":"Bluetooth indisponible");
      put(".eyebrow",copy[0]);put("h2",copy[1]);put(".copy p",copy[2]);
      put("#detail",seen?val:"");
      this.$(".page").classList.toggle("entering",entering);
      this.$(".surface").dataset.warn=(!gate || /auth_|failed|timeout|rejected|mismatch|blocked|not_requested/.test(val))?"yes":"no";
      this.$("#entry").hidden=!entering;
      this.$(".buttons").hidden=!entering || this.#expires<=Date.now();
      this.$(".art").style.display=entering?"none":"";
      const canStop=online && this.available(m.arreter) && active;
      for(const role of ["jumeler","rechercher","arreter"]){
        const el=this.$('[data-k="'+role+'"]');
        el.hidden=role==="arreter"?!canStop:active;
        el.disabled=this.#inflight || (role==="arreter"?!canStop:!gate||active||val==="blocked");
      }
      this.$(".actions").hidden=active?!canStop:!gate;
      this.$(".note").hidden=!this.#result;put(".note",this.#result);
      this.$(".steps").hidden=!gate;
      const done=this.#identified && this.#identified===m.etat?3:
        /^(paired|rfcomm_open|detect_ok|link_|control_|identification_|auth_|wifi_requested|availability_message)/.test(val)?2:1;
      this.shadowRoot.querySelectorAll(".steps li").forEach((li,i)=>{
        const current=val.startsWith("auth_")?3:active?done:-1;
        li.className=i<done?"done":i===current?"here":"";
      });
      if(entering){
        if(change)this.#t=setInterval(()=>this.timer(),500);
        this.timer();
        this.shadowRoot.querySelectorAll(".buttons button").forEach(b=>b.disabled=this.#pending||this.#inflight);
        this.paintDigits();
      }
    }
    async action(k){
      if(!this.isConnected || document.hidden || this.#inflight) return;
      this.update();
      const m=this.binding;
      const input=prompts.has(this.stage) && this.enabled && Date.now()<this.#expires && !this.#pending;
      if (k==="erase" || /^[0-9]$/.test(k)){
        if(!input) return;
        this.#code=(k==="erase"?this.#code.slice(0,-1):(this.#code+k).slice(0,6));
        this.paintDigits(); return;
      }
      const send=k==="send";
      if(send && (!input || !/^[0-9]{6}$/.test(this.#code))) return;
      if(!send && (!["jumeler","rechercher","arreter"].includes(k) ||
          this.$('[data-k="'+k+'"]').disabled || this.$('[data-k="'+k+'"]').hidden)) return;
      const epoch=this.#epoch;
      this.#inflight=true;this.#result="";
      try {
        const payload={entity_id:m[send?"code":k]};
        if(send){payload.value=this.#code;this.#pending=true;}
        this.clear();this.update();
        await this.h.callService(send?"text":"button",send?"set_value":"press",payload);
        if(send && epoch===this.#epoch && this.stage==="confirm_pairing"){
          // A non-matching comparison can be retried while the same prompt is live.
          setTimeout(()=>{
            if(this.isConnected && this.#epoch===epoch && Date.now()<this.#expires){
              this.#pending=false;
              this.#result="Si le Guition attend encore, vérifiez les chiffres sur l’iPhone.";
              this.update();
            }
          },2500);
        }
      } catch {
        if(epoch===this.#epoch){
          this.#result="Envoi impossible. Vérifiez la connexion et les droits de cet utilisateur.";
          this.#pending=false;
        }
      } finally {
        this.#inflight=false;this.update();
      }
    }
  }

  // Only watch Home Assistant while this pairing page is actually open.
  // Removing the element also cancels the keypad and clears any partial code.
  let panel, watcher;
  function syncPage() {
    const device = pages.get(location.href);
    if (panel && (!panel.isConnected || panel.device !== device || document.hidden)) {
      panel.remove();
      panel = null;
      clearInterval(watcher);
    }
    if (!device || !document.body || document.hidden) return;
    if (!panel) {
      if (!customElements.get(NAME)) customElements.define(NAME, PortallCarPlay);
      panel = document.createElement(NAME);
      panel.device = device;
      document.body.appendChild(panel);
      watcher = setInterval(syncPage, 250);
    }
    const hass = document.querySelector("home-assistant")?.hass;
    // HA replaces its state snapshot on each event. Avoid repeatedly
    // rewriting the page or scanning the whole registry while it is quiet.
    const online = !!hass?.states && hass.connected !== false && hass.connection?.connected !== false;
    if (panel.snapshot !== hass || panel.online !== online) {
      panel.snapshot = hass;
      panel.online = online;
      panel.h = hass?.states ? hass : {connected:false, states:{}};
      panel.update();
    }
  }
  window.addEventListener("hashchange", syncPage);
  window.addEventListener("popstate", syncPage);
  window.addEventListener("pageshow", syncPage);
  document.addEventListener("visibilitychange", syncPage);
  document.addEventListener("DOMContentLoaded", syncPage, {once:true});
})();
