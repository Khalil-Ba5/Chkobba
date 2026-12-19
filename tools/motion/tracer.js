/* Motion lab tracer (tools/motion). Injected before the page's own scripts.
   Records, with performance.now() times:
     ev     every socket event: arrived (raw), delivered (after the shaper), name, seq, seat, card
     anim   every finite Element.animate(): element, intended duration, real start / end, status
     frames rAF frame deltas;  long  long tasks;  turn  the turn indicator every 100 ms
   And shapes delivery (latency, jitter, bursts, one stall, "background") without touching the server.
   Nothing here changes what the page does except the delivery time of socket events. */
(function () {
  'use strict';
  var T = window.__T = { ev: [], anim: [], frames: [], long: [], turn: [], moves: [], cfg: window.__LAB || {}, t0: performance.now(), snap: null, errors: [] };
  var now = function () { return performance.now(); };
  var cfg = T.cfg;     // {lat, jit, burst, stall:[atMs,forMs], seed}
  var rnd = (function (s) { s = (s || 1) >>> 0; return function () { s = (s * 1664525 + 1013904223) >>> 0; return s / 4294967296; }; })(cfg.seed || 1);
  window.addEventListener('error', function (e) { T.errors.push(String(e.message).slice(0, 200)); });

  /* ── animations ─────────────────────────────────────────────────── */
  var KNOWN = ['card-in-flight', 'opp-reveal-card', 'hand-card', 'table-card', 'bot-capture-card', 'cap-pile', 'deck-stack',
               'fx-banner', 'fx-chkobba', 'chk-particle', 'turn-ring', 'felt', 'card-back', 'conn-banner', 'lm-line', 'seat-card'];
  function nameOf(el) {
    var c = (el && typeof el.className === 'string') ? el.className.split(/\s+/) : [];
    for (var i = 0; i < KNOWN.length; i++) if (c.indexOf(KNOWN[i]) >= 0) return KNOWN[i];
    return (c[0] || (el && el.tagName || '?').toLowerCase());
  }
  var origAnimate = Element.prototype.animate, aid = 0;
  Element.prototype.animate = function (kf, opts) {
    var a = origAnimate.apply(this, arguments);
    try {
      var o = typeof opts === 'number' ? { duration: opts } : (opts || {});
      if (o.iterations === Infinity) return a;
      var rec = { id: ++aid, name: nameOf(this), card: this.dataset && (this.dataset.cardStr || this.dataset.card) || null,
                  made: now(), dur: +o.duration || 0, delay: +o.delay || 0, start: null, end: null, status: 'run',
                  tf: !!(kf && (Array.isArray(kf) ? kf.some(function (k) { return k.transform; }) : kf.transform)) };
      T.anim.push(rec);
      a.__rec = rec;
      (this.__recs = this.__recs || []).push(rec);
      // Two clocks: start/end are when the page's callbacks ran (late under CPU load); tstart/tend are
      // the animation timeline's own times, which is what the eye sees (the compositor keeps time).
      a.ready.then(function () { rec.start = now(); rec.tstart = a.startTime; }, function () {});
      a.finished.then(function () { rec.end = now(); rec.status = 'finished'; rec.tend = document.timeline.currentTime; },
                      function () { rec.end = now(); rec.status = 'cancelled'; rec.tend = document.timeline.currentTime; });
    } catch (e) {}
    return a;
  };

  /* A flying copy that is taken off the page while its animation still has time left is a flight cut short
     (the eye sees the card vanish): the time it was removed is kept on every animation of that element. */
  try {
    new MutationObserver(function (ms) {
      var t = now();
      ms.forEach(function (m) {
        m.removedNodes.forEach(function (n) {
          if (n.nodeType !== 1) return;
          [n].concat(Array.prototype.slice.call(n.querySelectorAll ? n.querySelectorAll('*') : [])).forEach(function (e) {
            (e.__recs || []).forEach(function (r) { if (r.removed == null) r.removed = t; });
          });
        });
      });
    }).observe(document, { childList: true, subtree: true });
  } catch (e) {}

  /* Who ends a flight early? finish() / cancel() called by the page, with the caller. */
  ['finish', 'cancel'].forEach(function (m) {
    var orig = Animation.prototype[m];
    Animation.prototype[m] = function () {
      try {
        if (this.__rec && this.playState === 'running') {
          this.__rec.forced = m + '@' + Math.round(now() - (this.__rec.start || this.__rec.made));
          this.__rec.by = String(new Error().stack).split('\n').slice(2, 5).map(function (s) { return s.trim().replace(location.origin, ''); }).join(' < ');
        }
      } catch (e) {}
      return orig.apply(this, arguments);
    };
  });

  /* Layout reads: how many getBoundingClientRect calls, and when (a flight should cost none per frame). */
  T.reads = [];
  var origGBCR = Element.prototype.getBoundingClientRect;
  Element.prototype.getBoundingClientRect = function () { if (T.reads.length < 20000) T.reads.push(now()); return origGBCR.call(this); };

  /* Debug only (window.__LAB.debug): who turns the hand on, who redraws it. They record call stacks, so they
     stay off while measuring. */
  if (window.__LAB && window.__LAB.debug) {
  /* Who turns the hand on? (turn-me on the body, .selectable on a card: the stack of the call) */
  T.cls = [];
  var origAdd = DOMTokenList.prototype.add;
  DOMTokenList.prototype.add = function () {
    try {
      for (var i = 0; i < arguments.length; i++) {
        var c = arguments[i];
        if (c === 'turn-me' || (c === 'selectable' && this.value.indexOf('hand-card') >= 0)) {
          if (T.cls.length < 400) T.cls.push([now(), c, String(new Error().stack).split('\n').slice(2, 11).map(function (s) {
            return s.trim().replace(location.origin, '').replace(/^at /, '');
          }).join(' < ')]);
        }
      }
    } catch (e) {}
    return origAdd.apply(this, arguments);
  };
  var origToggle = DOMTokenList.prototype.toggle;
  DOMTokenList.prototype.toggle = function (c, force) {
    try {
      if ((c === 'turn-me' || (c === 'selectable' && this.value.indexOf('hand-card') >= 0)) && force !== false && T.cls.length < 400)
        T.cls.push([now(), c + '(toggle)', String(new Error().stack).split('\n').slice(2, 11).map(function (s) {
          return s.trim().replace(location.origin, '').replace(/^at /, '');
        }).join(' < ')]);
    } catch (e) {}
    return origToggle.apply(this, arguments);
  };

  /* Who redraws the hand / table? (the stack of the innerHTML write) */
  try {
    var desc = Object.getOwnPropertyDescriptor(Element.prototype, 'innerHTML');
    T.rend = [];
    Object.defineProperty(Element.prototype, 'innerHTML', {
      configurable: true, enumerable: desc.enumerable, get: desc.get,
      set: function (v) {
        try {
          if (this.id === 'hand-cards' || this.id === 'table-cards') {
            T.rend.push([now(), this.id, String(new Error().stack).split('\n').slice(2, 6).map(function (s) {
              return s.trim().replace(location.origin, '').replace(/^at /, '');
            }).join(' < ')]);
          }
        } catch (e) {}
        return desc.set.call(this, v);
      }
    });
  } catch (e) {}

  }

  /* ── fetch (the solo table talks over HTTP) ───────────────────────── */
  var origFetch = window.fetch;
  window.fetch = function (u, o) {
    var url = String(u && u.url || u), t0 = now();
    var rec = { name: 'fetch', url: url.replace(location.origin, ''), arrived: t0, delivered: null, handled: null };
    if (/\/api\/|\/play|\/move|\/start/.test(url) && !/perf|prefs|profile|log|metrics|sw/.test(url)) T.ev.push(rec); else rec = null;
    var p = origFetch.apply(this, arguments);
    if (rec) p.then(function () { rec.arrived = now(); rec.sent = t0; rec.handled = now(); }, function () {});
    return p;
  };

  /* ── the table and the hands: which cards appeared / vanished, and when ── */
  function watchZones() {
    var zones = { table: '#table-cards', hand: '#hand-cards', seatcards: '#bot-cards' };
    var prev = {};
    Object.keys(zones).forEach(function (z) {
      var host = document.querySelector(zones[z]); if (!host) return;
      prev[z] = null;
      function cards() {
        var o = {}; host.querySelectorAll('.card[data-card-str]').forEach(function (e) {
          if (e.classList.contains('table-slot-empty')) return;
          var vis = e.style.visibility !== 'hidden'; o[e.dataset.cardStr] = vis ? 1 : (o[e.dataset.cardStr] || 0); }); return o; }
      new MutationObserver(function () {
        var c = cards(), p = prev[z] || {}, t = now();
        Object.keys(c).forEach(function (k) { if (c[k] && !p[k]) T.moves.push([t, z, '+', k]); });
        Object.keys(p).forEach(function (k) { if (p[k] && !c[k]) T.moves.push([t, z, '-', k]); });
        prev[z] = c;
      }).observe(host, { childList: true, subtree: true, attributes: true, attributeFilter: ['style', 'class'] });
    });
  }
  var wz = setInterval(function () { if (document.querySelector('#table-cards')) { clearInterval(wz); watchZones(); } }, 20);

  /* ── frames, long tasks ─────────────────────────────────────────── */
  var last = 0;
  (function tick(t) {
    if (last && !document.hidden) T.frames.push([t, t - last]);
    last = document.hidden ? 0 : t;
    requestAnimationFrame(tick);
  })(0);
  try { new PerformanceObserver(function (l) { l.getEntries().forEach(function (e) { T.long.push([e.startTime, e.duration]); }); }).observe({ entryTypes: ['longtask'] }); } catch (e) {}

  /* ── turn indicator, every 100 ms ───────────────────────────────── */
  setInterval(function () {
    var b = document.body; if (!b) return;
    var ring = document.querySelector('.turn-ring');
    var host = ring && ring.parentNode;
    var vis = !!(ring && ring.getBoundingClientRect().width > 4);
    T.turn.push([now(), b.classList.contains('turn-me') ? 'me' : (b.classList.contains('turn-wait') ? 'wait' : ''),
                 vis ? 1 : 0, document.querySelector('.turn-dots') ? 1 : 0,
                 vis ? (host.closest('.opp-zone,.seat-opp,[data-seat]') ? (host.closest('.opp-zone') ? 'opp' : 'seat') : 'me') : '',
                 T.snap && T.snap.turn ? 1 : 0, T.snap && T.snap.turn ? (T.snap.turn.mine ? 'me' : 'opp') : '',
                 document.querySelectorAll('#hand-cards .hand-card.selectable').length,
                 document.querySelectorAll('body > .card-in-flight, body > .opp-reveal-card, body > .fly-layer').length,
                 T.snap && T.snap.turn ? T.snap.turn.key : '']);
  }, 100);

  /* ── socket: record + shape ─────────────────────────────────────── */
  var lastDeliver = 0, held = [], inStall = false;
  function deliver(sock, orig, packet, rec) {
    rec.delivered = now();
    try { orig.call(sock, packet); } catch (e) { T.errors.push('handler ' + rec.name + ': ' + String(e).slice(0, 160)); }
    rec.handled = now();
  }
  function patch(sock) {
    if (sock.__patched) return; sock.__patched = true;
    var orig = sock.onevent;
    sock.onevent = function (packet) {
      var args = packet.data || [], name = args[0], d = args[1] || {};
      var rec = { name: name, arrived: now(), seq: d.seq || null, seat: (typeof d.seat === 'number') ? d.seat : null,
                  card: d.card || d.played_card || (d.event && (d.event.card || d.event.played_card)) || null };
      if (d.event) { rec.kind = d.event.type || d.event.kind || null; if (typeof d.event.seat === 'number') rec.seat = d.event.seat; }
      if (name === 't_state' || name === 't_event' || name === 't_round') { var v = d.view || {}; rec.turn = !!v.your_turn; rec.cp = v.current_seat; T.tview = v; }
      if (name === 'state_snapshot') {
        rec.pending = d.pending_bot_played_card || null; rec.cp = d.current_player; rec.round_over = !!d.round_over; rec.match_over = !!d.match_over;
        rec.nmoves = (d.move_history_len != null) ? d.move_history_len : null; rec.turn = !!d.turn;
        T.snap = d;
        rec.hand = (d.human_hand || []).join(','); rec.hc = d.human_is_current; rec.botn = d.bot_hand_count;
        rec.tbl = (d.table_slots || []).map(function (s) { return s && (s.card || s) || '-'; }).join(',');
      }
      if (d.turn && d.turn.key) rec.tkey = d.turn.key;
      if (name === 'turn_timer') T.snap = Object.assign({}, T.snap || {}, { turn: d.turn });
      T.ev.push(rec);
      var lat = cfg.lat || 0, jit = cfg.jit || 0;
      var wait = lat + (jit ? (rnd() * 2 - 1) * jit : 0);
      var at = Math.max(now() + Math.max(0, wait), lastDeliver);           // order is kept, as on one TCP connection
      if (cfg.burst && name !== 'turn_timer' && now() > (cfg.burstAfter || 0)) {
        // hold events and release them together: 2-3 at a time
        held.push([rec, packet]);
        var n = cfg.burst;
        if (held.length >= n) { flush(); } else if (held.length === 1) { setTimeout(flush, 700); }
        return;
      }
      if (cfg.stall && !inStall && now() - T.t0 > cfg.stall[0] && !cfg.__stalled) {
        cfg.__stalled = true; inStall = true;
        setTimeout(function () { inStall = false; }, cfg.stall[1]);
      }
      if (inStall) at = Math.max(at, now() + cfg.stall[1]);
      lastDeliver = at;
      var delay = Math.max(0, at - now());
      if (!delay) return deliver(sock, orig, packet, rec);
      setTimeout(function () { deliver(sock, orig, packet, rec); }, delay);
      function flush() {
        var h = held; held = [];
        var when = Math.max(now() + (lat || 0), lastDeliver);
        lastDeliver = when;
        setTimeout(function () { h.forEach(function (x) { deliver(sock, orig, x[1], x[0]); }); }, Math.max(0, when - now()));
      }
    };
  }
  if (cfg.bg) setTimeout(function () { window.__lab.background(cfg.bg[1]); }, cfg.bg[0]);
  window.__lab = {
    patch: patch,
    // Backgrounded: events queue up for ms, then the page comes back and gets them all at once.
    background: function (ms) {
      cfg.__bg = true;
      var proto = Document.prototype;
      Object.defineProperty(document, 'hidden', { configurable: true, get: function () { return true; } });
      Object.defineProperty(document, 'visibilityState', { configurable: true, get: function () { return 'hidden'; } });
      document.dispatchEvent(new Event('visibilitychange'));
      cfg.stall = [0, ms]; cfg.__stalled = false;
      setTimeout(function () {
        delete document.hidden; delete document.visibilityState;
        document.dispatchEvent(new Event('visibilitychange')); window.dispatchEvent(new Event('pageshow'));
      }, ms + 50);
    }
  };
  // The page's own code wraps window.io (js/conn-stats.js), so the socket is taken
  // from Game.socket the moment it exists (before the first event can arrive).
  // The 2v2 page keeps its socket in a closure but hands it to ChkClock.attach().
  var _clk;
  Object.defineProperty(window, 'ChkClock', {
    configurable: true,
    get: function () { return _clk; },
    set: function (v) {
      _clk = v;
      if (v && typeof v.attach === 'function' && !v.__w) {
        var at = v.attach; v.__w = 1;
        v.attach = function (sock) { try { patch(sock); } catch (e) {} return at.apply(this, arguments); };
      }
    }
  });
  var poll = setInterval(function () {
    var g = window.Game;
    if (g && g.socket) { patch(g.socket); clearInterval(poll); }
    else if (window.socket && window.socket.onevent && window.socket.io) { patch(window.socket); clearInterval(poll); }   // the 2v2 table
  }, 1);
})();
