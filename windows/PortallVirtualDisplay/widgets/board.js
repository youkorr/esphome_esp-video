// SPDX-License-Identifier: MIT
// Copyright (c) 2024-2026 youkorr
// Part of Portall: https://github.com/youkorr/esphome_esp-video
//
// The board's page: draws the layout the host hands it, at whatever size the
// Portall monitor is, and keeps it current with the data the host feeds.
'use strict';
(function () {
  const holder = document.getElementById('stage');
  const root = document.createElement('div');
  holder.appendChild(root);
  const ctx = { editing: false, command: (line) => PW.send({ t: 'cmd', line }) };
  const board = new PW.Board(root, ctx);
  let layout = null, page = 0, rotateTimer = 0, touchedAt = 0;

  function fitBoard() { if (layout) PW.scaleInto(root, holder, layout.size); }
  // from: the side the new page comes in from, for a page turned by a swipe.
  function show(n, from) {
    page = ((n % layout.pages.length) + layout.pages.length) % layout.pages.length;
    board.draw(layout, page);
    fitBoard();
    if (from) {
      root.classList.remove('from-left', 'from-right');
      void root.offsetWidth;
      root.classList.add('from-' + from);
    }
  }
  // Pages turn by themselves only when asked, and never under a hand that has
  // just touched the board.
  function rotate() {
    clearInterval(rotateTimer);
    if (layout.display.rotate > 0 && layout.pages.length > 1)
      rotateTimer = setInterval(() => { if (Date.now() - touchedAt > 15000) show(page + 1); }, layout.display.rotate * 1000);
  }
  PW.listen((m) => {
    if (m.t === 'layout') {
      const w = m.screen ? m.screen[0] : 0, h = m.screen ? m.screen[1] : 0;
      layout = m.layout ? PW.cleanLayout(m.layout, w, h) : PW.starterLayout(w, h);
      show(Math.min(page, layout.pages.length - 1));
      rotate();
      return;
    }
    if (m.t === 'page' && layout) { show(m.page, m.from === 'left' || m.from === 'right' ? m.from : null); return; }
    if (m.t === 'touch' && layout) { touch(m); return; }
    PW.feed(m);
  });
  PW.onChange(() => board.update());
  (function tick() { board.update(true); setTimeout(tick, 1005 - (Date.now() % 1000)); })();
  window.addEventListener('resize', fitBoard);
  // A click away from every widget turns the page -- the PC's own mouse.
  holder.addEventListener('click', (e) => {
    touchedAt = Date.now();
    if (!layout || e.target.closest('.w')) return;
    if (layout.pages.length > 1) show(page + 1);
  });

  // The panel's touches, as fractions of this window, the way an Android
  // home screen takes them: a tap presses what is under it and nothing else,
  // a drag that starts on a slider moves the slider, and a drag sideways
  // turns the page -- past the first page, the Windows desktop.
  const gestures = new Map();
  function under(x, y) { return document.elementFromPoint(x * innerWidth, y * innerHeight); }
  function ripple(x, y) {
    const r = document.createElement('i');
    r.className = 'touch-ripple';
    r.style.left = (x * innerWidth) + 'px';
    r.style.top = (y * innerHeight) + 'px';
    document.body.appendChild(r);
    setTimeout(() => r.remove(), 450);
  }
  function setRange(input, value) {
    const lo = Number(input.min || 0), hi = Number(input.max || 100);
    input.value = String(Math.round(Math.max(lo, Math.min(hi, value))));
    input.dispatchEvent(new Event('input', { bubbles: true }));
    input.dispatchEvent(new Event('change', { bubbles: true }));
  }
  function touch(m) {
    touchedAt = Date.now();
    if (m.k === 'tap') {
      ripple(m.x, m.y);
      const el = under(m.x, m.y);
      if (!el) return;
      const range = el.closest('input[type=range]');
      if (range) {
        const r = range.getBoundingClientRect();
        const lo = Number(range.min || 0), hi = Number(range.max || 100);
        setRange(range, lo + (m.x * innerWidth - r.left) / Math.max(1, r.width) * (hi - lo));
        return;
      }
      const target = el.closest('button, a, input, select, label');
      if (target && !target.disabled) target.click();
      return;
    }
    if (m.k === 'move') {
      let g = gestures.get(m.g);
      if (!g) {
        if (gestures.size > 32) gestures.clear();
        const el = under(m.x, m.y);
        const range = el && el.closest('input[type=range]');
        g = { range, value: range ? Number(range.value) : 0 };
        gestures.set(m.g, g);
      }
      if (g.range && g.range.isConnected) {
        const r = g.range.getBoundingClientRect();
        g.value += m.dx * innerWidth / Math.max(1, r.width) * (Number(g.range.max || 100) - Number(g.range.min || 0));
        setRange(g.range, g.value);
      }
      return;
    }
    if (m.k === 'swipe') {
      const g = gestures.get(m.g);
      if (g && g.range) return;
      if (m.d === 'left' && page < layout.pages.length - 1) show(page + 1, 'right');
      else if (m.d === 'right' && page > 0) show(page - 1, 'left');
      else if (m.d === 'right') PW.send({ t: 'desktop' });
    }
  }
  layout = PW.starterLayout(holder.clientWidth || 1280, holder.clientHeight || 800);
  show(0);
  PW.send({ t: 'ready', page: 'board' });
})();
