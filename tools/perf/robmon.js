// Robustness sampler, injected before page scripts.
(function () {
  if (window.__rb) return;
  var RB = window.__rb = { clip: [], cover: [], block: [], blockMax: 0, moves: [], errors: [], kf: [] };
  var FLY = '.card-in-flight, .opp-reveal-card';
  function clippedBy(el) {
    var r = el.getBoundingClientRect();
    for (var a = el.parentElement; a && a !== document.body && a !== document.documentElement; a = a.parentElement) {
      var cs = getComputedStyle(a);
      if (cs.overflowX === 'visible' && cs.overflowY === 'visible') continue;
      var ar = a.getBoundingClientRect();
      if (r.left < ar.left - 1 || r.right > ar.right + 1 || r.top < ar.top - 1 || r.bottom > ar.bottom + 1)
        return (a.id ? '#' + a.id : a.className.toString().split(' ')[0]) + ' (' + cs.overflowX + '/' + cs.overflowY + ')';
    }
    return null;
  }
  function coveredBy(el) {
    var r = el.getBoundingClientRect();
    if (r.width < 4 || r.height < 4) return null;
    var x = r.left + r.width / 2, y = r.top + r.height / 2;
    if (x < 0 || y < 0 || x > innerWidth || y > innerHeight) return null;
    var cs = getComputedStyle(el);
    if (+cs.opacity < 0.05) return null;
    var top = document.elementFromPoint(x, y);
    if (!top || el.contains(top) || top.closest(FLY) || top.closest('.chk-particle,.fx-banner,.felt-flash,.fx-haya,.fx-chkobba'))
      return null;
    // The element may ignore hits (pointer-events:none): find it in the stack.
    var stack = document.elementsFromPoint(x, y);
    var i = stack.findIndex(function (n) { return el.contains(n) || n === el; });
    if (i < 0) return null;            // pointer-events:none all the way: cannot tell
    var above = stack.slice(0, i).filter(function (n) {
      return !n.closest(FLY) && !n.closest('.chk-particle,.fx-banner,.felt-flash') && getComputedStyle(n).visibility !== 'hidden';
    });
    if (!above.length) return null;
    var n = above[0];
    return (n.id ? '#' + n.id : (n.className || n.tagName).toString().split(' ')[0]);
  }
  var lastSeen = {};
  setInterval(function () {
    var els = document.querySelectorAll(FLY);
    for (var i = 0; i < els.length; i++) {
      var c = clippedBy(els[i]), v = coveredBy(els[i]);
      var name = els[i].className.toString().split(' ')[0] + ':' + (els[i].textContent || '').trim().slice(0, 3);
      if (c && lastSeen['c' + name + c] !== 1) { lastSeen['c' + name + c] = 1; RB.clip.push([Date.now(), name, c]); }
      if (v && lastSeen['v' + name + v] !== 1) { lastSeen['v' + name + v] = 1; RB.cover.push([Date.now(), name, v]); }
    }
  }, 50);

  // Socket events with times, to explain long blocks.
  RB.sev = []; RB.why = [];
  (function hookSock() {
    var G = window.Game;
    if (!G || !G.socket || !G.socket.onAny) return setTimeout(hookSock, 50);
    G.socket.onAny(function (name, d) {
      RB.sev.push([Math.round(performance.now()), name + (d && d.seat != null ? ':' + d.seat : '') + (d && d.is_chkobba ? ':chk' : '')]);
      if (RB.sev.length > 60) RB.sev.shift();
    });
  })();
  var trail = [];
  function flagsNow() {
    var e = window._gameEngine || {}, f = [];
    Object.keys(e).forEach(function (k) { if (/^is|should/.test(k)) { try { if (e[k]()) f.push(k); } catch (x) {} } });
    if (document.querySelector('.opp-reveal-card')) f.push('reveal');
    var n = document.querySelectorAll('.card-in-flight').length; if (n) f.push('fly' + n);
    if (document.querySelector('.fx-chkobba')) f.push('banner');
    return f.join(',');
  }
  // Input blocked: the state says it is my turn, but no hand card can be tapped.
  var since = 0, lastTick = 0;
  setInterval(function () {
    var e = window._gameEngine, s = e && e.getState && e.getState();
    var mine = !!(s && s.human_is_current && !s.round_over && !s.match_over && !s.awaiting_cut_choice &&
                  !s.has_pending_bot && (s.human_hand || []).length && !document.hidden);
    var can = document.querySelectorAll('#hand-cards .hand-card.selectable').length > 0;
    var blocked = mine && !can && !(document.getElementById('session-moved') || {}).classList?.contains('show');
    var t = performance.now();
    // A frozen or hidden page stops this timer: a gap means the time was not
    // spent waiting on an animation, so that block is not counted.
    if (lastTick && t - lastTick > 400) { since = 0; trail = []; }
    lastTick = t;
    if (blocked) {
      if (!since) { since = t; trail = []; }
      var fl = flagsNow();
      if (!trail.length || trail[trail.length - 1][1] !== fl) trail.push([Math.round(t - since), fl]);
    }
    else if (since) {
      var d = t - since, start = since; since = 0;
      RB.block.push(Math.round(d)); if (d > RB.blockMax) RB.blockMax = Math.round(d);
      if (d > 1500) RB.why.push({ ms: Math.round(d), flags: trail.slice(0, 12),
        events: RB.sev.filter(function (x) { return x[0] > start - 2500 && x[0] < t; }).map(function (x) { return [x[0] - Math.round(start), x[1]]; }) });
    }
  }, 40);

  // Keyframes of moving cards (to check reduced motion uses fades only).
  var orig = Element.prototype.animate;
  Element.prototype.animate = function (k, o) {
    try {
      if (this.classList && (this.classList.contains('card-in-flight') || this.matches('.card,.card-back'))) {
        var tf = Array.isArray(k) ? k.map(function (f) { return f.transform || ''; }) : [].concat((k || {}).transform || []);
        var moved = new Set(tf.filter(Boolean)).size > 1;
        var op = Array.isArray(k) ? k.some(function (f) { return f.opacity != null; }) : (k && k.opacity != null);
        RB.kf.push([moved ? 1 : 0, op ? 1 : 0]);
      }
    } catch (e) {}
    return orig.apply(this, arguments);
  };
})();
