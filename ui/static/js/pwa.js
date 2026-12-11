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
 * - Install offer (part 4): "Install the app" on the home screen, profile
 *   and a won game's results (partials/pwa_install.html), by Chrome's own
 *   prompt, the iPhone guide, or "open in your browser" inside Facebook &co.
 * - Transfer code (part 5): the iPhone guide shows a one-time code; the
 *   home-screen app's first start as a new guest asks for it.
 *
 * ChkPwa.betweenGames / eligible / mode are unit-tested (tests/test_pwa.py).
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

  // ── Install offer (part 4) ──────────────────────────────────────────────
  // When: from the 2nd visit (a visit = a browser session), on the home
  // screen, the profile, or a won game's results; never on the first visit,
  // never in a game, never while a save prompt is on screen. "Later": 14 days.
  // Never again once installed (standalone, or the browser said so).
  var KEY = 'chk_pwa', LATER_MS = 14 * 24 * 3600 * 1000;
  var deferred = null;
  Pwa.IN_APP = /messenger|Instagram|FBAN|FBAV|FB_IAB|FBIOS|FB4A|\[FB|WhatsApp/i;

  function load() {
    try { return JSON.parse(localStorage.getItem(KEY) || '{}') || {}; } catch (e) { return {}; }
  }
  function save(s) { try { localStorage.setItem(KEY, JSON.stringify(s)); } catch (e) {} }
  Pwa.state = load;
  Pwa.setState = function (patch) { var s = load(); for (var k in patch) s[k] = patch[k]; save(s); return s; };

  Pwa.platform = function (ua) {
    ua = ua || navigator.userAgent || '';
    if (/iPhone|iPad|iPod/i.test(ua) || (/Macintosh/.test(ua) && navigator.maxTouchPoints > 1)) return 'ios';
    if (/Android/i.test(ua)) return 'android';
    if (/Mobi/i.test(ua)) return 'other';
    return 'desktop';
  };

  function csrf() {
    var m = document.querySelector('meta[name="csrf-token"]');
    return m ? m.getAttribute('content') : '';
  }
  Pwa.track = function (event) {
    try {
      fetch('/api/pwa/event', { method: 'POST', credentials: 'same-origin', keepalive: true,
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ event: event, platform: Pwa.platform(), _csrf_token: csrf() }) }).catch(function () {});
    } catch (e) {}
  };

  /* A new visit (once per browser session): count it, and tell the
     dashboard whether it runs in the installed app. */
  function countVisit() {
    var fresh = false;
    try {
      if (!sessionStorage.getItem('chk_pwa_s')) { sessionStorage.setItem('chk_pwa_s', '1'); fresh = true; }
    } catch (e) {}
    if (!fresh) return;
    var s = load();
    s.visits = (s.visits || 0) + 1;
    if (Pwa.standalone()) {
      if (!s.installed) {
        s.installed = 1;
        // iPhone: Safari never says "installed"; the app's first start does.
        if (Pwa.platform() === 'ios') Pwa.track('installed');
      }
    }
    save(s);
    if (csrf()) Pwa.track(Pwa.standalone() ? 'session_standalone' : 'session_browser');
  }

  function savePromptOnScreen() {
    var els = document.querySelectorAll('.acct-prompt, #mo-save, #tmo-save, .acct-results');
    for (var i = 0; i < els.length; i++) if (shown(els[i])) return true;
    return false;
  }

  /** How this browser installs: 'native' (Chrome's prompt), 'ios' (the guide),
      'inapp' (open in the browser first) or '' (nothing to offer). */
  Pwa.mode = function (slot) {
    if (Pwa.standalone() || load().installed) return '';
    if (slot && slot.getAttribute('data-inapp')) return 'inapp';
    if (Pwa.IN_APP.test(navigator.userAgent || '')) return 'inapp';  // as services/account_prompts._IN_APP
    if (deferred) return 'native';
    if (Pwa.platform() === 'ios') return 'ios';
    return '';
  };

  /** Pure: may the offer show in this slot now? */
  Pwa.eligible = function (slot, now) {
    var s = load();
    now = now || Date.now();
    if (!slot || !Pwa.mode(slot)) return false;
    if ((s.visits || 0) < 2) return false;                          // never on the first visit
    if (s.later && now < s.later) return false;                     // "Later": 14 days
    var where = slot.getAttribute('data-where');
    if (where === 'results') {
      if (slot.getAttribute('data-win') !== '1') return false;      // results: only after a win
    } else if (!Pwa.betweenGames()) return false;
    if (savePromptOnScreen()) return false;                          // never next to a save prompt
    return true;
  };

  var SHARE_SVG = '<svg class="pwa-ico" viewBox="0 0 24 24" width="20" height="20" aria-hidden="true"><path d="M12 3v12M7.5 7.5 12 3l4.5 4.5" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/><path d="M8 10H6.5A1.5 1.5 0 0 0 5 11.5v8A1.5 1.5 0 0 0 6.5 21h11a1.5 1.5 0 0 0 1.5-1.5v-8a1.5 1.5 0 0 0-1.5-1.5H16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>';
  var ADD_SVG = '<svg class="pwa-ico" viewBox="0 0 24 24" width="20" height="20" aria-hidden="true"><rect x="4" y="4" width="16" height="16" rx="4" fill="none" stroke="currentColor" stroke-width="1.8"/><path d="M12 8.5v7M8.5 12h7" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>';
  var APP_SVG = '<svg class="pwa-ico" viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><rect x="6" y="2.5" width="12" height="19" rx="2.5" fill="none" stroke="currentColor" stroke-width="1.8"/><path d="M12 7v7.5M9 11.5l3 3 3-3" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>';

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }

  function later() {
    Pwa.setState({ later: Date.now() + LATER_MS });
    Pwa.track('prompt_dismissed');
    refreshInstall();
  }

  function openInBrowser() {
    var url = location.origin + location.pathname, ua = navigator.userAgent || '';
    if (/Android/i.test(ua)) {
      location.href = 'intent://' + url.replace(/^https?:\/\//, '') + '#Intent;scheme=' +
        location.protocol.replace(':', '') + ';action=android.intent.action.VIEW;end';
    } else if (/iPhone|iPad|iPod/i.test(ua)) {
      location.href = 'x-safari-' + url;
    } else {
      window.open(url, '_blank', 'noopener');
    }
  }
  function copyLink(b) {
    var url = location.origin + '/', done = function () { b.textContent = tr('account.inapp.copied'); };
    if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(url).then(done, function () { window.prompt('', url); });
    else window.prompt('', url);
  }

  function fill(slot, mode) {
    if (slot.getAttribute('data-mode') === mode) return;
    slot.setAttribute('data-mode', mode);
    slot.innerHTML = '';
    if (mode === 'inapp') {
      var p = el('p', 'pwa-install-note', tr('pwa.install.inapp'));
      var row = el('div', 'pwa-install-row');
      var open = el('button', 'pwa-install-btn', tr('account.inapp.open'));
      open.type = 'button'; open.addEventListener('click', openInBrowser);
      var copy = el('button', 'pwa-install-ghost', tr('account.inapp.copy'));
      copy.type = 'button'; copy.addEventListener('click', function () { copyLink(copy); });
      row.appendChild(open); row.appendChild(copy);
      slot.appendChild(p); slot.appendChild(row);
    } else {
      var go = el('button', 'pwa-install-btn');
      go.type = 'button';
      go.innerHTML = APP_SVG;
      go.appendChild(el('span', '', tr('pwa.install.button')));
      go.addEventListener('click', install);
      var lead = el('p', 'pwa-install-note', tr('pwa.install.lead'));
      var r = el('div', 'pwa-install-row');
      r.appendChild(go);
      slot.appendChild(lead); slot.appendChild(r);
    }
    var x = el('button', 'pwa-install-later', tr('pwa.install.later'));
    x.type = 'button'; x.addEventListener('click', later);
    slot.querySelector('.pwa-install-row').appendChild(x);
  }

  var counted = {};
  function refreshInstall() {
    var slots = document.querySelectorAll('.pwa-install');
    for (var i = 0; i < slots.length; i++) {
      var slot = slots[i], ok = Pwa.eligible(slot);
      if (ok) fill(slot, Pwa.mode(slot));
      slot.hidden = !ok;
      if (ok && !counted.shown) {
        counted.shown = 1;
        try {
          if (!sessionStorage.getItem('chk_pwa_shown')) { sessionStorage.setItem('chk_pwa_shown', '1'); Pwa.track('prompt_shown'); }
        } catch (e) { Pwa.track('prompt_shown'); }
      }
    }
  }
  Pwa.refreshInstall = refreshInstall;

  function install() {
    var mode = Pwa.mode(document.querySelector('.pwa-install:not([hidden])'));
    if (mode === 'native' && deferred) {
      var d = deferred;
      try { d.prompt(); } catch (e) { return; }      // keep the offer; the next tap tries again
      deferred = null;
      (d.userChoice || Promise.resolve({})).then(function (c) {
        if (c && c.outcome === 'accepted') { Pwa.setState({ installed: 1 }); }
        else { Pwa.setState({ later: Date.now() + LATER_MS }); Pwa.track('prompt_dismissed'); }
        refreshInstall();
      });
    } else if (mode === 'ios') {
      Pwa.openIosGuide();
    }
  }
  Pwa.install = install;

  /* iPhone: Share → Add to Home Screen → Add, then the transfer code (part 5). */
  Pwa.openIosGuide = function () {
    var old = document.getElementById('pwa-ios');
    if (old) old.remove();
    var wrap = el('div', 'pwa-sheet-wrap');
    wrap.id = 'pwa-ios';
    var sheet = el('div', 'pwa-sheet');
    sheet.setAttribute('role', 'dialog');
    sheet.setAttribute('aria-modal', 'true');
    sheet.setAttribute('aria-labelledby', 'pwa-ios-title');
    var h = el('h2', 'pwa-sheet-title', tr('pwa.ios.title'));
    h.id = 'pwa-ios-title';
    var ol = el('ol', 'pwa-steps');
    [['pwa.ios.step1_html', SHARE_SVG], ['pwa.ios.step2_html', ADD_SVG], ['pwa.ios.step3_html', '']].forEach(function (s) {
      var li = el('li'), span = el('span', 'pwa-step-text');
      span.innerHTML = window.t ? window.t(s[0], { icon: s[1] }) : s[0];
      li.appendChild(span);
      ol.appendChild(li);
    });
    sheet.appendChild(h);
    sheet.appendChild(ol);
    var extra = el('div', 'pwa-sheet-extra');
    sheet.appendChild(extra);
    var ok = el('button', 'pwa-install-btn pwa-sheet-ok', tr('pwa.ios.done'));
    ok.type = 'button';
    sheet.appendChild(ok);
    wrap.appendChild(sheet);
    var close = function () { wrap.remove(); };
    ok.addEventListener('click', close);
    wrap.addEventListener('click', function (e) { if (e.target === wrap) close(); });
    document.addEventListener('keydown', function esc(e) {
      if (e.key === 'Escape') { close(); document.removeEventListener('keydown', esc); }
    });
    document.body.appendChild(wrap);
    ok.focus({ preventScroll: true });
    if (Pwa.onIosGuide) Pwa.onIosGuide(extra);
    return wrap;
  };

  window.addEventListener('beforeinstallprompt', function (e) {
    e.preventDefault();            // our button, at our moment
    deferred = e;
    refreshInstall();
  });
  window.addEventListener('appinstalled', function () {
    Pwa.setState({ installed: 1 });
    Pwa.track('installed');
    deferred = null;
    refreshInstall();
  });

  // ── Transfer code (part 5): Safari → the iPhone home-screen app ─────────
  // The home-screen app on iPhone starts with its own cookies: a new guest.
  // The iPhone guide makes a one-time code (6 digits, 15 minutes); the app's
  // first start (start_url ?source=pwa, a guest with no game yet) asks for it.
  function postJson(url, body) {
    body = body || {};
    body._csrf_token = csrf();
    return fetch(url, { method: 'POST', credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
      .then(function (r) { return r.json().catch(function () { return {}; }); });
  }
  function errText(code) { return window.ChkI18n ? ChkI18n.err(code) : code; }
  function mmss(s) { s = Math.max(0, Math.floor(s)); return Math.floor(s / 60) + ':' + ('0' + (s % 60)).slice(-2); }

  Pwa.showTransferCode = function (box) {
    box.innerHTML = '';
    var h = el('h3', 'pwa-transfer-title', tr('pwa.transfer.title'));
    var p = el('p', 'pwa-transfer-lead', tr('pwa.transfer.lead'));
    var code = el('output', 'pwa-code');
    code.setAttribute('dir', 'ltr');
    code.setAttribute('aria-live', 'polite');
    code.textContent = '······';
    var left = el('p', 'pwa-transfer-left');
    var renew = el('button', 'pwa-install-ghost pwa-transfer-renew', tr('pwa.transfer.renew'));
    renew.type = 'button'; renew.hidden = true;
    box.appendChild(h); box.appendChild(p); box.appendChild(code); box.appendChild(left); box.appendChild(renew);
    if ((window.CHK_PWA || {}).saved) box.appendChild(el('p', 'pwa-transfer-note', tr('pwa.transfer.saved_note')));
    var timer = null;
    function get() {
      renew.hidden = true;
      postJson('/api/pwa/transfer').then(function (d) {
        if (!d || !d.code) { left.textContent = errText(d && d.error); renew.hidden = false; return; }
        code.textContent = d.code.slice(0, 3) + ' ' + d.code.slice(3);
        code.classList.remove('is-expired');
        var end = Date.now() + d.expires_in * 1000;
        clearInterval(timer);
        var tick = function () {
          var s = (end - Date.now()) / 1000;
          if (s <= 0) {
            clearInterval(timer);
            code.classList.add('is-expired');
            left.textContent = tr('pwa.transfer.expired');
            renew.hidden = false;
            return;
          }
          left.textContent = window.t ? window.t('pwa.transfer.expires', { time: mmss(s) }) : mmss(s);
        };
        tick();
        timer = setInterval(tick, 1000);
      }, function () { left.textContent = errText('network'); renew.hidden = false; });
    }
    renew.addEventListener('click', get);
    get();
  };

  /* The installed iPhone app, first start as a new guest: "Already played in Safari?" */
  Pwa.askTransferCode = function () {
    var wrap = el('div', 'pwa-sheet-wrap');
    wrap.id = 'pwa-transfer-ask';
    var sheet = el('form', 'pwa-sheet');
    sheet.setAttribute('role', 'dialog');
    sheet.setAttribute('aria-modal', 'true');
    sheet.setAttribute('aria-labelledby', 'pwa-ask-title');
    sheet.noValidate = true;
    var h = el('h2', 'pwa-sheet-title', tr('pwa.transfer.ask_title'));
    h.id = 'pwa-ask-title';
    var p = el('p', 'pwa-transfer-lead', tr('pwa.transfer.ask_lead'));
    var label = el('label', 'pwa-code-label', tr('pwa.transfer.input_label'));
    label.setAttribute('for', 'pwa-code-input');
    var input = el('input', 'pwa-code-input');
    input.id = 'pwa-code-input';
    input.type = 'text'; input.inputMode = 'numeric'; input.autocomplete = 'one-time-code';
    input.maxLength = 7; input.setAttribute('pattern', '[0-9 ]*'); input.setAttribute('dir', 'ltr');
    var msg = el('p', 'pwa-transfer-error');
    msg.setAttribute('role', 'alert');
    var go = el('button', 'pwa-install-btn pwa-sheet-ok', tr('pwa.transfer.submit'));
    go.type = 'submit';
    var skip = el('button', 'pwa-install-later pwa-transfer-skip', tr('pwa.transfer.skip'));
    skip.type = 'button';
    [h, p, label, input, msg, go, skip].forEach(function (x) { sheet.appendChild(x); });
    wrap.appendChild(sheet);
    function close() { Pwa.setState({ asked: 1 }); wrap.remove(); }
    skip.addEventListener('click', close);
    sheet.addEventListener('submit', function (e) {
      e.preventDefault();
      var v = input.value.replace(/\D/g, '');
      if (v.length !== 6) { msg.textContent = errText('transfer_wrong'); input.focus(); return; }
      go.disabled = true; msg.textContent = '';
      postJson('/api/pwa/transfer/use', { code: v }).then(function (d) {
        if (d && d.ok) { Pwa.setState({ asked: 1 }); location.href = d.redirect || '/'; return; }
        go.disabled = false;
        msg.textContent = errText(d && d.error);
      }, function () { go.disabled = false; msg.textContent = errText('network'); });
    });
    document.body.appendChild(wrap);
    input.focus({ preventScroll: true });
    return wrap;
  };

  Pwa.shouldAskTransfer = function () {
    var c = window.CHK_PWA || {};
    return !!c.fresh && Pwa.standalone() && Pwa.platform() === 'ios' && !load().asked;
  };
  Pwa.onIosGuide = function (extra) { Pwa.showTransferCode(extra); };

  function startInstall() {
    countVisit();
    if (Pwa.shouldAskTransfer()) Pwa.askTransferCode();
    refreshInstall();
    // The results' save card arrives a moment later; game state changes too.
    setInterval(refreshInstall, 1500);
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', startInstall);
  else startInstall();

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
