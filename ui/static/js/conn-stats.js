/* Connection summary for the admin "Connection health" panel
   (services/conn_health.py, POST /api/conn/summary).

   Every few minutes, and when the page is put away, the page sends one small
   summary: the median round trip to the server, how many times its socket
   reconnected, how many taps were refused while it was offline, whether it
   runs as the installed app or in a browser, and the transport in use.
   Nothing about the player: no id, no name.

   Also leaves Sentry breadcrumbs (fixed texts) for drops and reconnects, so
   an error report shows what the connection did just before.

   window.ChkConnStats = { attach(socket), tapBlocked(), median(list) } */
(function (root) {
  'use strict';

  var EVERY = 180000;          // one summary every 3 minutes
  var PING = 20000;            // one round trip measured every 20 s
  var rtts = [], reconnects = 0, taps = 0, lastSent = 0, sock = null;

  function median(list) {
    var v = (list || []).filter(function (x) { return typeof x === 'number' && x >= 0; })
      .sort(function (a, b) { return a - b; });
    if (!v.length) return null;
    var m = v.length >> 1;
    return v.length % 2 ? v[m] : Math.round((v[m - 1] + v[m]) / 2);
  }

  function standalone() {
    try {
      return !!(root.matchMedia && root.matchMedia('(display-mode: standalone)').matches) ||
        root.navigator.standalone === true;
    } catch (e) { return false; }
  }

  function crumb(message) {
    try { if (root.Sentry && root.Sentry.addBreadcrumb) root.Sentry.addBreadcrumb({ category: 'socket', message: message, level: 'info' }); } catch (e) {}
  }

  function csrf() {
    var m = document.querySelector('meta[name="csrf-token"]');
    return m ? m.getAttribute('content') : '';
  }

  function send(force) {
    var now = Date.now();
    if (!rtts.length && !reconnects && !taps) return;
    if (!force && now - lastSent < EVERY - 1000) return;
    if (force && now - lastSent < 30000) return;
    lastSent = now;
    var body = {
      rtt_ms: median(rtts), reconnects: reconnects, taps_blocked: taps, standalone: standalone(),
      transport: (sock && sock.io && sock.io.engine && sock.io.engine.transport && sock.io.engine.transport.name) || 'unknown',
      _csrf_token: csrf()
    };
    rtts = []; reconnects = 0; taps = 0;
    try {
      fetch('/api/conn/summary', { method: 'POST', credentials: 'same-origin', keepalive: true,
        headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }).catch(function () {});
    } catch (e) {}
  }

  function ping() {
    if (!sock || !sock.connected || document.hidden) return;
    var t0 = Date.now();
    sock.timeout(5000).emit('clock_sync', {}, function (err) {
      if (!err) { rtts.push(Date.now() - t0); if (rtts.length > 60) rtts.shift(); }
    });
  }

  function attach(socket) {
    if (!socket || socket.__chkStats) return;
    socket.__chkStats = true;
    sock = socket;
    var seen = false, lostAt = 0;
    socket.on('connect', function () {
      if (seen) {
        reconnects++;
        crumb('socket reconnected after ' + Math.round((Date.now() - lostAt) / 100) / 10 + ' s');
      }
      seen = true;
      setTimeout(ping, 1000);
    });
    socket.on('disconnect', function (reason) {
      lostAt = Date.now();
      crumb('socket disconnected: ' + String(reason || '').slice(0, 40));
    });
    setInterval(ping, PING);
    setInterval(function () { send(false); }, EVERY);
    root.addEventListener('pagehide', function () { send(true); });
    document.addEventListener('visibilitychange', function () { if (document.visibilityState === 'hidden') send(true); });
  }

  root.ChkConnStats = {
    attach: attach,
    tapBlocked: function () { taps++; },
    median: median,
    _state: function () { return { rtts: rtts.slice(), reconnects: reconnects, taps: taps }; }
  };
})(window);
