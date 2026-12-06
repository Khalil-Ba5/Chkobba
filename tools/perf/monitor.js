// Injected before any page script (Page.addScriptToEvaluateOnNewDocument).
(function () {
  if (window.__pm) return;
  var PM = window.__pm = { f: [], a: [], lt: [], loaf: [], ev: [], layout: [] };
  function now() { return performance.now(); }
  function mark(name) { PM.ev.push([now(), name]); }
  PM.mark = mark;
  try {
    new PerformanceObserver(function (l) {
      l.getEntries().forEach(function (e) { PM.lt.push([e.startTime, e.duration]); });
    }).observe({ type: 'longtask', buffered: true });
  } catch (e) {}
  try {
    new PerformanceObserver(function (l) {
      l.getEntries().forEach(function (e) {
        var scripts = (e.scripts || []).slice(0, 3).map(function (s) {
          return (s.sourceFunctionName || '') + '@' + (s.sourceURL || '').split('/').pop() + ':' + Math.round(s.duration);
        });
        PM.loaf.push([e.startTime, e.duration, e.blockingDuration || 0, scripts.join(' ')]);
      });
    }).observe({ type: 'long-animation-frame', buffered: true });
  } catch (e) {}
  // Finite animations now running, counted from events (no per-frame
  // document.getAnimations(), which forces a style update every frame).
  var active = new Map(), nextId = 0, tid = new WeakMap();
  function idOf(el) { var v = tid.get(el); if (!v) { v = ++nextId; tid.set(el, v); } return v; }
  var origAnimate = Element.prototype.animate;
  Element.prototype.animate = function (k, o) {
    var an = origAnimate.apply(this, arguments);
    try {
      var it = (o && typeof o === 'object') ? o.iterations : 1;
      if (it !== Infinity) {
        var dur = (typeof o === 'number' ? o : ((o && o.duration) || 0)) + ((o && o.delay) || 0);
        var key = 'w' + (++nextId);
        active.set(key, now() + dur + 150);
        var done = function () { active.delete(key); };
        an.finished.then(done, done);
      }
    } catch (e) {}
    return an;
  };
  function onStart(e) {
    var t = e.target; if (!t || !t.nodeType) return;
    if (e.type === 'animationstart') {
      try { if (/infinite/.test(getComputedStyle(t, e.pseudoElement || null).animationIterationCount)) return; } catch (x) {}
    }
    active.set(idOf(t) + (e.pseudoElement || '') + '|' + (e.animationName || e.propertyName), now() + 3000);
  }
  function onEnd(e) {
    var t = e.target; if (!t || !t.nodeType) return;
    active.delete(idOf(t) + (e.pseudoElement || '') + '|' + (e.animationName || e.propertyName));
  }
  ['animationstart', 'transitionrun'].forEach(function (n) { document.addEventListener(n, onStart, true); });
  ['animationend', 'animationcancel', 'transitionend', 'transitioncancel'].forEach(function (n) { document.addEventListener(n, onEnd, true); });
  function running() {
    var t = now(), n = 0;
    active.forEach(function (exp, k) { if (exp < t) active.delete(k); else n++; });
    return n;
  }
  function loop(t) { PM.f.push(t); PM.a.push(running()); requestAnimationFrame(loop); }
  requestAnimationFrame(loop);

  var WRAP = ['animateDeal', 'animateOpeningDeal', 'dealItems', 'flyToPile', 'scatterAndFlip',
              'chkobbaAnimation', 'animateRoundEndSweep', 'flyFromDeckToEl', 'drawCards'];
  function wrap(A) {
    WRAP.forEach(function (k) {
      var f = A[k];
      if (typeof f !== 'function' || f.__w) return;
      var g = function () {
        var tag = k;
        if (k === 'flyToPile') {
          try {
            var els = arguments[0] || [];
            for (var i = 0; i < els.length; i++) if (A.cardStrOnEl(els[i]) === '7♦') tag = 'flyToPile:7aya';
          } catch (e) {}
        }
        mark(tag);
        return f.apply(this, arguments);
      };
      g.__w = true;
      A[k] = g;
    });
  }
  var _ca;
  Object.defineProperty(window, 'ChkAnim', {
    configurable: true,
    get: function () { return _ca; },
    set: function (v) { if (v) wrap(v); _ca = v; }
  });
  function watch() {
    new MutationObserver(function (ms) {
      ms.forEach(function (m) {
        m.addedNodes.forEach(function (n) {
          if (n.nodeType !== 1 || !n.classList) return;
          if (n.classList.contains('opp-reveal-card')) mark('opp_reveal');
          if (n.classList.contains('fx-haya')) mark('7aya');
          if (n.classList.contains('fx-chkobba')) mark('chkobba_banner');
        });
      });
    }).observe(document.documentElement, { childList: true, subtree: true });
  }
  if (document.documentElement) watch(); else document.addEventListener('DOMContentLoaded', watch);
})();
