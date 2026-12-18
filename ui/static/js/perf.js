/* The performance overlay (window.ChkPerf): hidden, for finding out why the game
   feels slow on a real phone. Off for everyone, costs nothing then (this file
   returns at once).

   Turn on: open any page with ?perf=1, or tap the version line in Settings
   five times. Turn off: "Off" on the overlay, or ?perf=0.

   Shows, live: FPS, frames dropped, the longest frame, long tasks (over 50 ms:
   not reported by Safari, so frame gaps over 50 ms count as well), JS heap
   (Chrome only), the time from a tap to the server's answer, and for every
   card animation its real duration against the intended one, whether it was
   late, shortened or skipped, and the frames dropped while it ran.

   "Send report" stores a summary on the server (Admin → Performance): numbers
   and the kind of device only, no name, id or address.

   Animations are measured by wrapping Element.animate (the game's card
   motion is all Web Animations), so nothing in the game has to know. */
(function (root) {
  'use strict';

  var KEY = 'chk_perf';
  var doc = root.document;
  var search = typeof root.CHK_PERF_SEARCH === 'string' ? root.CHK_PERF_SEARCH : (root.location ? root.location.search : '');   // CHK_PERF_SEARCH: tests only
  var stored = null;
  try { stored = root.localStorage.getItem(KEY); } catch (e) {}
  if (/[?&]perf=0(&|$)/.test(search)) { try { root.localStorage.removeItem(KEY); } catch (e) {} stored = null; }
  var ON = /[?&]perf=1(&|$)/.test(search) || stored === '1';
  if (/[?&]perf=1(&|$)/.test(search)) { try { root.localStorage.setItem(KEY, '1'); } catch (e) {} }

  // Called by the game whether or not the overlay is on.
  var noop = function () {};
  var P = root.ChkPerf = { on: ON, sent: noop, answered: noop, note: noop };

  /* Five taps on the version line in Settings turn it on. */
  function wireTaps() {
    var el = doc.getElementById('app-version');
    if (!el) return;
    var n = 0, t0 = 0;
    el.addEventListener('click', function () {
      var now = Date.now();
      if (now - t0 > 3000) n = 0;
      t0 = now; n++;
      if (n >= 5) {
        n = 0;
        try { root.localStorage.setItem(KEY, ON ? '0' : '1'); if (ON) root.localStorage.removeItem(KEY); } catch (e) {}
        root.location.reload();
      }
    });
  }
  if (doc.readyState === 'loading') doc.addEventListener('DOMContentLoaded', wireTaps); else wireTaps();
  if (!ON) return;

  /* ── Measuring ─────────────────────────────────────────────────────── */
  var FRAME = 1000 / 60;
  var T0 = root.performance.now();
  var frames = [];                 // [time, delta] of the last 600 frames
  var total = { frames: 0, dropped: 0, worst: 0, long: 0, longWorst: 0, longSum: 0 };
  var win = { t: T0, n: 0, fps: 0 };
  var last = 0;
  var anims = [];                  // finished or cancelled animations, newest last
  var live = 0;
  var taps = [];                   // tap → answer, ms
  var lastTap = 0;
  var notes = [];

  function tick(now) {
    if (doc.hidden) { last = 0; root.requestAnimationFrame(tick); return; }
    if (last) {
      var d = now - last;
      total.frames++;
      if (d > total.worst) total.worst = d;
      var missed = Math.max(0, Math.round(d / FRAME) - 1);
      total.dropped += missed;
      if (d > 50) { total.long += 0; }      // gaps over 50 ms are counted below when no longtask API
      frames.push([now, d]);
      if (frames.length > 600) frames.shift();
    }
    last = now;
    win.n++;
    if (now - win.t >= 1000) { win.fps = Math.round(win.n * 1000 / (now - win.t)); win.n = 0; win.t = now; }
    root.requestAnimationFrame(tick);
  }
  root.requestAnimationFrame(tick);
  doc.addEventListener('visibilitychange', function () { last = 0; });

  var hasLongTask = false;
  try {
    var po = new root.PerformanceObserver(function (list) {
      list.getEntries().forEach(function (e) {
        total.long++; total.longSum += e.duration;
        if (e.duration > total.longWorst) total.longWorst = e.duration;
      });
    });
    po.observe({ entryTypes: ['longtask'] });
    hasLongTask = true;
  } catch (e) {}

  function framesBetween(a, b) {
    var dropped = 0, worst = 0;
    for (var i = frames.length - 1; i >= 0; i--) {
      var f = frames[i];
      if (f[0] < a) break;
      if (f[0] > b) continue;
      dropped += Math.max(0, Math.round(f[1] / FRAME) - 1);
      if (f[1] > worst) worst = f[1];
    }
    return { dropped: dropped, worst: worst };
  }

  /* ── Animations: real against intended ─────────────────────────────── */
  function nameOf(el) {
    if (!el || !el.className || typeof el.className !== 'string') return (el && el.tagName || '?').toLowerCase();
    var c = el.className.split(/\s+/);
    var known = ['card-in-flight', 'opp-reveal-card', 'hand-card', 'table-card', 'fx-banner', 'fx-chkobba',
                 'chk-particle', 'turn-ring', 'felt', 'deck-stack', 'cap-pile', 'card-back', 'conn-banner'];
    for (var i = 0; i < known.length; i++) if (c.indexOf(known[i]) >= 0) return known[i];
    return c[0] || el.tagName.toLowerCase();
  }
  var orig = root.Element && root.Element.prototype.animate;
  if (orig) {
    root.Element.prototype.animate = function (frames_, opts) {
      var a = orig.apply(this, arguments);
      try { track(a, this, opts); } catch (e) {}
      return a;
    };
  }
  function track(a, el, opts) {
    var dur = typeof opts === 'number' ? opts : (opts && opts.duration) || 0;
    var delay = (opts && opts.delay) || 0;
    var iters = (opts && opts.iterations) || 1;
    if (!isFinite(dur) || iters === Infinity || !isFinite(iters)) return;   // decorative loops are not card motion
    var made = root.performance.now();
    var rec = { name: nameOf(el), intended: dur * iters, delay: delay, made: made, started: 0, ended: 0, status: '' };
    live++;
    a.ready.then(function () { rec.started = root.performance.now(); }, noop);
    function end(status) {
      if (rec.status) return;
      live = Math.max(0, live - 1);
      rec.ended = root.performance.now();
      rec.status = status;
      var begin = rec.started || rec.ended;
      rec.real = Math.max(0, rec.ended - begin);
      // Started late: the real start against the intended one (made + delay).
      rec.late = rec.started ? Math.max(0, rec.started - (made + delay)) : 0;
      var f = framesBetween(begin, rec.ended);
      rec.dropped = f.dropped; rec.worst = f.worst;
      if (status === 'cancelled') rec.status = !rec.started || rec.real < rec.intended * 0.5 ? 'skipped' : 'shortened';
      else if (rec.real < rec.intended * 0.85 && rec.intended > 60) rec.status = 'shortened';
      anims.push(rec);
      if (anims.length > 400) anims.shift();
    }
    a.finished.then(function () { end('finished'); }, function () { end('cancelled'); });
  }

  /* ── The game's hooks ──────────────────────────────────────────────── */
  P.sent = function () { lastTap = root.performance.now(); };
  P.answered = function () {
    if (!lastTap) return;
    taps.push(Math.round(root.performance.now() - lastTap));
    lastTap = 0;
    if (taps.length > 100) taps.shift();
  };
  P.note = function (text) { notes.push(Math.round(root.performance.now() - T0) + ' ' + String(text).slice(0, 60)); if (notes.length > 30) notes.shift(); };

  /* ── Summary ───────────────────────────────────────────────────────── */
  function median(list) {
    var v = list.filter(function (x) { return typeof x === 'number'; }).sort(function (a, b) { return a - b; });
    if (!v.length) return null;
    var m = v.length >> 1;
    return v.length % 2 ? v[m] : (v[m - 1] + v[m]) / 2;
  }
  function round(x, n) { var k = Math.pow(10, n || 0); return x == null ? null : Math.round(x * k) / k; }

  function lowPowerHint() {
    // iPhone Low Power Mode caps the page at about 30 fps: a steady 30-36 ms cadence.
    var d = frames.slice(-120).map(function (f) { return f[1]; });
    if (d.length < 60) return false;
    var m = median(d);
    d.sort(function (a, b) { return a - b; });
    return m >= 30 && m <= 37 && d[Math.floor(d.length * 0.1)] >= 27;
  }
  function envInfo() {
    var ua = root.navigator.userAgent || '', os = 'other', br = 'other';
    var m;
    if ((m = /iPhone OS (\d+)/.exec(ua))) os = 'iOS ' + m[1];
    else if ((m = /iPad.*OS (\d+)/.exec(ua))) os = 'iPadOS ' + m[1];
    else if ((m = /Android (\d+)/.exec(ua))) os = 'Android ' + m[1];
    else if (/Windows/.test(ua)) os = 'Windows';
    else if (/Mac OS X/.test(ua)) os = 'macOS';
    else if (/Linux/.test(ua)) os = 'Linux';
    if (/CriOS|Chrome\//.test(ua) && !/Edg/.test(ua)) br = 'Chrome';
    else if (/Edg/.test(ua)) br = 'Edge';
    else if (/Firefox|FxiOS/.test(ua)) br = 'Firefox';
    else if (/Safari/.test(ua)) br = 'Safari';
    var standalone = false, reduced = false;
    try { standalone = !!(root.matchMedia('(display-mode: standalone)').matches || root.navigator.standalone === true); } catch (e) {}
    try { reduced = root.matchMedia('(prefers-reduced-motion: reduce)').matches; } catch (e) {}
    var conn = root.navigator.connection || {};
    return { os: os, browser: br, standalone: standalone, reduced_motion: reduced,
             screen: root.screen.width + 'x' + root.screen.height, dpr: round(root.devicePixelRatio || 1, 2),
             cores: root.navigator.hardwareConcurrency || null, memory_gb: root.navigator.deviceMemory || null,
             save_data: !!conn.saveData, low_power_hint: lowPowerHint(), long_task_api: hasLongTask };
  }
  function byKind() {
    var out = {};
    anims.forEach(function (r) {
      var k = out[r.name] || (out[r.name] = { n: 0, ratio: [], late: 0, skipped: 0, shortened: 0, dropped: 0 });
      k.n++;
      if (r.intended > 0) k.ratio.push(r.real / r.intended);
      if (r.late > 50) k.late++;
      if (r.status === 'skipped') k.skipped++;
      if (r.status === 'shortened') k.shortened++;
      k.dropped += r.dropped || 0;
    });
    var res = {};
    Object.keys(out).slice(0, 30).forEach(function (n) {
      var k = out[n];
      res[n] = { n: k.n, real_over_intended: round(median(k.ratio), 2), late: k.late, skipped: k.skipped,
                 shortened: k.shortened, dropped: k.dropped };
    });
    return res;
  }
  function summary() {
    var secs = (root.performance.now() - T0) / 1000;
    var fr = frames.map(function (f) { return f[1]; });
    var heap = root.performance && root.performance.memory ? Math.round(root.performance.memory.usedJSHeapSize / 1048576) : null;
    // Gaps over 50 ms stand in for long tasks where the browser has no longtask API.
    var gaps = fr.filter(function (d) { return d > 50; }).length;
    return {
      page: root.location.pathname.replace(/\/play\/[^/]+/, '/play/x').replace(/\/t\/[^/]+/, '/t/x').slice(0, 40),
      session_s: Math.round(secs),
      fps_avg: secs > 1 ? round(total.frames / secs, 1) : null,
      fps_median: fr.length ? round(1000 / median(fr), 1) : null,
      frames: total.frames, dropped: total.dropped, worst_frame_ms: round(total.worst, 1),
      long_tasks: hasLongTask ? total.long : gaps, long_task_worst_ms: hasLongTask ? round(total.longWorst, 1) : round(total.worst, 1),
      heap_mb: heap, tap_to_answer_ms: round(median(taps), 0), tap_to_answer_worst_ms: taps.length ? Math.max.apply(null, taps) : null,
      animations: anims.length, anim_late: anims.filter(function (r) { return r.late > 50; }).length,
      anim_skipped: anims.filter(function (r) { return r.status === 'skipped'; }).length,
      anim_shortened: anims.filter(function (r) { return r.status === 'shortened'; }).length,
      by_kind: byKind(), env: envInfo()
    };
  }
  P.summary = summary;
  P.anims = function () { return anims.slice(); };

  /* ── The overlay ───────────────────────────────────────────────────── */
  function csrf() { var m = doc.querySelector('meta[name="csrf-token"]'); return m ? m.getAttribute('content') : ''; }
  function send(btn) {
    btn.disabled = true; btn.textContent = '…';
    root.fetch('/api/perf/report', { method: 'POST', credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ _csrf_token: csrf(), report: summary() }) })
      .then(function (r) { btn.textContent = r.ok ? 'Sent ✓' : 'Failed (' + r.status + ')'; })
      .catch(function () { btn.textContent = 'Failed'; })
      .then(function () { setTimeout(function () { btn.disabled = false; btn.textContent = 'Send report'; }, 2500); });
  }
  function mount() {
    var box = doc.createElement('div');
    box.id = 'chk-perf';
    box.setAttribute('translate', 'no');
    box.style.cssText = 'position:fixed;left:4px;bottom:4px;z-index:2147483000;max-width:min(96vw,330px);' +
      'background:rgba(0,0,0,.78);color:#9ff0b4;font:10px/1.35 ui-monospace,Menlo,Consolas,monospace;' +
      'padding:5px 7px;border-radius:6px;pointer-events:none;white-space:pre;direction:ltr;text-align:left;';
    var pre = doc.createElement('div');
    var row = doc.createElement('div');
    row.style.cssText = 'pointer-events:auto;margin-top:4px;display:flex;gap:6px;';
    function button(label, fn) {
      var b = doc.createElement('button');
      b.type = 'button'; b.textContent = label;
      b.style.cssText = 'font:10px ui-monospace,Menlo,Consolas,monospace;padding:3px 7px;border-radius:4px;border:1px solid #4a8;background:#123;color:#9ff0b4;';
      b.addEventListener('click', function (e) { e.stopPropagation(); fn(b); });
      row.appendChild(b); return b;
    }
    button('Send report', send);
    button('Reset', function () {
      total = { frames: 0, dropped: 0, worst: 0, long: 0, longWorst: 0, longSum: 0 };
      anims = []; taps = []; frames = []; T0 = root.performance.now();
    });
    button('Off', function () { try { root.localStorage.removeItem(KEY); } catch (e) {} root.location.search = search.replace(/[?&]perf=1/, '').replace(/^&/, '?'); });
    box.appendChild(pre); box.appendChild(row);
    doc.body.appendChild(box);
    setInterval(function () {
      if (doc.hidden) return;
      var s = summary(), a = anims.slice(-6).reverse();
      var lines = [
        'FPS ' + win.fps + '  avg ' + (s.fps_avg || '-') + '  dropped ' + s.dropped,
        'worst frame ' + round(total.worst, 0) + ' ms   long tasks ' + s.long_tasks + (hasLongTask ? '' : ' (gaps)') + ' worst ' + (s.long_task_worst_ms || 0) + ' ms',
        'heap ' + (s.heap_mb == null ? 'n/a' : s.heap_mb + ' MB') + '   tap→answer ' + (s.tap_to_answer_ms == null ? '-' : s.tap_to_answer_ms + ' ms') +
          '   live anims ' + live,
        'anims ' + s.animations + '  late ' + s.anim_late + '  shortened ' + s.anim_shortened + '  skipped ' + s.anim_skipped + (s.env.low_power_hint ? '   LOW POWER?' : '')
      ];
      a.forEach(function (r) {
        lines.push((r.name + '            ').slice(0, 15) + Math.round(r.real) + '/' + Math.round(r.intended) + 'ms ' + r.status +
          (r.late > 50 ? ' late' + Math.round(r.late) : '') + (r.dropped ? ' drop' + r.dropped : ''));
      });
      pre.textContent = lines.join('\n');
    }, 500);
  }
  if (doc.body) mount(); else doc.addEventListener('DOMContentLoaded', mount);
})(window);
