/* The installable app (REPORT.md "PWA").
 *
 * - Registers the service worker (/sw.js, ui/templates/pwa/sw.js).
 * - Updates (part 3): a deploy gives /sw.js a new version; the browser
 *   installs it and it waits. "New version available – Update" shows only
 *   between games (any page but a game table, or a table whose results are
 *   on screen); tapping it activates the new worker and reloads. Ignored,
 *   the new version takes over on the next cold start (the browser does that
 *   when no page uses the old worker any more).
 *
 * ChkPwa.betweenGames(doc) is pure enough to unit-test (tests/test_pwa.py).
 */
(function () {
  'use strict';
  var Pwa = window.ChkPwa = window.ChkPwa || {};
  var tr = function (k) { return window.t ? window.t(k) : k; };

  Pwa.standalone = function () {
    return (window.matchMedia && window.matchMedia('(display-mode: standalone)').matches) ||
      window.navigator.standalone === true;
  };

  function shown(el) {
    if (!el || el.hidden) return false;
    var cs = window.getComputedStyle(el);
    return cs.display !== 'none' && cs.visibility !== 'hidden' && el.getClientRects().length > 0;
  }

  /* Results overlays of every table (1v1, vs the computer, 2v2). */
  Pwa.RESULTS = ['match-over-modal', 'team-match-over'];

  /** True on the home screen, profile, lobby… and on a table once its results show. */
  Pwa.betweenGames = function (doc) {
    doc = doc || document;
    var body = doc.body;
    if (!body) return false;
    if (!body.classList.contains('session-game')) return true;
    for (var i = 0; i < Pwa.RESULTS.length; i++) {
      if (shown(doc.getElementById(Pwa.RESULTS[i]))) return true;
    }
    return false;
  };

  // ── Updates ─────────────────────────────────────────────────────────────
  var waiting = null, applying = false, dismissed = false, bar = null, timer = null;

  function buildBar() {
    if (bar) { if (!document.body.contains(bar)) document.body.appendChild(bar); return bar; }
    bar = document.createElement('div');
    bar.className = 'pwa-bar';
    bar.id = 'pwa-update';
    bar.setAttribute('role', 'status');
    bar.hidden = true;
    var text = document.createElement('span');
    text.className = 'pwa-bar-text';
    text.textContent = tr('pwa.update.text');
    var go = document.createElement('button');
    go.type = 'button'; go.className = 'pwa-bar-go';
    go.textContent = tr('pwa.update.button');
    go.addEventListener('click', Pwa.applyUpdate);
    var x = document.createElement('button');
    x.type = 'button'; x.className = 'pwa-bar-x';
    x.setAttribute('aria-label', tr('pwa.update.later'));
    x.textContent = '×';
    x.addEventListener('click', function () { dismissed = true; refresh(); });
    bar.appendChild(text); bar.appendChild(go); bar.appendChild(x);
    document.body.appendChild(bar);
    return bar;
  }

  function refresh() {
    var show = !!waiting && !dismissed && !applying && Pwa.betweenGames();
    if (show) buildBar().hidden = false;
    else if (bar) bar.hidden = true;
  }

  Pwa.updateReady = function (worker) {
    waiting = worker;
    refresh();
    // A game can end while the page stays open: look again now and then.
    if (!timer) timer = setInterval(refresh, 1500);
  };

  Pwa.pendingUpdate = function () { return !!waiting; };

  Pwa.applyUpdate = function () {
    if (!waiting || applying) return;
    if (!Pwa.betweenGames()) { refresh(); return; }
    applying = true;
    if (bar) bar.querySelector('.pwa-bar-go').disabled = true;
    waiting.postMessage({ type: 'SKIP_WAITING' });
    // controllerchange reloads; if it never comes (old browser), reload anyway.
    setTimeout(function () { location.reload(); }, 4000);
  };

  function watch(reg) {
    if (reg.waiting && navigator.serviceWorker.controller) Pwa.updateReady(reg.waiting);
    reg.addEventListener('updatefound', function () {
      var w = reg.installing;
      if (!w) return;
      w.addEventListener('statechange', function () {
        // installed + a page already controlled = an update (not the first install)
        if (w.state === 'installed' && navigator.serviceWorker.controller) Pwa.updateReady(w);
      });
    });
    // An app left open for days: look for a new version when it comes back.
    var last = Date.now();
    document.addEventListener('visibilitychange', function () {
      if (document.hidden || Date.now() - last < 10 * 60 * 1000) return;
      last = Date.now();
      reg.update().catch(function () {});
    });
  }

  function register() {
    if (!('serviceWorker' in navigator)) return;
    navigator.serviceWorker.addEventListener('controllerchange', function () {
      if (applying) location.reload();
    });
    navigator.serviceWorker.register('/sw.js', { scope: '/' }).then(function (reg) {
      Pwa.registration = reg;
      watch(reg);
      if (Pwa.onRegistered) Pwa.onRegistered(reg);
    }).catch(function () { /* no worker: the site works as before */ });
  }

  if (document.readyState === 'complete') register();
  else window.addEventListener('load', register);
})();
