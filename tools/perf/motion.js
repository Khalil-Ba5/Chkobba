// Card motion audit, injected before page scripts (motion.py).
// Every frame it looks at every card on screen and logs:
//   jump      a card moved more than 3 px between two frames with no animation
//             on it or its ancestors (an instant reflow or snap)
//   pop       a face card appeared with no flight or fade bringing it there
//   flicker   a card vanished for 1-6 frames and came back at the same place
//   double    two copies of the same face card visible at once, apart
//   start     a flight's first frame is more than 2 px from where the card was
//   land      the card shown after a flight is more than 2 px from where the flight ended
//   covered   a flying card is painted under another element (bar, panel, top bar)
//   clipped   a flying card is cut by an ancestor's overflow
//   cue       the "Your turn!" cue showed while a card was still flying
//   rtl       the table or a hand is laid out right to left
// window.__mo = { issues: [[t, kind, detail]], flights: n, events: [[t, name]] }
(function () {
  if (window.__mo) return;
  var MO = window.__mo = { issues: [], flights: 0, events: [], frames: 0 };
  var T0 = performance.now();
  function now() { return Math.round(performance.now() - T0); }
  var seen = {};
  var quietUntil = 2500;          // page load, and the test rig's resync, are not moves
  // DOM changes since the last frame, named for the jump reports (what moved the card).
  var muts = [];
  function startMuts() {
    if (!window.MutationObserver || !document.body) { setTimeout(startMuts, 50); return; }
    new MutationObserver(function (ms) {
      ms.forEach(function (m) {
        var t = m.target;
        if (t.closest && t.closest('.card-in-flight, .chk-particle')) return;
        var name = t.id || String(t.className || t.nodeName).split(' ').slice(0, 2).join('.');
        muts.push(m.type === 'attributes' ? m.attributeName + '@' + name : 'dom@' + name);
      });
      if (muts.length > 40) muts.splice(0, muts.length - 40);
    }).observe(document.body, { subtree: true, childList: true, attributes: true, attributeFilter: ['class', 'style'] });
  }
  startMuts();
  addEventListener('resize', function () { MO.mark('resize ' + innerWidth + 'x' + innerHeight); });
  document.addEventListener('visibilitychange', function () { MO.mark('visibility ' + document.visibilityState); });
  function why() { return muts.length ? ' after ' + muts.slice(-6).join(', ') : ''; }
  function issue(kind, detail, dedupe) {
    var k = kind + '|' + (dedupe || detail);
    var t = now();
    if (t < quietUntil && kind !== 'rtl') return;
    if (seen[k] && t - seen[k] < 1500) return;
    seen[k] = t;
    MO.issues.push([t, kind, detail]);
    if (MO.issues.length > 600) MO.issues.shift();
  }
  MO.mark = function (n) { MO.events.push([now(), n]); if (n === 'rig') quietUntil = now() + 1800; };

  var FLY = '.card-in-flight, .opp-reveal-card';
  var CARD_SEL = '.card:not(.pile-card), .opp-reveal-card';
  function str(el) {
    var s = (el.dataset && el.dataset.cardStr) || '';
    if (!s && !el.classList.contains('card-back')) {
      var t = (el.textContent || '').trim();
      if (/^(10|[A2-9QJK])[♦♥♠♣]$/.test(t)) s = t;
    }
    return s;
  }
  function where(el) {
    if (el.closest('#hand-cards')) return 'hand';
    if (el.closest('#table-cards')) return 'table';
    if (el.closest('#bot-cards, .seat-cards')) return 'opp';
    if (el.closest('.cap-pile, .deck-stack')) return 'pile';
    if (el.matches(FLY) || el.closest(FLY)) return 'flight';
    return (el.parentElement && el.parentElement.id) || 'other';
  }
  function visRect(el) {
    if (!el.isConnected) return null;
    var r = el.getBoundingClientRect();
    if (r.width < 4 || r.height < 4) return null;
    var cs = getComputedStyle(el);
    if (cs.visibility !== 'visible' || cs.display === 'none' || +cs.opacity < 0.15) return null;
    for (var a = el.parentElement; a && a !== document.body; a = a.parentElement) {
      var s = getComputedStyle(a);
      if (s.display === 'none' || +s.opacity < 0.15) return null;
    }
    return r;
  }
  var ids = new WeakMap(), nid = 0;
  function idOf(el) { var v = ids.get(el); if (!v) { v = ++nid; ids.set(el, v); } return v; }
  function moving(el) {
    for (var a = el; a && a !== document.documentElement; a = a.parentElement) {
      if (!a.getAnimations) break;
      var as = a.getAnimations();
      for (var i = 0; i < as.length; i++) {
        var p = as[i].playState;
        if (p === 'running' || (p === 'finished' && a.matches && a.matches(FLY))) return true;
        if (p === 'running' || p === 'pending') return true;
      }
      if (a.matches && a.matches(FLY)) return true;
    }
    return false;
  }
  function c(r) { return { x: r.left + r.width / 2, y: r.top + r.height / 2, w: r.width, h: r.height, l: r.left, t: r.top }; }
  function dist(a, b) { return Math.hypot(a.x - b.x, a.y - b.y); }

  var prev = new Map();          // element id -> {p, moving, s}
  var prevByStr = {};            // card -> [centres] last frame
  var lastVisible = {};          // card -> {t, p, frame}
  var flyPrev = [], flyHist = [];  // flying elements' centres: last frame, last 5 frames
  var cueWas = false;
  var pendingLand = [];          // [{s, p, frame}] flights that just ended
  var frameNo = 0;

  /* Flights: where they start and where they end */
  var origAnimate = Element.prototype.animate;
  Element.prototype.animate = function (k, o) {
    var an = origAnimate.apply(this, arguments);
    try {
      var el = this;
      if (!el.matches || !el.matches(FLY + ', .card')) return an;
      var it = (o && typeof o === 'object') ? o.iterations : 1;
      if (it === Infinity) return an;
      var s = str(el);
      var kfs = Array.isArray(k) ? k : [];
      var travels = kfs.length && new Set(kfs.map(function (f) { return f.transform || ''; })).size > 1;
      if (el.matches(FLY) && travels) {
        MO.flights++;
        var r0 = el.getBoundingClientRect();
        // The same card's last place before this flight (face cards only).
        if (s && prevByStr[s]) {
          var p0 = c(r0), best = Infinity;
          prevByStr[s].forEach(function (q) { if (!q.fly) best = Math.min(best, dist(q, p0)); });
          var src = prevByStr[s].filter(function (q) { return !q.fly; })[0];
          if (best !== Infinity && best > 2) issue('start', s + ' ' + Math.round(best) + 'px from ' + (prevByStr[s][0].w ? 'its card' : '?') +
            (best > 20 && src ? ' (' + where(src.el) + ' ' + (src.el.parentElement && src.el.parentElement.className) + ' ' + Math.round(src.x) + ',' + Math.round(src.y) + ' → flight ' + Math.round(p0.x) + ',' + Math.round(p0.y) + ' ' + (el.className || '') + ') ' + String(new Error().stack).split(String.fromCharCode(10)).slice(2, 7).map(function (l) { return l.trim().replace(/https?:[^ )]*\//, ''); }).join(' < ') : '') + why(), 'start' + s);
        }
        an.finished.then(function () {
          if (!el.isConnected) return;
          var r = el.getBoundingClientRect(), op = +getComputedStyle(el).opacity;
          if (s && op > 0.5) pendingLand.push({ s: s, p: c(r), frame: frameNo, wasIn: where(el) });
        }, function () {});
      }
    } catch (e) {}
    return an;
  };

  /* Layering of flying cards */
  function covered(el) {
    var r = el.getBoundingClientRect();
    if (r.width < 4) return null;
    // Points well inside the card: a box corner of a turned card is outside it.
    var pts = [[r.left + r.width / 2, r.top + r.height / 2],
               [r.left + r.width * 0.3, r.top + r.height * 0.3], [r.left + r.width * 0.7, r.top + r.height * 0.7]];
    var old = el.style.pointerEvents;
    el.style.pointerEvents = 'auto';
    var hit = null;
    try {
      for (var i = 0; i < pts.length && !hit; i++) {
        var x = pts[i][0], y = pts[i][1];
        if (x < 0 || y < 0 || x >= innerWidth || y >= innerHeight) continue;
        var stack = document.elementsFromPoint(x, y);
        var at = stack.findIndex(function (n) { return n === el || el.contains(n); });
        if (at < 0) {
          // Not hit-testable: compare with the fixed layers it crosses (bar, sheets, top bar).
          var z = +getComputedStyle(el).zIndex || 0;
          for (var j2 = 0; j2 < stack.length && !hit; j2++) {
            var m = stack[j2];
            for (var a2 = m; a2 && a2 !== document.body; a2 = a2.parentElement) {
              var s2 = getComputedStyle(a2);
              if ((s2.position === 'fixed' || s2.position === 'sticky') && (+s2.zIndex || 0) > z) {
                hit = (a2.id ? '#' + a2.id : String(a2.className).split(' ')[0]) + ' (z ' + s2.zIndex + ' > ' + z + ')';
                break;
              }
            }
          }
          continue;
        }
        for (var j = 0; j < at; j++) {
          var n = stack[j];
          if (n.closest(FLY) || n.closest('.chk-particle,.fx-banner,.felt-flash,.fx-haya,.fx-chkobba,.fly-layer')) continue;
          var cs = getComputedStyle(n);
          if (cs.visibility === 'hidden' || +cs.opacity < 0.1) continue;
          hit = n.id ? '#' + n.id : (String(n.className || n.tagName).split(' ')[0]);
          break;
        }
      }
    } finally { el.style.pointerEvents = old; }
    return hit;
  }
  function clipped(el) {
    var r = el.getBoundingClientRect();
    for (var a = el.parentElement; a && a !== document.body; a = a.parentElement) {
      var cs = getComputedStyle(a);
      if (cs.overflowX === 'visible' && cs.overflowY === 'visible') continue;
      var ar = a.getBoundingClientRect();
      if (r.left < ar.left - 1 || r.right > ar.right + 1 || r.top < ar.top - 1 || r.bottom > ar.bottom + 1)
        return (a.id ? '#' + a.id : String(a.className).split(' ')[0]);
    }
    return null;
  }

  function frame() {
    frameNo++; MO.frames++;
    var t = now();
    var cur = new Map(), byStr = {}, fly = [];
    var els = document.querySelectorAll(CARD_SEL);
    for (var i = 0; i < els.length; i++) {
      var el = els[i], r = visRect(el);
      if (!r) continue;
      var p = c(r), id = idOf(el), s = str(el), mv = moving(el), isFly = el.matches(FLY) || !!el.closest(FLY);
      cur.set(id, { p: p, mv: mv, s: s, el: el });
      if (isFly) fly.push(p);
      if (s) (byStr[s] = byStr[s] || []).push({ x: p.x, y: p.y, w: p.w, fly: isFly, el: el });
      var q = prev.get(id);
      if (q && !mv && !q.mv && !isFly) {
        var d = dist(p, q.p);
        if (d > 3) issue('jump', (s || 'back') + ' in ' + where(el) + ' moved ' + Math.round(d) + 'px' +
                          (muts.length ? ' after ' + muts.slice(-6).join(', ') : ''), 'jump' + (s || id));
      }
      if (s && !q && !mv && !isFly && t > 2500 && !el.closest('#cut-choice-overlay')) {   // the cut popup opening is not a move
        // Appeared this frame: was a flight or the same card right there?
        var close = function (f) { return Math.hypot(f.x - p.x, f.y - p.y) < 24; };
        var near = flyPrev.some(close) || (prevByStr[s] || []).some(close);
        var lv = lastVisible[s];
        var gap = -1;
        if (!near) for (var g = flyHist.length - 1; g >= 0 && gap < 0; g--) if (flyHist[g].some(close)) gap = flyHist.length - g;
        if (gap > 0) issue('gap', s + ' invisible ' + gap + ' frame(s) between its flight and ' + where(el) +
                           (muts.length ? ' after ' + muts.slice(-6).join(', ') : ''), 'gap' + s);
        else if (!near) {
          if (lv && frameNo - lv.frame <= 6 && Math.hypot(lv.p.x - p.x, lv.p.y - p.y) < 6) issue('flicker', s + ' in ' + where(el), 'flicker' + s);
          else if (!lv || frameNo - lv.frame > 1) issue('pop', s + ' appeared in ' + where(el) + (lv ? ' (' + Math.round(Math.hypot(lv.p.x - p.x, lv.p.y - p.y)) + 'px from its last place, ' + (lv.p.el ? where(lv.p.el) : '?') + ' ' + Math.round(lv.p.x) + ',' + Math.round(lv.p.y) + ' ' + (frameNo - lv.frame) + ' frames ago)' : '') + why(), 'pop' + s);
        }
      }
    }
    Object.keys(byStr).forEach(function (s) {
      var a = byStr[s];
      if (a.length > 1) {
        for (var i = 0; i < a.length; i++) for (var j = i + 1; j < a.length; j++) {
          if (Math.hypot(a[i].x - a[j].x, a[i].y - a[j].y) > 12) {
            var dd = function (q) { return where(q.el) + ' ' + Math.round(q.x) + ',' + Math.round(q.y) + ' ' + q.el.className + ' op ' + getComputedStyle(q.el).opacity; };
            issue('double', s + ' shown twice (' + dd(a[i]) + ' | ' + dd(a[j]) + ')', 'double' + s);
          }
        }
      }
      lastVisible[s] = { t: t, p: a[0], frame: frameNo };
    });
    // Landings: the real card should be where the flight ended.
    pendingLand = pendingLand.filter(function (L) {
      var real = (byStr[L.s] || []).filter(function (x) { return !x.fly; });
      if (real.length) {
        var d = Math.min.apply(null, real.map(function (x) { return Math.hypot(x.x - L.p.x, x.y - L.p.y); }));
        if (d > 2) issue('land', L.s + ' landed ' + Math.round(d) + 'px from its card in ' + where(real[0].el), 'land' + L.s);
        return false;
      }
      return frameNo - L.frame < 4;
    });
    // Layering, every third frame.
    if (frameNo % 3 === 0) {
      document.querySelectorAll(FLY).forEach(function (el) {
        if (!visRect(el)) return;
        var cv = covered(el), cl = clipped(el), s = str(el) || 'back';
        if (cv) issue('covered', s + ' flies under ' + cv, 'cov' + cv);
        if (cl) issue('clipped', s + ' cut by ' + cl, 'clip' + cl);
      });
    }
    var cue = !!document.querySelector('.turn-cue.show');
    if (cue && !cueWas && fly.length) issue('cue', '"Your turn!" started while ' + fly.length + ' card(s) fly', 'cue');
    cueWas = cue;
    flyHist.push(fly); if (flyHist.length > 5) flyHist.shift();
    prev = cur; prevByStr = byStr; flyPrev = fly;
    muts = [];
    requestAnimationFrame(frame);
  }
  requestAnimationFrame(frame);

  /* The table must not be mirrored in right-to-left pages. */
  setInterval(function () {
    ['#table-cards', '#hand-cards', '.felt', '.team-board', '.board'].forEach(function (sel) {
      var el = document.querySelector(sel);
      if (el && getComputedStyle(el).direction === 'rtl') issue('rtl', sel + ' is right to left', 'rtl' + sel);
    });
  }, 2000);

  /* Deck count changes, for the timeline. */
  function watchDeck() {
    var d = document.querySelector('.deck-count, #deck-count');
    if (!d) return setTimeout(watchDeck, 500);
    var last = d.textContent;
    new MutationObserver(function () {
      if (d.textContent !== last) { MO.mark('deck ' + last + '→' + d.textContent + (document.querySelector(FLY) ? ' (flying)' : '')); last = d.textContent; }
    }).observe(d, { childList: true, characterData: true, subtree: true });
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', watchDeck); else watchDeck();
})();
