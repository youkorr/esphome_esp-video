// SPDX-License-Identifier: MIT
// Copyright (c) 2024-2026 youkorr
// Part of Portall: https://github.com/youkorr/esphome_esp-video
//
// The editor: a catalogue of what this PC and its servers can show, the board
// at the Portall screen's own size to lay it out on, and the settings of
// whatever is chosen. Every change is saved at once and reaches the board on
// the panel through the host, so there is no "apply" to forget.
'use strict';
(function () {
  const $ = (id) => document.getElementById(id);
  const frame = $('frame'), props = $('props'), catalog = $('catalog'), search = $('search');
  const root = document.createElement('div');
  frame.appendChild(root);
  const board = new PW.Board(root, { editing: true, command() {}, dots: false });
  let layout = PW.starterLayout(1280, 800);
  let page = 0, sel = null, scale = 1, loaded = false;
  let screen = { w: 0, h: 0, present: false };
  const past = [], future = [];
  let saveTimer = 0, lastKey = '', lastAt = 0, saveRevision = 0;

  const widgets = () => layout.pages[page].widgets;
  const find = (id) => widgets().find((w) => w.id === id);

  // ------------------------------------------------------------ history

  function buttons() {
    $('undo').disabled = !past.length;
    $('redo').disabled = !future.length;
    $('save-layout').disabled = !loaded;
    $('reset-layout').disabled = !loaded;
  }
  // One undo step per change, except a run of the same small change (a key
  // held on an arrow, letters typed into one field), which is one step.
  function change(fn, key) {
    const now = Date.now();
    if (!(key && key === lastKey && now - lastAt < 1500)) {
      past.push(JSON.stringify(layout));
      if (past.length > 100) past.shift();
    }
    lastKey = key || '';
    lastAt = now;
    future.length = 0;
    fn();
    save();
    buttons();
  }
  function commitFrom(before) {
    past.push(before);
    if (past.length > 100) past.shift();
    future.length = 0;
    lastKey = '';
    save();
    buttons();
  }
  function restore(from, to) {
    if (!from.length) return;
    to.push(JSON.stringify(layout));
    layout = JSON.parse(from.pop());
    page = Math.min(page, layout.pages.length - 1);
    if (sel && !find(sel)) sel = null;
    lastKey = '';
    draw();
    save();
    buttons();
  }
  const undo = () => restore(past, future);
  const redo = () => restore(future, past);
  function sendSave() {
    if (!loaded) return;
    clearTimeout(saveTimer); saveTimer = 0;
    $('saved').textContent = 'Enregistrement…';
    PW.send({ t: 'save', layout, revision: saveRevision });
    if (!window.chrome || !window.chrome.webview) $('saved').textContent = 'Aperçu non enregistré';
  }
  function save() {
    clearTimeout(saveTimer);
    saveRevision++;
    $('saved').textContent = 'Modifications…';
    saveTimer = setTimeout(sendSave, 250);
  }
  function saveNow() { if (loaded) { saveRevision++; sendSave(); } }
  function resetLayout() {
    if (!loaded || !window.confirm('Restaurer le dashboard Prism initial ? Les pages et widgets personnalisés seront remplacés. Vous pourrez annuler cette action.')) return;
    change(() => {
      const mode = layout.display.mode;
      layout = PW.starterLayout(layout.size[0], layout.size[1]);
      layout.display.mode = mode;
      page = 0; sel = null;
    });
    draw();
    saveNow();
  }

  // ------------------------------------------------------------ drawing

  function fitBoard() {
    scale = PW.scaleInto(root, frame, layout.size);
    root.style.setProperty('--inv', String(1 / scale));
  }
  function draw() {
    board.draw(layout, page);
    fitBoard();
    drawSelection();
    drawTabs();
    drawProps();
    drawMode();
    drawScreen();
  }
  let selbox = null;
  function drawSelection() {
    if (selbox) selbox.remove();
    selbox = null;
    const w = sel && find(sel);
    if (!w) { sel = null; return; }
    selbox = document.createElement('div');
    selbox.className = 'selbox';
    selbox.innerHTML = ['nw', 'n', 'ne', 'e', 'se', 's', 'sw', 'w'].map((h) => '<i data-h="' + h + '"></i>').join('') + '<span class="dim"></span>';
    root.appendChild(selbox);
    placeSelection(w);
  }
  function placeSelection(w) {
    if (!selbox) return;
    selbox.style.left = w.x + 'px'; selbox.style.top = w.y + 'px';
    selbox.style.width = w.w + 'px'; selbox.style.height = w.h + 'px';
    selbox.querySelector('.dim').textContent = Math.round(w.w) + ' × ' + Math.round(w.h);
  }
  function placeWidget(w) {
    const el = root.querySelector('.w[data-id="' + CSS.escape(w.id) + '"]');
    if (el) { el.style.left = w.x + 'px'; el.style.top = w.y + 'px'; el.style.width = w.w + 'px'; el.style.height = w.h + 'px'; }
    placeSelection(w);
    const fields = props.querySelectorAll('[data-geo]');
    fields.forEach((input) => { if (document.activeElement !== input) input.value = String(Math.round(w[input.dataset.geo])); });
  }
  function select(id) {
    if (sel === id) return;
    sel = id;
    drawSelection();
    drawProps();
  }
  function drawTabs() {
    const tabs = $('tabs');
    tabs.innerHTML = layout.pages.map((p, i) => '<button type="button" data-page="' + i + '" class="' + (i === page ? 'on' : '') + '">' + PW.esc(p.name) + '</button>').join('') +
      '<button type="button" data-page="+" title="Ajouter une page" aria-label="Ajouter une page">+</button>';
  }
  $('tabs').addEventListener('click', (e) => {
    const b = e.target.closest('button');
    if (!b) return;
    if (b.dataset.page === '+') {
      if (layout.pages.length >= 12) return;
      change(() => layout.pages.push({ name: 'Page ' + (layout.pages.length + 1), widgets: [] }));
      page = layout.pages.length - 1;
    } else {
      page = Number(b.dataset.page);
    }
    sel = null;
    draw();
  });
  function drawMode() {
    $('mode').querySelectorAll('button').forEach((b) => b.classList.toggle('on', b.dataset.v === layout.display.mode));
  }
  $('mode').addEventListener('click', (e) => {
    const b = e.target.closest('button');
    if (!b || b.dataset.v === layout.display.mode) return;
    change(() => { layout.display.mode = b.dataset.v; });
    drawMode();
  });
  function drawScreen() {
    const el = $('screen');
    el.classList.toggle('on', !!screen.present);
    el.querySelector('span').textContent = screen.present
      ? 'Écran Portall · ' + screen.w + '×' + screen.h + (layout.display.mode === 'off' ? ' · masqué' : '')
      : 'Écran Portall absent : le tableau s’y affichera dès la connexion';
  }

  // ----------------------------------------------------------- snapping

  function snapping(e) { return !e.altKey; }
  const grid = (v) => Math.round(v / PW.SNAP) * PW.SNAP;
  function lines(axis, except) {
    const size = axis === 'x' ? layout.size[0] : layout.size[1];
    const out = [0, size / 2, size];
    for (const w of widgets()) {
      if (w.id === except) continue;
      const a = axis === 'x' ? w.x : w.y, l = axis === 'x' ? w.w : w.h;
      out.push(a, a + l / 2, a + l);
    }
    return out;
  }
  function nearest(values, candidates) {
    const reach = Math.max(5, 8 / scale);
    let best = null;
    for (const v of values) for (const c of candidates) {
      const d = c - v;
      if (Math.abs(d) <= reach && (best === null || Math.abs(d) < Math.abs(best.d))) best = { d, at: c };
    }
    return best;
  }
  let guides = [];
  function showGuides(list) {
    guides.forEach((g) => g.remove());
    guides = list.map(([axis, at]) => {
      const g = document.createElement('div');
      g.className = 'guide';
      if (axis === 'x') Object.assign(g.style, { left: at + 'px', top: '0', width: 'calc(1px * var(--inv))', height: layout.size[1] + 'px' });
      else Object.assign(g.style, { top: at + 'px', left: '0', height: 'calc(1px * var(--inv))', width: layout.size[0] + 'px' });
      root.appendChild(g);
      return g;
    });
  }

  // ------------------------------------------------------ move and resize

  function point(e) {
    const r = root.getBoundingClientRect();
    return { x: (e.clientX - r.left) / scale, y: (e.clientY - r.top) / scale };
  }
  let drag = null;
  root.addEventListener('pointerdown', (e) => {
    if (e.button !== 0) return;
    const handle = e.target.closest('.selbox i');
    const el = handle ? null : e.target.closest('.w');
    if (!handle && !el) { select(null); return; }
    if (el) select(el.dataset.id);
    const w = find(sel);
    if (!w) return;
    e.preventDefault();
    root.setPointerCapture(e.pointerId);
    root.classList.add('dragging');
    drag = { mode: handle ? handle.dataset.h : 'move', w, start: point(e), o: { x: w.x, y: w.y, w: w.w, h: w.h },
             before: JSON.stringify(layout), moved: false };
  });
  root.addEventListener('pointermove', (e) => {
    if (!drag) return;
    const p = point(e), w = drag.w, o = drag.o, def = PW.TYPES[w.type];
    const dx = p.x - drag.start.x, dy = p.y - drag.start.y;
    if (!drag.moved && Math.abs(dx) + Math.abs(dy) < 3 / scale) return;
    drag.moved = true;
    const shown = [];
    const W = layout.size[0], H = layout.size[1];
    if (drag.mode === 'move') {
      let x = o.x + dx, y = o.y + dy;
      if (snapping(e)) {
        const sx = nearest([x, x + o.w / 2, x + o.w], lines('x', w.id));
        const sy = nearest([y, y + o.h / 2, y + o.h], lines('y', w.id));
        if (sx) { x += sx.d; shown.push(['x', sx.at]); } else x = grid(x);
        if (sy) { y += sy.d; shown.push(['y', sy.at]); } else y = grid(y);
      }
      w.x = Math.round(Math.max(0, Math.min(W - w.w, x)));
      w.y = Math.round(Math.max(0, Math.min(H - w.h, y)));
    } else {
      const h = drag.mode;
      let x1 = o.x, y1 = o.y, x2 = o.x + o.w, y2 = o.y + o.h;
      const edge = (v, axis) => {
        if (!snapping(e)) return v;
        const s = nearest([v], lines(axis, w.id));
        if (s) { shown.push([axis, s.at]); return v + s.d; }
        return grid(v);
      };
      if (h.includes('w')) x1 = Math.max(0, Math.min(x2 - def.min[0], edge(o.x + dx, 'x')));
      if (h.includes('e')) x2 = Math.min(W, Math.max(x1 + def.min[0], edge(o.x + o.w + dx, 'x')));
      if (h[0] === 'n') y1 = Math.max(0, Math.min(y2 - def.min[1], edge(o.y + dy, 'y')));
      if (h[0] === 's') y2 = Math.min(H, Math.max(y1 + def.min[1], edge(o.y + o.h + dy, 'y')));
      w.x = Math.round(x1); w.y = Math.round(y1); w.w = Math.round(x2 - x1); w.h = Math.round(y2 - y1);
    }
    showGuides(shown);
    placeWidget(w);
  });
  function endDrag() {
    if (!drag) return;
    root.classList.remove('dragging');
    showGuides([]);
    const d = drag;
    drag = null;
    if (!d.moved) return;
    commitFrom(d.before);
    // A widget laid out again at a new size draws again, so its text and
    // its picture fit what it has become.
    if (d.mode !== 'move') { board.redraw(d.w.id); drawSelection(); }
  }
  root.addEventListener('pointerup', endDrag);
  root.addEventListener('pointercancel', endDrag);

  document.addEventListener('keydown', (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') { e.preventDefault(); saveNow(); return; }
    if (e.target.closest && e.target.closest('input, textarea, select')) return;
    if (!$('modal').hidden) { if (e.key === 'Escape') closeModal(); return; }
    if (!$('picker').hidden) { if (e.key === 'Escape') closePicker(); return; }
    const k = e.key.toLowerCase(), mod = e.ctrlKey || e.metaKey;
    if (mod && k === 'z') { e.preventDefault(); if (e.shiftKey) redo(); else undo(); return; }
    if (mod && k === 'y') { e.preventDefault(); redo(); return; }
    if (mod && k === 'd') { e.preventDefault(); duplicate(); return; }
    const w = sel && find(sel);
    if (!w) return;
    if (e.key === 'Escape') { select(null); return; }
    if (e.key === 'Delete' || e.key === 'Backspace') { e.preventDefault(); remove(); return; }
    const step = e.shiftKey ? 10 : 1;
    const moves = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] };
    if (moves[e.key]) {
      e.preventDefault();
      change(() => { w.x += moves[e.key][0]; w.y += moves[e.key][1]; PW.fit(layout, w); }, 'nudge:' + w.id);
      placeWidget(w);
    }
  });
  $('undo').addEventListener('click', undo);
  $('redo').addEventListener('click', redo);
  $('save-layout').addEventListener('click', saveNow);
  $('reset-layout').addEventListener('click', resetLayout);

  // ---------------------------------------------------- adding widgets

  function sizeFor(def) {
    return [Math.max(def.min[0], Math.round(def.size[0] * layout.size[0] / 1280)),
            Math.max(def.min[1], Math.round(def.size[1] * layout.size[1] / 800))];
  }
  function freeSpot(ww, hh) {
    const W = layout.size[0], H = layout.size[1], gap = 10;
    const taken = widgets();
    for (let y = 20; y + hh <= H; y += 10)
      for (let x = 20; x + ww <= W; x += 10)
        if (!taken.some((t) => x < t.x + t.w + gap && x + ww + gap > t.x && y < t.y + t.h + gap && y + hh + gap > t.y)) return [x, y];
    return [Math.max(0, Math.round((W - ww) / 2 / 10) * 10), Math.max(0, Math.round((H - hh) / 2 / 10) * 10)];
  }
  function add(type, opt, center) {
    const def = PW.TYPES[type];
    const size = sizeFor(def);
    const w = { id: PW.newId(), type, x: 0, y: 0, w: size[0], h: size[1], opt: opt || {} };
    if (center) { w.x = grid(center.x - w.w / 2); w.y = grid(center.y - w.h / 2); }
    else { const spot = freeSpot(w.w, w.h); w.x = spot[0]; w.y = spot[1]; }
    PW.fit(layout, w);
    change(() => widgets().push(w));
    sel = w.id;
    draw();
    return w;
  }
  function duplicate() {
    const w = sel && find(sel);
    if (!w) return;
    const copy = JSON.parse(JSON.stringify(w));
    copy.id = PW.newId();
    copy.x += 20; copy.y += 20;
    PW.fit(layout, copy);
    change(() => widgets().push(copy));
    sel = copy.id;
    draw();
  }
  function remove() {
    const w = sel && find(sel);
    if (!w) return;
    change(() => layout.pages[page].widgets = widgets().filter((x) => x !== w));
    sel = null;
    draw();
  }
  function restack(front) {
    const w = sel && find(sel);
    if (!w) return;
    change(() => {
      const rest = widgets().filter((x) => x !== w);
      layout.pages[page].widgets = front ? rest.concat([w]) : [w].concat(rest);
    });
    draw();
  }

  // --------------------------------------------------------- catalogue

  const GLYPHS = { clock: ['◷', '#e9eefb'], cpu: ['C', '#38bdf8'], gpu: ['G', '#a78bfa'], ram: ['M', '#38bdf8'], disks: ['D', '#fbbf24'],
                   net: ['R', '#34d399'], media: ['▶', '#f472b6'], volumes: ['♪', '#e9eefb'], top: ['≡', '#e9eefb'],
                   text: ['T', '#e9eefb'], image: ['▣', '#e9eefb'], web: ['⌘', '#e9eefb'] };
  const PC = ['clock', 'cpu', 'gpu', 'ram', 'disks', 'net', 'media', 'volumes', 'top'];
  const MORE = ['text', 'image', 'web'];
  function item(type, name, detail, extra) {
    const g = extra && extra.logo ? extra.logo : GLYPHS[type];
    return '<button type="button" class="it" data-type="' + type + '"' + (extra && extra.server ? ' data-server="' + PW.esc(extra.server) + '"' : '') + '>' +
      '<span class="g" style="color:' + (g[2] ? '#fff' : g[1]) + ';background:' + (g[2] ? g[1] : '#1c2742') + '">' + g[0] + '</span>' +
      '<span style="min-width:0"><span class="n" style="display:block">' + PW.esc(name) + '</span><span class="s" style="display:block">' + PW.esc(detail) + '</span></span>' +
      (extra && extra.state ? '<span class="st ' + extra.state[1] + '">' + extra.state[0] + '</span>' : '') + '</button>';
  }
  function matches(text) { const q = search.value.trim().toLowerCase(); return !q || text.toLowerCase().includes(q); }
  function drawCatalog() {
    const S = PW.S;
    let out = '';
    const pc = PC.filter((t) => matches(PW.TYPES[t].name + ' ' + PW.TYPES[t].detail(S)));
    if (pc.length) out += '<div class="grp">Trouvés sur ce PC</div>' + pc.map((t) => item(t, PW.TYPES[t].name, PW.TYPES[t].detail(S))).join('');
    out += '<div class="grp">Serveurs</div>';
    for (const srv of S.serverList) {
      if (!matches(srv.name + ' ' + srv.kind)) continue;
      const answer = S.servers[srv.id];
      const state = !answer ? ['connexion…', ''] : answer.ok ? ['● relié', 'ok'] : ['● erreur', 'bad'];
      const logo = srv.kind === 'unraid' ? ['U', '#f15a2c', 1] : ['P', '#e57000', 1];
      out += '<div class="srvrow">' + item(srv.kind, (srv.kind === 'unraid' ? 'Unraid · ' : 'Proxmox · ') + srv.name,
        answer && !answer.ok ? answer.error || 'pas de réponse' : srv.url, { server: srv.id, state, logo }) +
        '<button type="button" class="x" data-remove="' + PW.esc(srv.id) + '" aria-label="Retirer ' + PW.esc(srv.name) + '">×</button></div>';
    }
    out += '<button type="button" class="add" id="addServer">+ Ajouter un serveur (Unraid, Proxmox)</button>';
    const more = MORE.filter((t) => matches(PW.TYPES[t].name));
    if (more.length) out += '<div class="grp">Autres</div>' + more.map((t) => item(t, PW.TYPES[t].name, PW.TYPES[t].detail(S))).join('');
    catalog.innerHTML = out;
  }
  search.addEventListener('input', drawCatalog);
  catalog.addEventListener('click', (e) => {
    const x = e.target.closest('[data-remove]');
    if (x) {
      if (x.classList.contains('sure')) { PW.send({ t: 'server-remove', id: x.dataset.remove }); return; }
      x.classList.add('sure');
      x.textContent = 'Retirer ?';
      setTimeout(() => { if (x.isConnected) { x.classList.remove('sure'); x.textContent = '×'; } }, 4000);
      return;
    }
    if (e.target.closest('#addServer')) openModal();
  });
  // Press on an entry and drag it onto the board; a plain click puts it in
  // the first free space.
  catalog.addEventListener('pointerdown', (e) => {
    const it = e.target.closest('.it[data-type]');
    if (!it || e.button !== 0) return;
    e.preventDefault();
    it.setPointerCapture(e.pointerId);
    const type = it.dataset.type, def = PW.TYPES[type];
    const opt = it.dataset.server ? { server: it.dataset.server } : {};
    const start = { x: e.clientX, y: e.clientY };
    const size = sizeFor(def);
    let ghost = null;
    const move = (ev) => {
      if (!ghost && Math.hypot(ev.clientX - start.x, ev.clientY - start.y) < 5) return;
      if (!ghost) {
        ghost = document.createElement('div');
        ghost.className = 'ghost';
        ghost.textContent = def.name;
        ghost.style.width = size[0] * scale + 'px';
        ghost.style.height = size[1] * scale + 'px';
        document.body.appendChild(ghost);
      }
      ghost.style.left = ev.clientX - size[0] * scale / 2 + 'px';
      ghost.style.top = ev.clientY - size[1] * scale / 2 + 'px';
    };
    const up = (ev) => {
      it.removeEventListener('pointermove', move);
      it.removeEventListener('pointerup', up);
      it.removeEventListener('pointercancel', up);
      if (!ghost) { if (ev.type === 'pointerup') add(type, opt); return; }
      ghost.remove();
      const r = root.getBoundingClientRect();
      if (ev.type === 'pointerup' && ev.clientX >= r.left && ev.clientX <= r.right && ev.clientY >= r.top && ev.clientY <= r.bottom)
        add(type, opt, point(ev));
    };
    it.addEventListener('pointermove', move);
    it.addEventListener('pointerup', up);
    it.addEventListener('pointercancel', up);
  });

  // ---------------------------------------------------------- settings

  function field(f, value, set, w) {
    const box = document.createElement('div');
    box.className = 'f';
    box.dataset.field = f.k;
    const label = '<div class="l">' + PW.esc(f.l) + '</div>';
    if (f.kind === 'check') {
      box.innerHTML = '<label class="check"><input type="checkbox"' + (value ? ' checked' : '') + '> ' + PW.esc(f.l) + '</label>';
      box.querySelector('input').addEventListener('change', (e) => set(e.target.checked));
    } else if (f.kind === 'text' || f.kind === 'area') {
      box.innerHTML = label + (f.kind === 'area' ? '<textarea maxlength="500"></textarea>' : '<input type="text" maxlength="200">');
      const input = box.querySelector('input, textarea');
      input.value = value || '';
      input.setAttribute('aria-label', f.l);
      input.addEventListener('input', () => set(input.value));
    } else if (f.kind === 'number') {
      box.innerHTML = label + '<div class="unit"><input type="number" min="' + f.min + '" max="' + f.max + '" step="1"><span>' + PW.esc(f.unit || '') + '</span></div>';
      const input = box.querySelector('input');
      input.value = String(value);
      input.setAttribute('aria-label', f.l);
      input.addEventListener('change', () => {
        const v = Math.round(Number(input.value));
        if (!isFinite(v)) { input.value = String(value); return; }
        const c = Math.max(f.min, Math.min(f.max, v));
        input.value = String(c);
        set(c);
      });
    } else if (f.kind === 'seg') {
      box.innerHTML = label + '<div class="chipset">' + f.opts.map((o) => '<button type="button" data-v="' + o[0] + '" class="' + (o[0] === value ? 'on' : '') + '">' + PW.esc(o[1]) + '</button>').join('') + '</div>';
      box.querySelector('.chipset').addEventListener('click', (e) => {
        const b = e.target.closest('button');
        if (!b) return;
        box.querySelectorAll('button').forEach((x) => x.classList.toggle('on', x === b));
        set(b.dataset.v);
      });
    } else if (f.kind === 'swatch') {
      box.innerHTML = label + '<div class="swatches"><button type="button" class="auto' + (!value ? ' on' : '') + '" data-v="" aria-label="Couleur du widget"></button>' +
        PW.SWATCHES.map((c) => '<button type="button" data-v="' + c + '" style="background:' + c + '" class="' + (c === value ? 'on' : '') + '" aria-label="' + c + '"></button>').join('') + '</div>';
      box.querySelector('.swatches').addEventListener('click', (e) => {
        const b = e.target.closest('button');
        if (!b) return;
        box.querySelectorAll('button').forEach((x) => x.classList.toggle('on', x === b));
        set(b.dataset.v);
      });
    } else if (f.kind === 'checks') {
      const chosen = new Set(value || []);
      box.innerHTML = label + '<div class="checks">' + f.opts.map((o) => '<label class="check"><input type="checkbox" data-v="' + o[0] + '"' + (chosen.has(o[0]) ? ' checked' : '') + '> ' + PW.esc(o[1]) + '</label>').join('') + '</div>';
      box.addEventListener('change', () => set(Array.from(box.querySelectorAll('input:checked')).map((x) => x.dataset.v)));
    } else if (f.kind === 'server') {
      const kind = PW.TYPES[w.type].kind;
      const list = PW.S.serverList.filter((x) => x.kind === kind);
      box.innerHTML = label + '<select aria-label="' + PW.esc(f.l) + '">' + (list.length ? '' : '<option value="">Aucun serveur ' + (kind === 'unraid' ? 'Unraid' : 'Proxmox') + '</option>') +
        list.map((x) => '<option value="' + PW.esc(x.id) + '"' + (x.id === value || (!value && x === list[0]) ? ' selected' : '') + '>' + PW.esc(x.name) + '</option>').join('') +
        '</select><button type="button" class="add" style="margin-top:8px">+ Ajouter un serveur</button>';
      box.querySelector('select').addEventListener('change', (e) => set(e.target.value));
      box.querySelector('.add').addEventListener('click', () => openModal(kind));
    } else if (f.kind === 'file') {
      const name = value ? decodeURIComponent(value.split('/').pop()) : 'aucune';
      box.innerHTML = label + '<div class="actions"><button type="button" class="ghostbtn">Choisir une image…</button></div><div class="help">' + PW.esc(name) + '</div>';
      box.querySelector('button').addEventListener('click', () => openPicker(w.id));
    }
    return box;
  }
  function setOption(w, k, v) {
    change(() => { w.opt = w.opt || {}; w.opt[k] = v; }, 'opt:' + w.id + ':' + k);
    board.redraw(w.id);
    drawSelection();
  }
  function drawProps() {
    props.textContent = '';
    const w = sel && find(sel);
    if (!w) { drawPageProps(); return; }
    const def = PW.TYPES[w.type], o = PW.options(w);
    const head = document.createElement('div');
    head.innerHTML = '<h3>' + PW.esc(def.name) + '</h3><div class="sub">' + PW.esc(def.detail ? def.detail(PW.S) : '') + '</div>';
    props.appendChild(head);
    for (const f of def.fields.concat(PW.COMMON)) props.appendChild(field(f, o[f.k], (v) => setOption(w, f.k, v), w));
    const geo = document.createElement('div');
    geo.className = 'f';
    geo.innerHTML = '<div class="l">Position et taille</div><div class="xy">' +
      [['x', 'X'], ['y', 'Y'], ['w', 'L'], ['h', 'H']].map((g) => '<label><span>' + g[1] + '</span><input type="number" data-geo="' + g[0] + '" value="' + Math.round(w[g[0]]) + '" aria-label="' + g[1] + '"></label>').join('') + '</div>';
    geo.addEventListener('change', (e) => {
      const input = e.target.closest('[data-geo]');
      if (!input) return;
      const v = Number(input.value);
      if (!isFinite(v)) return;
      change(() => { w[input.dataset.geo] = v; PW.fit(layout, w); });
      board.redraw(w.id);
      drawSelection();
      placeWidget(w);
    });
    props.appendChild(geo);
    const act = document.createElement('div');
    act.className = 'actions';
    act.innerHTML = '<button type="button" class="ghostbtn" data-a="dup">Dupliquer</button><button type="button" class="ghostbtn" data-a="front">Premier plan</button>' +
      '<button type="button" class="ghostbtn" data-a="back">Arrière-plan</button><button type="button" class="ghostbtn danger" data-a="del">Retirer</button>';
    act.addEventListener('click', (e) => {
      const a = e.target.closest('[data-a]');
      if (!a) return;
      ({ dup: duplicate, front: () => restack(true), back: () => restack(false), del: remove })[a.dataset.a]();
    });
    props.appendChild(act);
  }
  const GRADIENTS = [['night', 'Nuit'], ['aurora', 'Aurore'], ['ember', 'Braise'], ['slate', 'Ardoise'], ['black', 'Noir']];
  function drawPageProps() {
    const p = layout.pages[page];
    const head = document.createElement('div');
    head.innerHTML = '<h3>' + PW.esc(p.name) + '</h3><div class="sub">Page ' + (page + 1) + ' sur ' + layout.pages.length + '</div>' +
      '<div class="sub">Sur l\'écran Portall : balayez pour changer de page, et vers la droite depuis la première pour voir le bureau Windows.</div>';
    props.appendChild(head);
    props.appendChild(field({ k: 'name', l: 'Nom de la page', kind: 'text' }, p.name, (v) => {
      change(() => { p.name = v.slice(0, 32) || 'Page'; }, 'page:' + page);
      drawTabs();
      head.querySelector('h3').textContent = p.name;
    }));
    props.appendChild(field({k:'appearance',l:'Thème du dashboard',kind:'seg',opts:PW.THEMES},layout.appearance,
      (v)=>{change(()=>{layout.appearance=v;});draw();}));
    const bg = document.createElement('div');
    bg.className = 'f';
    const cur = layout.background;
    bg.innerHTML = '<div class="l">Fond du tableau</div><div class="bgs">' + GRADIENTS.map((g) => '<button type="button" data-g="' + g[0] + '" title="' + g[1] + '" aria-label="' + g[1] + '" class="' +
      (cur.kind === 'gradient' && cur.value === g[0] ? 'on' : '') + '"><span class="bg g-' + g[0] + '"></span></button>').join('') + '</div>' +
      '<div class="actions" style="margin-top:8px"><label class="ghostbtn" style="display:flex;gap:8px;align-items:center">Couleur <input type="color" value="' +
      (cur.kind === 'color' ? cur.value : '#0b1222') + '" aria-label="Couleur du fond"></label><button type="button" class="ghostbtn" data-pick>Image…</button></div>';
    bg.addEventListener('click', (e) => {
      const g = e.target.closest('[data-g]');
      if (g) { change(() => { layout.background = { kind: 'gradient', value: g.dataset.g }; }); draw(); return; }
      if (e.target.closest('[data-pick]')) openPicker('background');
    });
    bg.querySelector('input[type=color]').addEventListener('change', (e) => { change(() => { layout.background = { kind: 'color', value: e.target.value }; }); draw(); });
    props.appendChild(bg);
    props.appendChild(field({ k: 'rotate', l: 'Changer de page toutes les (0 = jamais)', kind: 'number', min: 0, max: 3600, unit: 's' }, layout.display.rotate,
      (v) => change(() => { layout.display.rotate = v; })));
    const size = document.createElement('div');
    size.className = 'f';
    const differs = screen.present && (screen.w !== layout.size[0] || screen.h !== layout.size[1]);
    size.innerHTML = '<div class="l">Taille du tableau</div><div>' + layout.size[0] + ' × ' + layout.size[1] + '</div>' +
      (differs ? '<div class="help">L’écran Portall fait ' + screen.w + ' × ' + screen.h + ' : le tableau y est réduit pour tenir.</div>' +
                 '<div class="actions"><button type="button" class="ghostbtn" data-fit>Adapter à ' + screen.w + ' × ' + screen.h + '</button></div>' : '');
    if (differs) size.querySelector('[data-fit]').addEventListener('click', () => { change(() => PW.rescale(layout, screen.w, screen.h)); draw(); });
    props.appendChild(size);
    if (layout.pages.length > 1) {
      const del = document.createElement('div');
      del.className = 'actions';
      del.innerHTML = '<button type="button" class="ghostbtn danger">Supprimer cette page</button>';
      del.querySelector('button').addEventListener('click', () => {
        change(() => layout.pages.splice(page, 1));
        page = Math.max(0, page - 1);
        draw();
      });
      props.appendChild(del);
    }
  }

  // ----------------------------------------------------------- servers

  const HELP = {
    unraid: ['Clé d’API', 'Unraid 7.2 ou plus : Settings › Management Access › API Keys, crée une clé avec le rôle Viewer (lecture seule). Avant 7.2, il faut le plugin Unraid Connect.', 'http://192.168.1.3'],
    proxmox: ['Jeton d’API', 'Datacenter › Permissions › API Tokens : crée un jeton en lecture seule (rôle PVEAuditor sur /). Colle-le sous la forme utilisateur@pam!nom=secret.', 'https://192.168.1.4:8006'],
  };
  let kind = 'unraid', resultTimer = 0;
  function setKind(k) {
    kind = k;
    $('kind').querySelectorAll('button').forEach((b) => b.classList.toggle('on', b.dataset.v === k));
    $('keylabel').textContent = HELP[k][0];
    $('keyhelp').textContent = HELP[k][1];
    $('surl').placeholder = HELP[k][2];
  }
  function openModal(k) {
    setKind(k || kind);
    $('sname').value = ''; $('surl').value = ''; $('skey').value = '';
    $('result').textContent = ''; $('result').className = '';
    $('ok').disabled = false;
    $('modal').hidden = false;
    $('sname').focus();
  }
  function closeModal() { $('modal').hidden = true; $('skey').value = ''; clearTimeout(resultTimer); }

  // A picture for the background or a picture widget: what was downloaded on
  // the screens (asked of the add-on), a link, or a file of this PC.
  let pickTarget = null;
  function pickSay(text, bad) { $('presult').textContent = text || ''; $('presult').className = bad ? 'bad' : ''; }
  function openPicker(target) {
    pickTarget = target;
    $('shots').innerHTML = '<div class="help">Recherche des images de l\'écran Portall…</div>';
    $('plink').value = '';
    pickSay('');
    $('picker').hidden = false;
    PW.send({ t: 'addon-files' });
  }
  function closePicker() { $('picker').hidden = true; pickTarget = null; }
  function drawShots(m) {
    const shots = $('shots');
    if (!m.ok) { shots.innerHTML = '<div class="help">' + PW.esc(m.error || 'Indisponible') + '</div>'; return; }
    if (!m.items.length) { shots.innerHTML = '<div class="help">Rien de téléchargé sur l\'écran pour l\'instant : la tuile Fichiers de l\'écran garde ce que vous téléchargez.</div>'; return; }
    shots.innerHTML = m.items.map((x) => '<button type="button" data-ref="' + PW.esc(x.ref) + '" title="' + PW.esc(x.name) + '"' +
      (x.thumb ? ' style="background-image:url(&quot;' + PW.esc(x.thumb) + '&quot;)"' : '') + '><span>' + PW.esc(x.name) + '</span></button>').join('');
  }
  $('shots').addEventListener('click', (e) => {
    const b = e.target.closest('[data-ref]');
    if (!b || pickTarget === null) return;
    pickSay('Copie de l\'image sur ce PC…');
    PW.send({ t: 'addon-pick', ref: b.dataset.ref, target: pickTarget });
  });
  $('linkForm').addEventListener('submit', (e) => {
    e.preventDefault();
    const url = $('plink').value.trim();
    if (!/^https?:\/\/\S+$/i.test(url)) { pickSay('Une adresse qui commence par http:// ou https://, s\'il vous plaît.', true); return; }
    pickSay('Téléchargement de l\'image…');
    PW.send({ t: 'link-pick', url, target: pickTarget });
  });
  $('ppc').addEventListener('click', () => { const t = pickTarget; closePicker(); PW.send({ t: 'pick-image', target: t }); });
  $('pclose').addEventListener('click', closePicker);
  $('kind').addEventListener('click', (e) => { const b = e.target.closest('button'); if (b) setKind(b.dataset.v); });
  $('cancel').addEventListener('click', closeModal);
  $('serverForm').addEventListener('submit', (e) => {
    e.preventDefault();
    const name = $('sname').value.trim(), url = $('surl').value.trim(), key = $('skey').value.trim();
    const result = $('result');
    result.className = 'bad';
    if (!/^https?:\/\/[^\s/?#]+/i.test(url)) { result.textContent = 'L’adresse commence par http:// ou https://'; return; }
    if (!key) { result.textContent = 'Il faut la ' + HELP[kind][0].toLowerCase() + '.'; return; }
    if (kind === 'proxmox' && !/^[^\s@]+@[^\s!]+![^\s=]+=\S+$/.test(key)) { result.textContent = 'Le jeton s’écrit utilisateur@pam!nom=secret.'; return; }
    result.className = '';
    result.textContent = 'Connexion…';
    $('ok').disabled = true;
    PW.send({ t: 'server-add', kind, name: name || url.replace(/^https?:\/\//i, '').split(/[:/]/)[0], url, key });
  });

  // ------------------------------------------------------------ the host

  PW.listen((m) => {
    if (m.t === 'layout') {
      if (loaded && !m.reload) return;
      clearTimeout(saveTimer);saveTimer=0;saveRevision++;
      loaded = true;
      const w = m.screen ? m.screen[0] : 0, h = m.screen ? m.screen[1] : 0;
      layout = m.layout ? PW.cleanLayout(m.layout, w, h) : PW.starterLayout(w, h);
      page = 0; sel = null; past.length = 0; future.length = 0;
      draw(); buttons();
      // Opening the editor is choosing the widgets: the first board is kept,
      // so it reaches the Portall screen without a change being needed.
      if (!m.layout) save();
      return;
    }
    if (m.t === 'screen') { screen = { w: m.w, h: m.h, present: !!m.present }; drawScreen(); if (!sel) drawProps(); return; }
    if (m.t === 'saved') {
      if (m.revision !== saveRevision) return;
      $('saved').textContent = m.ok ? 'Enregistré' : 'Non enregistré : ' + (m.error || 'erreur inconnue');
      return;
    }
    if (m.t === 'server-result') {
      const result = $('result');
      $('ok').disabled = false;
      result.className = m.ok ? 'ok' : 'bad';
      result.textContent = m.ok ? 'Relié.' + (m.fingerprint ? ' Certificat retenu : ' + m.fingerprint : '') : (m.error || 'Échec');
      if (m.ok) { $('skey').value = ''; resultTimer = setTimeout(closeModal, 1600); }
      return;
    }
    if (m.t === 'addon-files') { if (!$('picker').hidden) drawShots(m); return; }
    if (m.t === 'pick-error') { if (!$('picker').hidden) pickSay(m.error || 'Échec', true); return; }
    if (m.t === 'picked') {
      if (!m.url) return;
      if (!$('picker').hidden) closePicker();
      if (m.target === 'background') { change(() => { layout.background = { kind: 'image', value: m.url }; }); draw(); return; }
      const w = find(m.target);
      if (w) { setOption(w, 'src', m.url); drawProps(); }
      return;
    }
    PW.feed(m);
  });
  let catalogAt = 0;
  PW.onChange((m) => {
    board.update();
    if (m.t === 'scan' || m.t === 'servers' || m.t === 'server' || Date.now() - catalogAt > 5000) { catalogAt = Date.now(); drawCatalog(); }
    if (m.t === 'servers' && sel) { const w = find(sel); if (w && PW.TYPES[w.type].kind) drawProps(); }
  });
  (function tick() { board.update(true); setTimeout(tick, 1005 - (Date.now() % 1000)); })();
  new ResizeObserver(() => fitBoard()).observe(frame);
  setKind('unraid');
  draw();
  drawCatalog();
  buttons();
  PW.send({ t: 'ready', page: 'editor' });
})();
