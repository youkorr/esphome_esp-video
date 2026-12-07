// SPDX-License-Identifier: MIT
// Copyright (c) 2024-2026 youkorr
// Part of Portall: https://github.com/youkorr/esphome_esp-video
//
// The widgets: what each one shows, the settings it takes, and the data it is
// drawn from. Shared by board.html (the board on the Portall screen) and
// editor.html (where the board is laid out), so the editor's preview is the
// board itself, drawn by the same code from the same data.
//
// Nothing here fetches anything. The Windows host (PortallWidgets.cs) feeds
// every page through window.chrome.webview: the PC's state from
// PortallMonitor.exe, the servers' answers it fetched itself with keys this
// page never sees, and the layout it keeps on disk.
'use strict';
const PW = (function () {

  // ------------------------------------------------------------ the host

  const host = window.chrome && window.chrome.webview;
  function send(message) { if (host) host.postMessage(message); }
  function listen(handler) {
    if (!host) return;
    host.addEventListener('message', (event) => {
      let data = event.data;
      if (typeof data === 'string') { try { data = JSON.parse(data); } catch (e) { return; } }
      if (data && typeof data === 'object') handler(data);
    });
  }

  // ------------------------------------------------------------- formats

  const FR = 'fr-FR';
  const NB = ' ';
  function num(value, decimals) {
    if (value === null || value === undefined || !isFinite(value)) return '—';
    const d = decimals || 0;
    return Number(value).toLocaleString(FR, { minimumFractionDigits: d, maximumFractionDigits: d });
  }
  const UNITS = ['o', 'Ko', 'Mo', 'Go', 'To', 'Po'];
  function unitOf(n, base) { let i = 0; while (n >= base * 0.995 && i < UNITS.length - 1) { n /= base; i++; } return i; }
  // Two decimals below ten, one below a hundred, and none that are zeros:
  // 1,96 / 2 To rather than 2 / 2 To for a disk that is nearly full.
  function inUnit(n, i, base) {
    const v = n / Math.pow(base, i);
    const d = i === 0 ? 0 : v < 10 ? 2 : v < 100 ? 1 : 0;
    return Number(v).toLocaleString(FR, { maximumFractionDigits: d });
  }
  // Windows counts in 1024 and says Go; a server's disks are sold in 1000.
  function bytes(n, base) {
    base = base || 1024;
    if (n === null || n === undefined || !(n >= 0)) return '—';
    const i = unitOf(n, base);
    return inUnit(n, i, base) + ' ' + UNITS[i];
  }
  function pair(used, total, base) {
    base = base || 1024;
    if (!(total > 0) || !(used >= 0)) return '—';
    const i = unitOf(total, base);
    return inUnit(used, i, base) + ' / ' + inUnit(total, i, base) + ' ' + UNITS[i];
  }
  function rate(bytesPerSecond) {
    if (!(bytesPerSecond >= 0)) return ['—', ''];
    const bits = bytesPerSecond * 8;
    if (bits >= 1e9) return [num(bits / 1e9, 2), 'Gb/s'];
    if (bits >= 1e6) return [num(bits / 1e6, bits >= 1e8 ? 0 : 1), 'Mb/s'];
    if (bits >= 1e3) return [num(bits / 1e3, 0), 'kb/s'];
    return [num(bits, 0), 'b/s'];
  }
  function pct(v) { return v === null || v === undefined || !isFinite(v) ? '—' : num(v, 0) + NB + '%'; }
  function temp(v) { return v === null || v === undefined || !isFinite(v) ? '—' : num(v, 0) + NB + '°C'; }
  function clockTime(seconds) {
    if (!(seconds >= 0)) return '';
    seconds = Math.floor(seconds);
    const h = Math.floor(seconds / 3600), m = Math.floor(seconds / 60) % 60, s = seconds % 60;
    return (h ? h + ':' + String(m).padStart(2, '0') : m) + ':' + String(s).padStart(2, '0');
  }
  function since(seconds) {
    if (!(seconds >= 0)) return '';
    const d = Math.floor(seconds / 86400), h = Math.floor(seconds / 3600) % 24, m = Math.floor(seconds / 60) % 60;
    if (d) return d + NB + 'j' + (d < 3 && h ? ' ' + h + NB + 'h' : '');
    if (h) return h + NB + 'h' + (m ? ' ' + m + NB + 'min' : '');
    return m + NB + 'min';
  }
  function ago(date) {
    const t = Date.parse(date);
    if (!isFinite(t)) return '';
    const s = (Date.now() - t) / 1000;
    if (s < 3600) return 'à l’instant';
    if (s < 86400) return 'il y a ' + Math.round(s / 3600) + NB + 'h';
    return 'il y a ' + Math.round(s / 86400) + NB + 'j';
  }
  // "AMD Ryzen 7 5800X 8-Core Processor" -> "Ryzen 7 5800X",
  // "NVIDIA GeForce RTX 4070" -> "RTX 4070": what fits beside a label.
  function shortName(name) {
    if (!name) return '';
    return String(name).replace(/\b\d+-Core\b/gi, ' ').replace(/\b\d+(st|nd|rd|th) Gen\b/gi, ' ').replace(/\((R|TM|C)\)/gi, ' ').replace(/\b(AMD|Intel|NVIDIA|GeForce|Radeon\(TM\)|Core|Processor|CPU|Graphics|with Radeon Graphics)\b/gi, ' ')
      .replace(/@.*$/, ' ').replace(/\s+/g, ' ').trim().slice(0, 24);
  }
  const esc = (text) => String(text === null || text === undefined ? '' : text)
    .replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);

  // ------------------------------------------------------------- the data

  const HISTORY = 120;   // two minutes of one sample a second
  const S = { status: null, scan: null, cover: null, coverId: 0, servers: {}, serverList: [], hist: {}, at: 0 };
  const watchers = [];
  function onChange(fn) { watchers.push(fn); }
  function push(key, value) {
    const list = S.hist[key] || (S.hist[key] = []);
    list.push(value === null || value === undefined || !isFinite(value) ? null : Number(value));
    if (list.length > HISTORY) list.splice(0, list.length - HISTORY);
  }
  function feed(m) {
    if (m.t === 'status') {
      S.status = m;
      S.at = Date.now();
      push('cpu', m.cpu);
      push('gpu', m.gpu);
      push('ram', m.ram && m.ram[1] > 0 ? 100 * m.ram[0] / m.ram[1] : null);
      push('vram', m.vram && m.vram[1] > 0 ? 100 * m.vram[0] / m.vram[1] : null);
      push('down', m.net ? m.net[0] : null);
      push('up', m.net ? m.net[1] : null);
    } else if (m.t === 'scan') {
      S.scan = m;
    } else if (m.t === 'cover') {
      if (typeof m.data !== 'string') return;
      const type = m.data.slice(0, 4) === '/9j/' ? 'image/jpeg' : 'image/png';
      S.coverId = m.id;
      S.cover = 'data:' + type + ';base64,' + m.data;
    } else if (m.t === 'servers') {
      S.serverList = Array.isArray(m.list) ? m.list : [];
    } else if (m.t === 'server') {
      S.servers[m.id] = m;
      const view = m.ok ? (m.kind === 'unraid' ? unraidView(m.raw) : proxmoxView(m.raw)) : null;
      m.view = view;
      if (view && view.cpu !== undefined) push('srv:' + m.id, view.cpu);
    } else {
      return;
    }
    for (const fn of watchers) { try { fn(m); } catch (e) { console.error(e); } }
  }

  // ---------------------------------------------------- server answers

  // Unraid answers each GraphQL section on its own, so a field an older
  // Unraid lacks costs that section, not the widget.
  function gq(raw, section) { const r = raw && raw[section]; return r && r.data ? r.data : null; }
  const DISK_NAMES = { parity: 'Parité', parity2: 'Parité 2', cache: 'Cache', flash: 'Clé USB' };
  function diskName(name) {
    if (!name) return '?';
    if (DISK_NAMES[name]) return DISK_NAMES[name];
    const m = /^disk(\d+)$/.exec(name);
    if (m) return 'Disque ' + m[1];
    const c = /^cache(\d+)$/.exec(name);
    if (c) return 'Cache ' + c[1];
    return name;
  }
  function unraidView(raw) {
    const v = { disks: [], missing: [] };
    for (const section of ['array', 'metrics', 'docker', 'vms', 'vars', 'parity'])
      if (!gq(raw, section)) v.missing.push(section);
    const vars = gq(raw, 'vars');
    if (vars && vars.vars) { v.name = vars.vars.name; v.version = vars.vars.version; }
    const array = gq(raw, 'array') && gq(raw, 'array').array;
    if (array) {
      v.state = array.state;
      const k = array.capacity && array.capacity.kilobytes;
      if (k && +k.total > 0) v.cap = { used: +k.used * 1024, total: +k.total * 1024 };
      const add = (d, kind) => {
        if (!d || !(+d.size > 0) || /^DISK_NP/.test(d.status || '')) return;   // an empty slot
        const fsSize = +d.fsSize, fsUsed = +d.fsUsed;
        v.disks.push({
          name: diskName(d.name), kind, status: d.status || '',
          temp: Number.isFinite(d.temp) ? d.temp : null,
          spinning: d.isSpinning !== false,
          size: +d.size * 1024,
          pct: fsSize > 0 && fsUsed >= 0 ? 100 * fsUsed / fsSize : null,
        });
      };
      (array.parities || []).forEach((d) => add(d, 'parity'));
      (array.disks || []).forEach((d) => add(d, 'data'));
      (array.caches || []).forEach((d) => add(d, 'cache'));
    }
    const parity = gq(raw, 'parity');
    if (parity && parity.array && parity.array.parityCheckStatus) v.parity = parity.array.parityCheckStatus;
    const metrics = gq(raw, 'metrics') && gq(raw, 'metrics').metrics;
    if (metrics) {
      if (metrics.cpu && isFinite(metrics.cpu.percentTotal)) v.cpu = metrics.cpu.percentTotal;
      if (metrics.memory && +metrics.memory.total > 0)
        v.mem = { used: +metrics.memory.used, total: +metrics.memory.total,
                  pct: isFinite(metrics.memory.percentTotal) ? metrics.memory.percentTotal : 100 * metrics.memory.used / metrics.memory.total };
    }
    const docker = gq(raw, 'docker') && gq(raw, 'docker').docker;
    if (docker && Array.isArray(docker.containers))
      v.docker = { running: docker.containers.filter((c) => c.state === 'RUNNING').length, total: docker.containers.length };
    const vms = gq(raw, 'vms') && gq(raw, 'vms').vms;
    const domains = vms && (vms.domains || vms.domain);
    if (Array.isArray(domains))
      v.vms = { running: domains.filter((d) => d.state === 'RUNNING').length, total: domains.length };
    return v;
  }
  function proxmoxView(raw) {
    const data = raw && raw.resources && raw.resources.data;
    const v = { nodes: [], guests: [] };
    if (!Array.isArray(data)) { v.error = 'réponse inattendue'; return v; }
    for (const r of data) {
      if (r.type === 'node') {
        v.nodes.push({ name: r.node || r.name, online: r.status === 'online', cpu: 100 * (r.cpu || 0),
                       mem: r.mem, maxmem: r.maxmem, uptime: r.uptime });
      } else if ((r.type === 'qemu' || r.type === 'lxc') && !r.template) {
        v.guests.push({ id: r.vmid, kind: r.type === 'qemu' ? 'VM' : 'CT', name: r.name || String(r.vmid),
                        running: r.status === 'running', mem: r.mem, maxmem: r.maxmem, node: r.node });
      }
    }
    v.guests.sort((a, b) => (b.running - a.running) || (a.id - b.id));
    // A token Proxmox lets in but gives no right sees an empty cluster.
    if (!v.nodes.length && !v.guests.length) v.error = 'le jeton ne voit rien : donne-lui le rôle PVEAuditor sur /';
    const online = v.nodes.filter((n) => n.online);
    if (online.length) {
      v.cpu = online.reduce((s, n) => s + n.cpu, 0) / online.length;
      const mem = online.reduce((s, n) => s + (n.mem || 0), 0), max = online.reduce((s, n) => s + (n.maxmem || 0), 0);
      if (max > 0) v.mem = { used: mem, total: max, pct: 100 * mem / max };
      v.uptime = Math.min.apply(null, online.map((n) => n.uptime || 0));
    }
    return v;
  }

  // -------------------------------------------------------------- drawing

  const C = 2 * Math.PI * 50;
  function ringSvg() {
    return '<svg viewBox="0 0 120 120" aria-hidden="true"><circle cx="60" cy="60" r="50" fill="none" stroke="var(--track)" stroke-width="11"/>' +
      '<circle data-k="arc" cx="60" cy="60" r="50" fill="none" stroke="var(--a)" stroke-width="11" stroke-linecap="round" ' +
      'transform="rotate(-90 60 60)" stroke-dasharray="' + C.toFixed(1) + '" stroke-dashoffset="' + C.toFixed(1) + '"/></svg>';
  }
  function setRing(el, value) {
    const arc = el.querySelector('[data-k=arc]');
    if (!arc) return;
    const p = Math.max(0, Math.min(100, value || 0)) / 100;
    arc.setAttribute('stroke-dashoffset', (C * (1 - p)).toFixed(1));
    arc.style.opacity = value === null || value === undefined ? '0' : '1';
  }
  let gradients = 0;
  function graphSvg(lines) {
    const id = 'g' + (++gradients);
    let out = '<svg viewBox="0 0 240 80" preserveAspectRatio="none" aria-hidden="true"><defs>';
    lines.forEach((color, i) => {
      out += '<linearGradient id="' + id + i + '" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="' + color +
        '" stop-opacity=".38"/><stop offset="1" stop-color="' + color + '" stop-opacity="0"/></linearGradient>';
    });
    out += '</defs><g stroke="rgba(120,145,190,.14)" vector-effect="non-scaling-stroke">' +
      '<line x1="0" y1="20" x2="240" y2="20"/><line x1="0" y1="40" x2="240" y2="40"/><line x1="0" y1="60" x2="240" y2="60"/></g>';
    lines.forEach((color, i) => {
      out += '<path data-k="area' + i + '" fill="url(#' + id + i + ')"/>' +
        '<path data-k="line' + i + '" fill="none" stroke="' + color + '" stroke-width="2" vector-effect="non-scaling-stroke" stroke-linejoin="round"/>';
    });
    return out + '</svg>';
  }
  function setGraph(el, series, max) {
    series.forEach((values, i) => {
      const line = el.querySelector('[data-k=line' + i + ']'), area = el.querySelector('[data-k=area' + i + ']');
      if (!line) return;
      const pts = [];
      const n = values.length;
      values.forEach((v, j) => {
        if (v === null) return;
        const x = n < 2 ? 240 : 240 * (HISTORY - n + j) / (HISTORY - 1);
        pts.push([x, 78 - 74 * Math.max(0, Math.min(1, v / max))]);
      });
      if (pts.length < 2) { line.setAttribute('d', ''); if (area) area.setAttribute('d', ''); return; }
      const d = pts.map((p, j) => (j ? 'L' : 'M') + p[0].toFixed(1) + ' ' + p[1].toFixed(1)).join(' ');
      line.setAttribute('d', d);
      if (area) area.setAttribute('d', d + ' L' + pts[pts.length - 1][0].toFixed(1) + ' 80 L' + pts[0][0].toFixed(1) + ' 80 Z');
    });
  }
  const ICONS = {
    prev: '<svg viewBox="0 0 24 24"><path d="M6 5h2v14H6zM20 5v14L9 12z"/></svg>',
    next: '<svg viewBox="0 0 24 24"><path d="M16 5h2v14h-2zM4 5l11 7-11 7z"/></svg>',
    play: '<svg viewBox="0 0 24 24"><path d="M7 4l13 8-13 8z"/></svg>',
    pause: '<svg viewBox="0 0 24 24"><path d="M6 4h4v16H6zM14 4h4v16h-4z"/></svg>',
  };
  function level(value, warn, hot) {
    if (value === null || value === undefined || !isFinite(value)) return '';
    if (hot > 0 && value >= hot) return 'hot';
    if (warn > 0 && value >= warn) return 'warn';
    return '';
  }
  function tone(node, cls) {
    if (!node) return;
    node.classList.remove('warn-t', 'hot-t');
    if (cls) node.classList.add(cls + '-t');
  }
  function toneBar(node, cls) {
    if (!node) return;
    node.classList.remove('warn-b', 'hot-b');
    if (cls) node.classList.add(cls + '-b');
  }
  function q(el, k) { return el.querySelector('[data-k="' + k + '"]'); }
  function txt(el, k, value) { const n = q(el, k); if (n && n.textContent !== value) n.textContent = value; return n; }

  // ------------------------------------------------------------- the types

  // A field: k (key), l (label), kind, def (default), and for a choice, opts
  // as [value, label] pairs. 'server' lists the servers of the widget's kind.
  const COMMON = [
    { k: 'card', l: 'Fond du widget', kind: 'seg', opts: [['glass', 'Verre'], ['solid', 'Plein'], ['none', 'Aucun']], def: 'glass' },
    { k: 'accent', l: 'Couleur', kind: 'swatch', def: '' },
  ];
  const THEMES = [['midnight','Prism Nuit'],['dusk','Prism Crépuscule'],['daylight','Prism Clair'],['obsidian','Prism Obsidienne'],['opal','Prism Opale'],['spectrum','Prism Spectre'],['amber','Prism Ambre'],['classic','Classique']];
  const SWATCHES = ['#38bdf8', '#a78bfa', '#34d399', '#fbbf24', '#fb7185', '#f472b6', '#e2e8f0'];
  const STYLE = { k: 'style', l: 'Style', kind: 'seg', opts: [['ring', 'Anneau'], ['bar', 'Barre'], ['graph', 'Courbe'], ['number', 'Chiffre']], def: 'ring' };
  const WARN = (d) => ({ k: 'warn', l: 'Orange à partir de', kind: 'number', def: d, min: 0, max: 100, unit: '%' });
  const HOT = (d) => ({ k: 'hot', l: 'Rouge à partir de', kind: 'number', def: d, min: 0, max: 100, unit: '%' });
  const LABEL = (d) => ({ k: 'label', l: 'Titre', kind: 'text', def: d });

  function metric(spec) {
    return {
      group: 'pc', name: spec.name, size: [220, 190], min: [140, 110], accent: spec.accent, cls: 'metric',
      fields: [LABEL(''), STYLE, WARN(spec.warn), HOT(spec.hot)],
      detail: spec.detail,
      html(o) {
        let body;
        if (o.style === 'bar') {
          body = '<div class="lines"><div class="big v" data-k="v">—</div><div class="bar"><i data-k="bar"></i></div><div class="sub" data-k="sub"></div></div>';
        } else if (o.style === 'graph') {
          body = '<div class="gv"><span class="big v" data-k="v">—</span><span class="sub" data-k="sub"></span></div><div class="graph">' + graphSvg(['var(--a)']) + '</div>';
        } else if (o.style === 'number') {
          body = '<div class="num"><div class="big v" data-k="v">—</div><div class="sub" data-k="sub"></div></div>';
        } else {
          body = '<div class="ring">' + ringSvg() + '<div class="in"><div class="big v" data-k="v">—</div><div class="sub" data-k="sub"></div></div></div>';
        }
        return '<div class="head"><span class="lab" data-k="lab"></span><span class="chip" data-k="chip" hidden></span></div>' + body;
      },
      update(el, o, s) {
        const r = spec.read(s);
        txt(el, 'lab', o.label || r.label || spec.name);
        const cls = level(r.value, o.warn, o.hot);
        tone(txt(el, 'v', pct(r.value)), cls);
        txt(el, 'sub', r.sub || '');
        const chip = q(el, 'chip');
        if (chip) { chip.hidden = !r.chip; chip.textContent = r.chip || ''; }
        setRing(el, r.value);
        const bar = q(el, 'bar');
        if (bar) { bar.style.width = Math.max(0, Math.min(100, r.value || 0)) + '%'; toneBar(bar, cls); }
        if (o.style === 'graph') setGraph(el, [s.hist[spec.history] || []], 100);
      },
    };
  }

  const TYPES = {
    clock: {
      group: 'pc', name: 'Horloge et date', detail: () => 'heure de Windows', size: [300, 184], min: [140, 80],
      fields: [LABEL(''), { k: 'seconds', l: 'Secondes', kind: 'check', def: false }, { k: 'date', l: 'Date', kind: 'check', def: true }],
      cls: 'clock',
      html: () => '<div class="lab" data-k="lab"></div><div class="big t" data-k="t"></div><div class="d" data-k="d"></div>',
      update(el, o) {
        const now = new Date();
        const lab = txt(el, 'lab', o.label || '');
        lab.hidden = !o.label;
        txt(el, 't', now.toLocaleTimeString(FR, o.seconds ? { hour: '2-digit', minute: '2-digit', second: '2-digit' } : { hour: '2-digit', minute: '2-digit' }));
        const d = txt(el, 'd', o.date ? now.toLocaleDateString(FR, { weekday: 'long', day: 'numeric', month: 'long' }) : '');
        d.hidden = !o.date;
      },
      tick: true,
    },
    cpu: metric({
      name: 'Processeur', warn: 75, hot: 90, history: 'cpu',
      detail: (s) => s.scan && s.scan.cpu ? s.scan.cpu.name + (s.scan.cpu.threads ? ' · ' + s.scan.cpu.threads + ' threads' : '') : 'charge, température',
      read(s) {
        const st = s.status || {}, cpu = s.scan && s.scan.cpu;
        const t = st.temp && st.temp.cpu;
        return { value: st.cpu, label: cpu && cpu.name ? 'CPU · ' + shortName(cpu.name) : 'Processeur',
                 chip: isFinite(t) ? temp(t) : '', sub: cpu && cpu.cores ? cpu.cores + NB + 'c · ' + cpu.threads + NB + 't' : '' };
      },
    }),
    gpu: metric({
      name: 'Carte graphique', warn: 80, hot: 95, history: 'gpu', accent: '#a78bfa',
      detail: (s) => s.scan && s.scan.gpus && s.scan.gpus[0] ? s.scan.gpus[0].name + ' · ' + bytes(s.scan.gpus[0].vram) : 'charge, mémoire, température',
      read(s) {
        const st = s.status || {}, g = s.scan && s.scan.gpus && s.scan.gpus[0];
        const t = st.temp && st.temp.gpu;
        return { value: st.gpu, label: g && g.name ? 'GPU · ' + shortName(g.name) : 'Carte graphique',
                 chip: isFinite(t) ? temp(t) : '', sub: st.vram ? 'VRAM ' + pair(st.vram[0], st.vram[1]) : '' };
      },
    }),
    ram: metric({
      name: 'Mémoire', warn: 80, hot: 92, history: 'ram',
      detail: (s) => s.status && s.status.ram ? bytes(s.status.ram[1]) : 'mémoire utilisée',
      read(s) {
        const r = s.status && s.status.ram;
        return { value: r && r[1] > 0 ? 100 * r[0] / r[1] : null, label: 'Mémoire', sub: r ? pair(r[0], r[1]) : '' };
      },
    }),
    disks: {
      group: 'pc', name: 'Disques', size: [380, 214], min: [200, 100], cls: 'disks-w',
      detail: (s) => { const d = diskList(s); return d.length ? d.map((x) => x.root + ' ' + bytes(x.total)).join(' · ') : 'place sur les disques'; },
      fields: [LABEL('Disques'), WARN(85), HOT(95)],
      html: () => '<div class="lab" data-k="lab"></div><div class="rows" data-k="rows"></div>',
      update(el, o, s) {
        txt(el, 'lab', o.label || 'Disques');
        const list = diskList(s), rows = q(el, 'rows');
        const key = list.map((d) => d.root).join(',');
        if (rows.dataset.key !== key) {
          rows.dataset.key = key;
          rows.innerHTML = list.length ? list.map((d, i) =>
            '<div><div class="kv"><span data-k="n' + i + '"></span><b data-k="u' + i + '"></b></div><div class="bar"><i data-k="b' + i + '"></i></div></div>').join('')
            : '<div class="note">Disques en attente de Windows…</div>';
        }
        list.forEach((d, i) => {
          const p = d.total > 0 ? 100 * d.used / d.total : 0, cls = level(p, o.warn, o.hot);
          txt(rows, 'n' + i, d.root + (d.label ? ' · ' + d.label : ''));
          tone(txt(rows, 'u' + i, pair(d.used, d.total)), cls);
          const bar = q(rows, 'b' + i);
          bar.style.width = p.toFixed(1) + '%';
          toneBar(bar, cls);
        });
      },
    },
    net: {
      group: 'pc', name: 'Réseau', size: [420, 214], min: [200, 110], cls: 'net',
      detail: (s) => s.scan && s.scan.nics && s.scan.nics[0] ? s.scan.nics.map((n) => n.name).join(' · ') : 'débit reçu et envoyé',
      fields: [LABEL('')],
      html: () => '<div class="head"><span class="lab" data-k="lab"></span><span class="rates"><span class="d">↓ <b data-k="d"></b> <span data-k="du"></span></span>&nbsp; <span class="u">↑ <b data-k="u"></b> <span data-k="uu"></span></span></span></div>' +
        '<div class="graph">' + graphSvg(['#38bdf8', '#a78bfa']) + '</div>',
      update(el, o, s) {
        const nic = s.scan && s.scan.nics && s.scan.nics[0];
        txt(el, 'lab', o.label || (nic ? 'Réseau · ' + nic.name : 'Réseau'));
        const n = s.status && s.status.net;
        const d = rate(n ? n[0] : null), u = rate(n ? n[1] : null);
        txt(el, 'd', d[0]); txt(el, 'du', d[1]); txt(el, 'u', u[0]); txt(el, 'uu', u[1]);
        const down = s.hist.down || [], up = s.hist.up || [];
        const max = Math.max(125000, ...down.filter((v) => v !== null), ...up.filter((v) => v !== null)) * 1.1;
        setGraph(el, [down, up], max);
      },
    },
    media: {
      group: 'pc', name: 'Lecture en cours', size: [456, 184], min: [260, 110], cls: 'media',
      detail: (s) => s.status && s.status.media ? s.status.media.app : 'musique, vidéo, navigateur',
      fields: [{ k: 'buttons', l: 'Boutons', kind: 'check', def: true }, { k: 'cover', l: 'Pochette', kind: 'check', def: true }],
      html: (o) => (o.cover ? '<div class="cover" data-k="cover">♪</div>' : '') +
        '<div class="info"><div class="lab" data-k="app"></div><div class="t1" data-k="t1"></div><div class="t2" data-k="t2"></div>' +
        '<div class="pr" data-k="pr"><div class="bar"><i data-k="pos"></i></div><div class="tm"><span data-k="at"></span><span data-k="end"></span></div></div>' +
        (o.buttons ? '<div class="btns"><button type="button" data-k="previous" aria-label="Précédent">' + ICONS.prev +
          '</button><button type="button" class="p" data-k="playpause" aria-label="Lecture ou pause">' + ICONS.play +
          '</button><button type="button" data-k="next" aria-label="Suivant">' + ICONS.next + '</button></div>' : '') + '</div>',
      bind(el, o, ctx) {
        for (const what of ['previous', 'playpause', 'next']) {
          const b = q(el, what);
          if (b) b.addEventListener('click', () => ctx.command('media ' + what));
        }
      },
      update(el, o, s) {
        const m = s.status && s.status.media;
        txt(el, 'app', m ? m.app : 'Lecture en cours');
        txt(el, 't1', m ? m.title || '—' : 'Rien ne joue');
        txt(el, 't2', m ? m.artist || '' : '');
        const cover = q(el, 'cover');
        if (cover) {
          const url = m && m.cover && m.cover === s.coverId ? s.cover : null;
          const want = url ? 'url("' + url + '")' : '';
          if (cover.dataset.id !== String(url ? s.coverId : 0)) {
            cover.dataset.id = String(url ? s.coverId : 0);
            cover.style.backgroundImage = want;
            cover.textContent = url ? '' : '♪';
          }
        }
        const pr = q(el, 'pr');
        const hasTime = m && m.end > 0 && m.pos !== null && m.pos !== undefined;
        pr.style.visibility = hasTime ? 'visible' : 'hidden';
        if (hasTime) {
          q(el, 'pos').style.width = (100 * m.pos / m.end).toFixed(1) + '%';
          txt(el, 'at', clockTime(m.pos)); txt(el, 'end', clockTime(m.end));
        }
        const pp = q(el, 'playpause');
        if (pp) {
          const playing = m && m.status === 'playing';
          if (pp.dataset.state !== String(playing)) { pp.dataset.state = String(playing); pp.innerHTML = playing ? ICONS.pause : ICONS.play; }
          pp.disabled = !(m && m.can && m.can.play);
          q(el, 'next').disabled = !(m && m.can && m.can.next);
          q(el, 'previous').disabled = !(m && m.can && m.can.previous);
        }
      },
    },
    volumes: {
      group: 'pc', name: 'Volumes des applications', size: [400, 230], min: [240, 110], cls: 'volumes',
      detail: (s) => s.status && s.status.apps ? s.status.apps.length + ' application(s)' : 'son par application',
      fields: [LABEL('Volumes'), { k: 'master', l: 'Volume général', kind: 'check', def: true }, { k: 'max', l: 'Applications au plus', kind: 'number', def: 5, min: 1, max: 12 }],
      html: () => '<div class="lab" data-k="lab"></div><div class="rows" data-k="rows"></div>',
      update(el, o, s, ctx) {
        txt(el, 'lab', o.label || 'Volumes');
        const st = s.status || {};
        const list = [];
        if (o.master && st.master) list.push({ key: 'master', name: 'Général', vol: st.master.vol, mute: st.master.mute });
        (st.apps || []).slice().sort((a, b) => (b.playing - a.playing) || a.name.localeCompare(b.name, FR))
          .slice(0, o.max || 5).forEach((a) => list.push({ key: String(a.pid), name: a.name, vol: a.vol, mute: a.mute }));
        const rows = q(el, 'rows');
        const key = list.map((x) => x.key).join(',');
        if (rows.dataset.key !== key) {
          rows.dataset.key = key;
          rows.innerHTML = list.length ? list.map((x) => '<div class="vol" data-row="' + esc(x.key) + '"><span>' + esc(x.name) +
            '</span><input type="range" min="0" max="100" step="1" aria-label="Volume ' + esc(x.name) + '"><button type="button">muet</button></div>').join('')
            : '<div class="note">Aucune application ne fait de son</div>';
          rows.querySelectorAll('.vol').forEach((row) => {
            const k = row.dataset.row, input = row.querySelector('input'), mute = row.querySelector('button');
            let timer = 0;
            input.addEventListener('input', () => {
              row.dataset.held = String(Date.now());
              clearTimeout(timer);
              timer = setTimeout(() => ctx.command(k === 'master' ? 'master ' + input.value : 'volume ' + k + ' ' + input.value), 60);
            });
            mute.addEventListener('click', () => {
              const on = !mute.classList.contains('on');
              row.dataset.held = String(Date.now());
              mute.classList.toggle('on', on);
              ctx.command(k === 'master' ? 'mastermute ' + (on ? 1 : 0) : 'mute ' + k + ' ' + (on ? 1 : 0));
            });
          });
        }
        list.forEach((x) => {
          const row = rows.querySelector('.vol[data-row="' + x.key + '"]');
          if (!row || Date.now() - Number(row.dataset.held || 0) < 1500) return;   // a hand is on it
          row.querySelector('input').value = String(Math.round(100 * x.vol));
          row.querySelector('button').classList.toggle('on', !!x.mute);
        });
      },
    },
    top: {
      group: 'pc', name: 'Programmes les plus actifs', size: [320, 170], min: [200, 100], cls: 'top',
      detail: () => 'processeur et mémoire',
      fields: [LABEL('Programmes actifs')],
      html: () => '<div class="lab" data-k="lab"></div><div class="rows" data-k="rows"></div>',
      update(el, o, s) {
        txt(el, 'lab', o.label || 'Programmes actifs');
        const top = (s.status && s.status.top) || [];
        const rows = q(el, 'rows');
        rows.innerHTML = top.length ? top.map((p) => '<div class="kv"><span>' + esc(p.name) + '</span><b>' + pct(p.cpu) + ' · ' + bytes(p.mem) + '</b></div>').join('')
          : '<div class="note">En attente de Windows…</div>';
      },
    },
    text: {
      group: 'more', name: 'Texte', size: [300, 120], min: [80, 40], cls: 'text', detail: () => 'un mot, un titre',
      fields: [{ k: 'text', l: 'Texte', kind: 'area', def: 'Bonjour' },
               { k: 'size', l: 'Taille', kind: 'seg', opts: [['s', 'Petit'], ['m', 'Moyen'], ['l', 'Grand'], ['xl', 'Très grand']], def: 'l' },
               { k: 'align', l: 'Alignement', kind: 'seg', opts: [['left', 'Gauche'], ['center', 'Centre'], ['right', 'Droite']], def: 'left' }],
      html: (o) => '<div class="tx big" data-k="tx" style="text-align:' + esc(o.align) + ';color:' + esc(o.accent || 'var(--ink)') +
        ';font-size:' + ({ s: '16px', m: '24px', l: '38px', xl: '64px' }[o.size] || '38px') + '"></div>',
      update(el, o) { txt(el, 'tx', o.text || ''); },
    },
    image: {
      group: 'more', name: 'Image', size: [300, 200], min: [60, 60], cls: 'image', detail: () => 'une photo, un logo',
      fields: [{ k: 'src', l: 'Image', kind: 'file', def: '' }, { k: 'fit', l: 'Remplir', kind: 'seg', opts: [['cover', 'Recadrer'], ['contain', 'Entière']], def: 'cover' }],
      html: (o) => o.src ? '<div class="pic' + (o.fit === 'contain' ? ' contain' : '') + '" style="background-image:url(&quot;' + esc(o.src) + '&quot;)"></div>'
        : '<div class="note">Choisis une image dans les réglages</div>',
      update() {},
    },
    web: {
      group: 'more', name: 'Page web', size: [400, 300], min: [120, 90], cls: 'web', detail: () => 'une page qui accepte d’être intégrée',
      fields: [{ k: 'url', l: 'Adresse', kind: 'text', def: '' }],
      html: (o) => /^https?:\/\//i.test(o.url || '') ? '<iframe src="' + esc(o.url) + '" referrerpolicy="no-referrer" sandbox="allow-scripts allow-same-origin allow-forms" loading="lazy"></iframe>'
        : '<div class="note">Donne une adresse http:// ou https:// dans les réglages</div>',
      update() {},
    },
    unraid: {
      group: 'server', kind: 'unraid', name: 'Serveur Unraid', size: [620, 330], min: [300, 150], cls: 'srv',
      fields: [{ k: 'server', l: 'Serveur', kind: 'server', def: '' },
               { k: 'parts', l: 'Afficher', kind: 'checks', opts: [['cpu', 'Processeur'], ['mem', 'Mémoire'], ['docker', 'Docker'], ['vms', 'VM'], ['disks', 'Disques'], ['cap', 'Capacité'], ['parity', 'Parité']],
                 def: ['cpu', 'mem', 'docker', 'vms', 'disks', 'cap', 'parity'] },
               { k: 'warn', l: 'Disque orange à partir de', kind: 'number', def: 45, min: 0, max: 99, unit: '°C' },
               { k: 'hot', l: 'Disque rouge à partir de', kind: 'number', def: 55, min: 0, max: 99, unit: '°C' }],
      html: () => '<div class="hdr"><span class="logo" style="background:#f15a2c">U</span><span class="name" data-k="name"></span><span class="chip" data-k="state" hidden></span><span class="chip" data-k="parity" hidden></span></div>' +
        '<div class="stats" data-k="stats"></div><div class="disks" data-k="disks"></div><div class="cap" data-k="cap" hidden><span>Baie</span><div class="bar"><i data-k="capbar"></i></div><b data-k="captext"></b></div><div class="err" data-k="err" hidden></div>',
      update(el, o, s) { serverUpdate(el, o, s, unraidDraw); },
    },
    proxmox: {
      group: 'server', kind: 'proxmox', name: 'Serveur Proxmox', size: [604, 330], min: [300, 150], cls: 'srv',
      fields: [{ k: 'server', l: 'Serveur', kind: 'server', def: '' },
               { k: 'stopped', l: 'Montrer les machines arrêtées', kind: 'check', def: true },
               { k: 'kinds', l: 'Afficher', kind: 'checks', opts: [['VM', 'VM'], ['CT', 'Conteneurs']], def: ['VM', 'CT'] }],
      html: () => '<div class="hdr"><span class="logo" style="background:#e57000">P</span><span class="name" data-k="name"></span><span class="chip" data-k="state" hidden></span><span class="chip" data-k="load" hidden></span></div>' +
        '<div class="guests" data-k="guests"></div><div class="err" data-k="err" hidden></div>',
      update(el, o, s) { serverUpdate(el, o, s, proxmoxDraw); },
    },
  };

  function diskList(s) {
    const st = s.status || {};
    if (Array.isArray(st.disks) && st.disks.length) return st.disks;
    if (Array.isArray(st.disk)) return [{ root: st.disk[2], used: st.disk[0], total: st.disk[1] }];
    return [];
  }
  function findServer(s, o, kind) {
    const list = s.serverList.filter((x) => x.kind === kind);
    const chosen = list.find((x) => x.id === o.server) || (o.server ? null : list[0]);
    return chosen || null;
  }
  function serverUpdate(el, o, s, draw) {
    const def = TYPES[el.dataset.type];
    const server = findServer(s, o, def.kind);
    const err = q(el, 'err');
    const answer = server && s.servers[server.id];
    let problem = '';
    if (!server) problem = s.serverList.some((x) => x.kind === def.kind) ? 'Ce serveur a été retiré.' : 'Ajoute un serveur ' + (def.kind === 'unraid' ? 'Unraid' : 'Proxmox') + ' dans l’éditeur.';
    else if (!answer) problem = 'Connexion à ' + server.name + '…';
    else if (!answer.ok) problem = server.name + ' : ' + (answer.error || 'pas de réponse');
    err.hidden = !problem;
    err.textContent = problem;
    el.querySelectorAll('.hdr,.stats,.disks,.cap,.guests').forEach((n) => { n.style.display = problem ? 'none' : ''; });
    if (problem) return;
    draw(el, o, answer.view || {}, server);
  }
  function unraidDraw(el, o, v, server) {
    const parts = new Set(o.parts || []);
    txt(el, 'name', 'Unraid · ' + (v.name || server.name));
    const state = q(el, 'state');
    state.hidden = !v.state;
    state.className = 'chip ' + (v.state === 'STARTED' ? 'ok' : v.state === 'STOPPED' ? 'hot' : 'warn');
    state.textContent = v.state === 'STARTED' ? 'Baie démarrée' : v.state === 'STOPPED' ? 'Baie arrêtée' : (v.state || '');
    const parity = q(el, 'parity'), p = v.parity;
    parity.hidden = !(parts.has('parity') && p);
    if (p) {
      let text = 'Parité', cls = '';
      if (p.running) { text = 'Vérification ' + (isFinite(p.progress) ? p.progress + NB + '%' : 'en cours'); cls = 'warn'; }
      else if (p.errors > 0) { text = 'Parité : ' + p.errors + ' erreur' + (p.errors > 1 ? 's' : ''); cls = 'hot'; }
      else if (p.status === 'COMPLETED') text = 'Parité valide' + (p.date ? ' · ' + ago(p.date) : '');
      else if (p.status === 'FAILED') { text = 'Parité en échec'; cls = 'hot'; }
      else if (p.status === 'CANCELLED') { text = 'Parité annulée'; cls = 'warn'; }
      else if (p.status === 'NEVER_RUN') { text = 'Parité jamais vérifiée'; cls = 'warn'; }
      parity.className = 'chip ' + cls;
      parity.textContent = text;
    }
    const stats = [];
    if (parts.has('cpu') && v.cpu !== undefined) stats.push(['Processeur', pct(v.cpu), '']);
    if (parts.has('mem') && v.mem) stats.push(['Mémoire', pct(v.mem.pct), pair(v.mem.used, v.mem.total, 1024)]);
    if (parts.has('docker') && v.docker) stats.push(['Docker', v.docker.running + '<small> / ' + v.docker.total + '</small>', '']);
    if (parts.has('vms') && v.vms) stats.push(['VM', v.vms.running + '<small> / ' + v.vms.total + '</small>', '']);
    const statsEl = q(el, 'stats');
    statsEl.innerHTML = stats.map((x) => '<div class="stat"><div class="s">' + x[0] + '</div><div class="v">' + x[1] + '</div>' + (x[2] ? '<div class="s">' + esc(x[2]) + '</div>' : '') + '</div>').join('');
    statsEl.style.display = stats.length ? '' : 'none';
    const disks = q(el, 'disks');
    disks.style.display = parts.has('disks') ? '' : 'none';
    if (parts.has('disks')) {
      disks.innerHTML = v.disks.map((d) => {
        const hot = d.temp !== null && o.hot > 0 && d.temp >= o.hot, warn = d.temp !== null && o.warn > 0 && d.temp >= o.warn;
        const bad = d.status && d.status !== 'DISK_OK';
        const cls = bad || hot ? 'hot' : warn ? 'warn' : '';
        const label = d.name + (d.pct !== null ? ' · ' + num(d.pct, 0) + NB + '%' : '');
        const right = bad ? 'en erreur' : !d.spinning ? 'veille' : temp(d.temp);
        const color = d.kind === 'parity' ? '#64748b' : d.kind === 'cache' ? 'var(--violet)' : 'var(--a)';
        return '<div class="dk ' + cls + (d.spinning ? '' : ' off') + '"><div class="n"><span>' + esc(label) + '</span><b' +
          (cls ? ' class="' + cls + '-t"' : '') + '>' + esc(right) + '</b></div><div class="bar"><i style="width:' +
          (d.kind === 'parity' ? 100 : Math.max(0, Math.min(100, d.pct || 0))).toFixed(1) + '%;background:' + (cls ? 'var(--' + (cls === 'hot' ? 'hot' : 'orange') + ')' : color) + '"></i></div></div>';
      }).join('');
    }
    const cap = q(el, 'cap');
    cap.hidden = !(parts.has('cap') && v.cap);
    if (v.cap) {
      q(el, 'capbar').style.width = (100 * v.cap.used / v.cap.total).toFixed(1) + '%';
      txt(el, 'captext', pair(v.cap.used, v.cap.total, 1000));
    }
  }
  function proxmoxDraw(el, o, v, server) {
    const err = q(el, 'err');
    if (v.error) {
      err.hidden = false;
      err.textContent = server.name + ' : ' + v.error;
      el.querySelectorAll('.hdr,.guests').forEach((n) => { n.style.display = 'none'; });
      return;
    }
    const node = v.nodes.length === 1 ? v.nodes[0].name : v.nodes.length + ' nœuds';
    txt(el, 'name', 'Proxmox · ' + (v.nodes.length ? node : server.name));
    const online = v.nodes.filter((n) => n.online).length;
    const state = q(el, 'state');
    state.hidden = !v.nodes.length;
    state.className = 'chip ' + (online === v.nodes.length ? 'ok' : online ? 'warn' : 'hot');
    state.textContent = online === v.nodes.length ? 'En ligne' + (v.uptime ? ' · ' + since(v.uptime) : '') : online + ' / ' + v.nodes.length + ' en ligne';
    const load = q(el, 'load');
    load.hidden = v.cpu === undefined;
    load.textContent = 'CPU ' + pct(v.cpu) + (v.mem ? ' · RAM ' + pct(v.mem.pct) : '');
    const kinds = new Set(o.kinds || ['VM', 'CT']);
    const shown = v.guests.filter((g) => kinds.has(g.kind) && (o.stopped || g.running));
    const guests = q(el, 'guests');
    guests.innerHTML = shown.length ? shown.map((g) => '<div class="gu"><span class="id">' + g.kind + ' ' + esc(g.id) + '</span><span class="nm">' + esc(g.name) +
      '</span><span class="st ' + (g.running ? 'on">● marche' : 'off">○ arrêtée') + '</span><span class="m">' + (g.running && g.mem ? bytes(g.mem) : '—') + '</span></div>').join('')
      : '<div class="note">Aucune machine à montrer</div>';
  }

  // --------------------------------------------------------- the layout

  const SNAP = 10;
  function defaults(type) {
    const def = TYPES[type], o = {};
    for (const f of COMMON.concat(def.fields)) o[f.k] = Array.isArray(f.def) ? f.def.slice() : f.def;
    return o;
  }
  function options(widget) {
    const o = defaults(widget.type);
    const own = widget.opt || {};
    for (const k of Object.keys(o)) if (own[k] !== undefined) o[k] = own[k];
    return o;
  }
  // A quiet Prism home, with more detailed controls on a second page.
  // Existing layouts keep their pages and widget coordinates.
  function starterLayout(w, h) {
    const portrait = w && h && h > w;
    const layout = blankLayout(portrait ? 800 : 1280, portrait ? 1280 : 800);
    layout.pages[0].name = 'Accueil';
    layout.pages.push({name:'Ordinateur',widgets:[]});
    const put = (p,type,x,y,ww,hh,opt) => layout.pages[p].widgets.push({id:'start-'+type,type,x,y,w:ww,h:hh,opt:opt||{}});
    if (portrait) {
      put(0,'clock',24,24,752,156,{card:'none'});
      put(0,'media',24,200,752,220);
      ['cpu','gpu','ram'].forEach((t,i)=>put(0,t,24+256*i,444,240,300,{style:'bar'}));
      put(0,'net',24,768,752,456);
      put(1,'disks',24,24,752,360);
      put(1,'volumes',24,408,752,380);
      put(1,'top',24,812,752,412);
    } else {
      put(0,'clock',24,24,420,180,{card:'none'});
      put(0,'media',468,24,788,180);
      ['cpu','gpu','ram'].forEach((t,i)=>put(0,t,24+420*i,228,392,270,{style:'bar'}));
      put(0,'net',24,522,1232,246);
      put(1,'disks',24,24,604,350);
      put(1,'volumes',652,24,604,350);
      put(1,'top',24,398,1232,370);
    }
    return w && h && (w !== layout.size[0] || h !== layout.size[1]) ? rescale(layout,w,h) : layout;
  }
  let serial = 0;
  function newId() { return 'w' + Date.now().toString(36) + (++serial).toString(36); }
  function blankLayout(w, h) {
    return { version: 1, appearance: 'midnight', size: [w || 1280, h || 800], display: { mode: 'wallpaper', rotate: 0 },
             background: { kind: 'gradient', value: 'night' }, pages: [{ name: 'Bureau', widgets: [] }] };
  }
  // A layout from disk is checked rather than trusted: a hand-edited file or
  // one from a later version must not leave a widget nobody can reach.
  function cleanLayout(raw, w, h) {
    const out = blankLayout(w, h);
    if (!raw || typeof raw !== 'object') return out;
    if (THEMES.some(t=>t[0]===raw.appearance)) out.appearance=raw.appearance;
    if (Array.isArray(raw.size) && raw.size[0] >= 200 && raw.size[1] >= 200) out.size = [Math.round(raw.size[0]), Math.round(raw.size[1])];
    if (raw.display) {
      if (['wallpaper', 'top', 'off'].includes(raw.display.mode)) out.display.mode = raw.display.mode;
      if (raw.display.rotate >= 0 && raw.display.rotate <= 3600) out.display.rotate = Math.round(raw.display.rotate);
    }
    if (raw.background && ['gradient', 'color', 'image'].includes(raw.background.kind) && typeof raw.background.value === 'string')
      out.background = { kind: raw.background.kind, value: raw.background.value };
    if (Array.isArray(raw.pages) && raw.pages.length) {
      out.pages = raw.pages.slice(0, 12).map((p, i) => ({
        name: typeof p.name === 'string' && p.name.trim() ? p.name.slice(0, 32) : 'Page ' + (i + 1),
        widgets: (Array.isArray(p.widgets) ? p.widgets : []).filter((x) => x && TYPES[x.type]).slice(0, 60).map((x) => fit(out, {
          id: typeof x.id === 'string' ? x.id : newId(), type: x.type,
          x: +x.x || 0, y: +x.y || 0, w: +x.w || TYPES[x.type].size[0], h: +x.h || TYPES[x.type].size[1],
          opt: x.opt && typeof x.opt === 'object' ? x.opt : {},
        })),
      }));
    }
    return out;
  }
  function fit(layout, w) {
    const def = TYPES[w.type], W = layout.size[0], H = layout.size[1];
    w.w = Math.round(Math.max(def.min[0], Math.min(W, w.w)));
    w.h = Math.round(Math.max(def.min[1], Math.min(H, w.h)));
    w.x = Math.round(Math.max(0, Math.min(W - w.w, w.x)));
    w.y = Math.round(Math.max(0, Math.min(H - w.h, w.y)));
    return w;
  }
  // The layout drawn at another size: every widget moved and sized by the
  // same ratio, so a board made at 1280x800 fills a 1024x600 panel too.
  function rescale(layout, w, h) {
    const fx = w / layout.size[0], fy = h / layout.size[1];
    layout.size = [w, h];
    for (const page of layout.pages) for (const x of page.widgets) {
      x.x *= fx; x.y *= fy; x.w *= fx; x.h *= fy;
      fit(layout, x);
    }
    return layout;
  }

  // ------------------------------------------------------- the board

  function background(node, bg) {
    node.className = 'bg';
    node.style.background = '';
    node.style.backgroundImage = '';
    if (bg.kind === 'color' && /^#[0-9a-f]{6}$/i.test(bg.value)) node.style.background = bg.value;
    else if (bg.kind === 'image' && bg.value) { node.style.background = '#070b16'; node.style.backgroundImage = 'url("' + bg.value.replace(/"/g, '%22') + '")'; node.style.backgroundSize = 'cover'; node.style.backgroundPosition = 'center'; }
    else node.classList.add('g-' + (['night', 'aurora', 'ember', 'slate', 'black'].includes(bg.value) ? bg.value : 'night'));
  }
  function mount(widget, ctx) {
    const def = TYPES[widget.type];
    const o = options(widget);
    const el = document.createElement('div');
    el.className = 'w c-' + o.card + (def.cls ? ' ' + def.cls : '');
    el.dataset.id = widget.id;
    el.dataset.type = widget.type;
    el.style.left = widget.x + 'px'; el.style.top = widget.y + 'px';
    el.style.width = widget.w + 'px'; el.style.height = widget.h + 'px';
    if (def.accent && /^#[0-9a-f]{6}$/i.test(def.accent)) el.style.setProperty('--legacy-a',def.accent);
    if (o.accent && /^#[0-9a-f]{6}$/i.test(o.accent)) el.style.setProperty('--a',o.accent);
    el.innerHTML = def.html(o, ctx);
    if (def.bind && !ctx.editing) def.bind(el, o, ctx);
    const inst = { el, widget, def, o, update() { try { def.update(el, o, S, ctx); } catch (e) { console.error(widget.type, e); } } };
    inst.update();
    return inst;
  }
  // One board: a design-sized box (the layout's size), scaled by its holder.
  function Board(root, ctx) {
    this.root = root;
    this.ctx = ctx;
    this.items = [];
    root.classList.add('board');
    this.bg = document.createElement('div');
    root.appendChild(this.bg);
    this.layer = document.createElement('div');
    root.appendChild(this.layer);
    this.dots = document.createElement('div');
    this.dots.className = 'dots';
    root.appendChild(this.dots);
  }
  Board.prototype.draw = function (layout, page) {
    this.layout = layout;
    this.page = Math.max(0, Math.min(layout.pages.length - 1, page || 0));
    this.root.dataset.theme=THEMES.some(t=>t[0]===layout.appearance)?layout.appearance:'midnight';
    this.root.style.width = layout.size[0] + 'px';
    this.root.style.height = layout.size[1] + 'px';
    background(this.bg, layout.background);
    this.layer.textContent = '';
    this.items = layout.pages[this.page].widgets.map((w) => mount(w, this.ctx));
    for (const it of this.items) this.layer.appendChild(it.el);
    this.dots.innerHTML = layout.pages.length > 1 && this.ctx.dots !== false ? layout.pages.map((p, i) => '<i class="' + (i === this.page ? 'on' : '') + '"></i>').join('') : '';
  };
  Board.prototype.redraw = function (id) {
    const i = this.items.findIndex((it) => it.widget.id === id);
    if (i < 0) return;
    const fresh = mount(this.items[i].widget, this.ctx);
    this.layer.replaceChild(fresh.el, this.items[i].el);
    this.items[i] = fresh;
  };
  Board.prototype.update = function (tickOnly) {
    for (const it of this.items) if (!tickOnly || it.def.tick) it.update();
  };

  // Fit a design-sized board into a box, keeping its proportions.
  function scaleInto(boardEl, holder, size) {
    const s = Math.min(holder.clientWidth / size[0], holder.clientHeight / size[1]);
    boardEl.style.transformOrigin = '0 0';
    boardEl.style.transform = 'scale(' + s + ')';
    boardEl.style.position = 'absolute';
    boardEl.style.left = Math.round((holder.clientWidth - size[0] * s) / 2) + 'px';
    boardEl.style.top = Math.round((holder.clientHeight - size[1] * s) / 2) + 'px';
    return s;
  }

  return { send, listen, feed, onChange, S, TYPES, COMMON, SWATCHES, THEMES, SNAP, options, defaults, newId, blankLayout, cleanLayout, starterLayout,
           fit, rescale, Board, scaleInto, unraidView, proxmoxView, fmt: { num, bytes, pair, rate, pct, temp, since, clockTime, ago, shortName }, esc };
})();
