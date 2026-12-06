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
  function show(n) {
    page = ((n % layout.pages.length) + layout.pages.length) % layout.pages.length;
    board.draw(layout, page);
    fitBoard();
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
    if (m.t === 'page' && layout) { show(m.page); return; }
    PW.feed(m);
  });
  PW.onChange(() => board.update());
  (function tick() { board.update(true); setTimeout(tick, 1005 - (Date.now() % 1000)); })();
  window.addEventListener('resize', fitBoard);
  // A tap or a click away from every widget turns the page.
  holder.addEventListener('click', (e) => {
    touchedAt = Date.now();
    if (!layout || e.target.closest('.w')) return;
    if (layout.pages.length > 1) show(page + 1);
  });
  layout = PW.starterLayout(holder.clientWidth || 1280, holder.clientHeight || 800);
  show(0);
  PW.send({ t: 'ready', page: 'board' });
})();
