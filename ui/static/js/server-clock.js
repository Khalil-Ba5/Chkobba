/* Server clock and turn countdown (1v1 and 2v2 online).

   The server sends each turn's absolute deadline in its own time
   (turn.deadline_ms, epoch ms). This module keeps the offset between this
   device's clock and the server's (from 'clock_sync' round trips, keeping the
   sample with the shortest round trip) and counts down to that deadline, so
   every window reaches 0 when the server's deadline passes, whatever this
   device's clock says and however long its animations took.

   window.ChkClock = { attach(socket), now(), offset(), deadlineOf(turn),
                       leftSecs(deadline), display(left, total),
                       offsetFrom(t0, serverMs, t1), pickOffset(samples) }
   The pure helpers are unit-tested (tests/test_server_clock_js.py). */
(function (root) {
  'use strict';

  /* ── Pure helpers ─────────────────────────────────────────────────── */
  // One round trip: sent at t0, server time serverMs, answer back at t1
  // (all ms). The server read its clock about halfway through.
  function offsetFrom(t0, serverMs, t1) { return serverMs - (t0 + t1) / 2; }

  // samples: [{rtt, offset}]. The shortest round trip has the smallest error
  // (at most rtt / 2), so its offset wins.
  function pickOffset(samples) {
    var best = null;
    (samples || []).forEach(function (s) {
      if (s && s.rtt >= 0 && (!best || s.rtt < best.rtt)) best = s;
    });
    return best ? best.offset : 0;
  }

  // Seconds left until a server-time deadline, given this device's time and
  // the offset (server - device).
  function leftAt(deadlineMs, deviceNowMs, offsetMs) {
    return Math.max(0, (deadlineMs - (deviceNowMs + offsetMs)) / 1000);
  }

  // What the clock shows: whole seconds rounded up and held at the turn's
  // total (the deadline includes the server's allowance for animations),
  // the share left for the ring, and the last-3-seconds warning.
  function display(left, total) {
    var t = total > 0 ? total : 1;
    return { secs: Math.ceil(Math.min(left, t)), frac: Math.min(1, left / t), urgent: left <= 3 };
  }

  // The deadline in server time. An older server sends only "remaining"
  // (seconds when it sent the view): anchor it once, at receipt.
  function deadlineFrom(turn, deviceNowMs, offsetMs) {
    if (!turn) return null;
    if (typeof turn.deadline_ms === 'number') return turn.deadline_ms;
    return deviceNowMs + offsetMs + (turn.remaining || 0) * 1000;
  }

  /* ── This page's clock ────────────────────────────────────────────── */
  var MAX_SAMPLES = 8;
  var samples = [];
  var off = 0;

  function take(t0, serverMs, t1) {
    if (typeof serverMs !== 'number' || t1 < t0) return;
    samples.push({ rtt: t1 - t0, offset: offsetFrom(t0, serverMs, t1) });
    if (samples.length > MAX_SAMPLES) samples.shift();   // old samples age out (clock drift)
    off = pickOffset(samples);
  }

  function attach(socket) {
    if (!socket || socket.__chkClock) return;
    socket.__chkClock = true;
    function one() {
      if (!socket.connected) return;
      var t0 = Date.now();
      socket.timeout(4000).emit('clock_sync', {}, function (err, r) {
        if (!err && r) take(t0, r.t, Date.now());
      });
    }
    function burst() { for (var i = 0; i < 5; i++) setTimeout(one, i * 120); }
    socket.on('connect', burst);
    if (socket.connected) burst();
    setInterval(one, 60000);
  }

  function now() { return Date.now() + off; }

  root.ChkClock = {
    attach: attach,
    now: now,
    offset: function () { return off; },
    deadlineOf: function (turn) { return deadlineFrom(turn, Date.now(), off); },
    leftSecs: function (deadlineMs) { return leftAt(deadlineMs, Date.now(), off); },
    display: display,
    // For tests.
    offsetFrom: offsetFrom, pickOffset: pickOffset, leftAt: leftAt, deadlineFrom: deadlineFrom,
    _take: take, _reset: function () { samples = []; off = 0; }
  };
})(window);
