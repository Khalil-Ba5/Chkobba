/* The game socket's life: reconnecting fast, and saying what is going on.

   Used by js/socket-client.js (1v1 and the computer) and js/team-table.js (2v2).

   ChkConn.options()            socket.io options: exponential backoff with
                                jitter (0.5 s, 1 s, 2 s, 4 s, then 5 s, each
                                ±50 %); "polling" only once WebSocket failed here
   ChkConn.attach(socket, hooks)
       - reconnects at once (and checks a socket that looks open with a 1.5 s
         round trip) when the page comes back: pageshow from the back/forward
         cache, visible again, "online", a network change, "resume";
       - after two failed WebSocket attempts before any connection, uses
         HTTP long-polling for the rest of the visit (some networks block
         WebSocket; socket.io 4.7 does not fall back by itself);
       - "server_restart" (a deploy): shows "Mise à jour du serveur,
         reconnexion…" and comes back after a random 0.3-3 s, so 150 pages do
         not all arrive at the same moment;
       - shows the state: the dot and, when not connected, a slim banner
         with the tea loader and the real status (attempt n, no network,
         server update). Calm amber while it reconnects or the server
         updates; red only when the device is offline, or when reconnecting
         has failed for LONG_MS. The banner sits on the hint line under the
         score pills (.selection-hint: what it says means nothing while the
         link is down), never over the scores, the cards or the last moves.
       hooks.rejoin()   called on every (re)connect: the page asks for its full
                        state again (never trusts what it had).
       hooks.status(s)  optional, s in connected / reconnecting / restarting /
                        offline.
   ChkConn.setState(s)          the game itself is not reachable yet (handoff)
   ChkConn.blocked()            true while a tap cannot reach the server
   ChkConn.tapBlocked()         a tap was refused here: says so, counts it
   ChkConn.state                current status string */
(function (root) {
  'use strict';

  var KEY = 'chk_transport';
  var LONG_MS = 30000;           // reconnecting this long without success: red
  var api = { state: 'connecting', attempt: 0 };
  var downSince = 0, longTimer = null;

  function crumb(message) {
    try { if (root.Sentry && root.Sentry.addBreadcrumb) root.Sentry.addBreadcrumb({ category: 'socket', message: message, level: 'info' }); } catch (e) {}
  }

  function pollingOnly() {
    try { return root.sessionStorage.getItem(KEY) === 'polling'; } catch (e) { return false; }
  }

  api.options = function () {
    return {
      transports: pollingOnly() ? ['polling'] : ['websocket', 'polling'],
      reconnectionDelay: 500,          // first retry after 0.25-0.75 s
      reconnectionDelayMax: 5000,
      randomizationFactor: 0.5,        // jitter: ±50 % on every delay
      timeout: 8000
    };
  };

  function tr(key, params) { return root.t ? root.t(key, params) : key; }

  // Red: no network at all, or reconnecting has failed for a long time.
  function isRed(s) {
    return s === 'offline' || (s !== 'connected' && downSince > 0 && Date.now() - downSince >= LONG_MS);
  }

  function dotClass(s) {
    return s === 'connected' ? 'connected' : (isRed(s) ? 'disconnected' : 'reconnecting');
  }

  // On the hint line under the score pills when the page has one; else the
  // stylesheet's place under the top bar.
  function place(bar) {
    var slots = document.querySelectorAll('.selection-hint'), slot = null;
    for (var i = 0; i < slots.length; i++) {
      if (slots[i].getClientRects().length) { slot = slots[i]; break; }
    }
    if (!slot) { bar.style.top = ''; bar.classList.remove('conn-banner-slot'); return; }
    var r = slot.getBoundingClientRect(), y = r.top + r.height / 2;
    // The slim game header on phones sits right above the hint row: never over it.
    var hud = document.querySelector('.hud');
    if (hud) y = Math.max(y, hud.getBoundingClientRect().bottom + 3 + (bar.offsetHeight || 28) / 2);
    bar.style.top = Math.round(y) + 'px';
    bar.classList.add('conn-banner-slot');
  }

  function render(s) {
    if (s === 'connected') {
      downSince = 0;
      clearTimeout(longTimer); longTimer = null;
    } else if (!downSince) {
      downSince = Date.now();
      clearTimeout(longTimer);
      longTimer = setTimeout(function () { if (api.state !== 'connected') render(api.state); }, LONG_MS + 50);
    }
    var main = s === 'connected' ? tr('connection.connected')
      : s === 'restarting' ? tr('connection.restarting')
      : s === 'offline' ? tr('connection.offline')
      : tr('connection.reconnecting');
    var detail = s === 'restarting' ? tr('connection.detail_restart')
      : s === 'offline' ? tr('connection.detail_offline')
      : (api.attempt > 0 ? tr('connection.detail_attempt', { n: api.attempt }) : '');
    var dots = document.querySelectorAll('.conn-dot:not(.conn-dot-opp)');
    Array.prototype.forEach.call(dots, function (dot) {
      dot.className = dot.className.replace(/\b(connected|disconnected|reconnecting|connecting)\b/g, '').trim() + ' ' + dotClass(s);
      dot.setAttribute('aria-label', main);
      dot.title = main;
    });
    var label = document.getElementById('conn-status-text');
    if (label) label.textContent = main;
    document.body && document.body.classList.toggle('chk-offline', s !== 'connected');

    var bar = document.getElementById('conn-banner');
    if (!bar && s !== 'connected') {
      bar = document.createElement('div');
      bar.id = 'conn-banner';
      bar.className = 'conn-banner';
      bar.setAttribute('role', 'status');
      bar.setAttribute('aria-live', 'polite');
      var tea = document.getElementById('tea-tpl');
      if (tea && tea.content) bar.appendChild(tea.content.cloneNode(true));   // the loader
      var box = document.createElement('span');
      box.className = 'conn-banner-text';
      box.innerHTML = '<span class="conn-banner-main"></span><span class="conn-banner-sub"></span>';
      bar.appendChild(box);
      document.body.appendChild(bar);
    }
    if (bar) {
      var m = bar.querySelector('.conn-banner-main'), d = bar.querySelector('.conn-banner-sub');
      if (m) m.textContent = main;
      if (d) { d.textContent = detail; d.hidden = !detail; }
      var red = isRed(s);
      bar.classList.toggle('conn-banner-red', red);
      bar.classList.toggle('conn-banner-amber', !red);
      bar.classList.toggle('conn-banner-restart', s === 'restarting');
      if (s !== 'connected') place(bar);
      bar.classList.toggle('show', s !== 'connected');
    }
  }
  root.addEventListener('resize', function () {
    var bar = document.getElementById('conn-banner');
    if (bar && bar.classList.contains('show')) place(bar);
  });

  api.render = render;
  // The socket is up but the game is not ours yet (a deploy handoff): show
  // "Reconnexion…" and refuse taps until the page joined it again.
  api.setState = function (s) { api.state = s; render(s); };

  api.blocked = function () { return api.state !== 'connected'; };

  api.tapBlocked = function () {
    if (root.ChkConnStats) root.ChkConnStats.tapBlocked();
    crumb('tap refused while ' + api.state);
    var bar = document.getElementById('conn-banner');
    if (bar) { bar.classList.remove('conn-banner-nudge'); void bar.offsetWidth; bar.classList.add('conn-banner-nudge'); }
    if (root.Game && root.Game._note) root.Game._note(tr('connection.tap_blocked'));
    else if (root.ChkToast) root.ChkToast(tr('connection.tap_blocked'));
  };

  api.attach = function (socket, hooks) {
    hooks = hooks || {};
    var everConnected = false, wsFails = 0, restarting = false, restartTimer = null;
    var restartMin = 300, restartMax = 3000;

    function set(s) {
      api.state = s;
      render(s);
      if (hooks.status) { try { hooks.status(s); } catch (e) {} }
    }
    function lost() {
      return navigator.onLine === false ? 'offline' : (restarting ? 'restarting' : 'reconnecting');
    }

    socket.on('connect', function () {
      everConnected = true;
      wsFails = 0;
      api.attempt = 0;
      restarting = false;
      clearTimeout(restartTimer);
      set('connected');
      if (hooks.rejoin) hooks.rejoin();
    });

    socket.on('connect_error', function () {
      var opts = socket.io.opts || {};
      if (!everConnected && opts.transports && opts.transports[0] === 'websocket') {
        wsFails++;
        if (wsFails >= 2) {
          // WebSocket is blocked on this network: long-polling for this visit.
          opts.transports = ['polling'];
          try { root.sessionStorage.setItem(KEY, 'polling'); } catch (e) {}
          crumb('websocket failed twice: polling');
        }
      }
      if (api.state !== 'connected') set(lost());
    });

    socket.io.on('reconnect_attempt', function (n) { api.attempt = n; set(lost()); });

    socket.on('disconnect', function (reason) {
      if (reason === 'io client disconnect') return;        // we closed it on purpose (wake)
      set(lost());
      if (reason === 'io server disconnect' && restarting) {
        // socket.io does not retry after the server closed the socket itself.
        clearTimeout(restartTimer);
        restartTimer = setTimeout(function () { if (!socket.connected) socket.connect(); },
          restartMin + Math.random() * (restartMax - restartMin));
      }
    });

    socket.on('server_restart', function (d) {
      d = d || {};
      restarting = true;
      restartMin = d.retry_min_ms || 300;
      restartMax = d.retry_max_ms || 3000;
      crumb('server restarting');
      set('restarting');
    });

    // Come back now, not at the next retry; check an open socket is alive.
    var lastWake = 0;
    function wake(why) {
      if (hooks.paused && hooks.paused()) return;
      var now = Date.now();
      if (now - lastWake < 1000) return;
      lastWake = now;
      if (!socket.connected) {
        crumb('wake (' + why + '): reconnect now');
        if (socket.io._reconnecting) socket.disconnect();   // cancel the backoff wait
        socket.connect();
        return;
      }
      socket.timeout(1500).emit('clock_sync', {}, function (err) {
        if (!err) { if (api.state !== 'connected') set('connected'); return; }
        if (socket.connected) {
          // A dead socket that still looks open (a network switch, a frozen
          // tab): drop it so the usual reconnect (and full resync) follows.
          crumb('wake (' + why + '): no answer in 1.5 s, reconnecting');
          try { socket.io.engine.close(); } catch (e) {}
        }
      });
    }
    api.wake = wake;
    root.addEventListener('pageshow', function (e) { if (e.persisted) wake('pageshow'); });
    root.addEventListener('online', function () { wake('online'); });
    root.addEventListener('offline', function () { set('offline'); });
    root.addEventListener('focus', function () { wake('focus'); });
    document.addEventListener('visibilitychange', function () {
      if (document.visibilityState === 'visible') wake('visible');
    });
    document.addEventListener('resume', function () { wake('resume'); });
    var nc = navigator.connection || navigator.mozConnection || navigator.webkitConnection;
    if (nc && nc.addEventListener) nc.addEventListener('change', function () { wake('network'); });

    api.state = socket.connected ? 'connected' : 'connecting';
  };

  root.ChkConn = api;
})(window);
