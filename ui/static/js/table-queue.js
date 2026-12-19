/* The table's one queue (window.ChkTable): every move that changes cards on
   the table is one job, and jobs run strictly one after another.

   Why: without it a server message was applied the moment it arrived, so a
   second move could start while the first was still flying (two cards moving
   at once), a move was cut short by the next message, or drawn with no flight
   at all. Here a move is handed to its table (the engine in play.html /
   index.html, or the 2v2 table) only when the one before it has finished and
   settled; its animation then runs from start to end at its own duration
   (js/table-constants.js), whatever is waiting behind it.

   Jobs
     ChkTable.enqueue({ label, seq, mine, run(job) })   run may return a Promise
       (the move is over when it resolves) or nothing (it is over when no card
       flies and the engine says it is idle: ChkTable.busyProbe).
   Server messages (sockets)
     var s = ChkTable.stream({ last, mySeat(data), onGap(from, to),
                               perMessage, isMine(name, data), allowEqual });   // the 2v2 table: one job per message
     s.push(name, data, deliver)
       - sequence numbers: a duplicate is dropped; a message that arrives early
         waits (QUEUE_GAP_WAIT_MS) for the missing ones, then everything goes in
         order and onGap asks the server for the whole state;
       - messages that do not move cards (turn clock, chat, presence…) are
         delivered at once; the others are grouped into one job per move (a move
         ends with the server's state_snapshot);
       - a move of mine is delivered as soon as the jobs before it are done.
     s.reset()      after a rejoin: the sequence starts again, old jobs are dropped.
   Fast-forward (the only place where motion is shortened): the page comes back
   from the background (or a reconnect) with more than FAST_FORWARD_MIN_JOBS moves
   waiting: the older ones are dropped, the last one is delivered with
   job.jump = true (the engine shows the state at once; the last-move line says
   what happened).
   Measurements for the motion lab and the performance overlay: ChkTable.log,
   ChkTable.stats. */
(function (root) {
  'use strict';
  var K = root.ChkTableConst || {};
  var doc = root.document;
  var SETTLE = K.QUEUE_SETTLE_MS || 120;
  var MAX_JOB = K.QUEUE_MAX_JOB_MS || 6000;
  var GAP_WAIT = K.QUEUE_GAP_WAIT_MS || 1500;
  var FF_MIN = K.FAST_FORWARD_MIN_JOBS || 3;
  var now = function () { return root.performance ? root.performance.now() : Date.now(); };

  var q = [], running = null, probes = [], jobId = 0;
  var stats = { jobs: 0, dropped: 0, fastForward: 0, watchdog: 0, gaps: 0, duplicates: 0, maxQueue: 0 };
  var log = [];

  /* ── is anything still moving? ───────────────────────────────────── */
  function flying() {
    var A = root.ChkAnim;
    if (A && A.flightsActive && A.flightsActive() > 0) return true;
    return !!doc.querySelector('body > .card-in-flight, body > .opp-reveal-card, body > .fly-layer');
  }
  function engineBusy() {
    for (var i = 0; i < probes.length; i++) { try { if (probes[i]()) return true; } catch (e) { /* a probe that throws is not busy */ } }
    return false;
  }

  // Resolves when nothing moves (and the engine is idle) for SETTLE ms in a row, or at MAX_JOB.
  function settled(job, explicit) {
    return new Promise(function (resolve) {
      var t0 = now(), quietSince = 0;
      (function check() {
        var t = now();
        var busy = flying() || (!explicit && engineBusy());
        if (busy) quietSince = 0; else if (!quietSince) quietSince = t;
        if (quietSince && t - quietSince >= SETTLE) { resolve(); return; }
        if (t - t0 > MAX_JOB) { stats.watchdog++; job.watchdog = true; resolve(); return; }
        setTimeout(check, 24);
      })();
    });
  }

  // After MY move the job does not wait for the engine (it already animated my card itself), but the
  // NEXT job still waits until that card has landed: the reply never starts on top of it.
  function landed(job) {
    return new Promise(function (resolve) {
      var t0 = now();
      (function check() {
        if (!flying() || now() - t0 > 3000) { resolve(); return; }
        setTimeout(check, 24);
      })();
    });
  }

  function pump() {
    if (running || !q.length) return;
    var job = running = q.shift();
    job.start = now();
    var res;
    try { res = job.run(job); } catch (e) { if (root.console) console.warn('table job', job.label, e); }
    var explicit = !!(res && typeof res.then === 'function');
    Promise.resolve(res).catch(function () {}).then(function () {
      return job.mine ? landed(job) : settled(job, explicit);
    }).then(function () {
      job.end = now();
      stats.jobs++;
      log.push({ id: job.id, label: job.label, seq: job.seq, queued: job.queued, start: job.start, end: job.end,
                 waited: job.start - job.queued, jump: !!job.jump, watchdog: !!job.watchdog, mine: !!job.mine });
      if (log.length > 400) log.shift();
      running = null;
      pump();
    });
  }

  function enqueue(job) {
    job.id = ++jobId; job.queued = now();
    q.push(job);
    if (q.length > stats.maxQueue) stats.maxQueue = q.length;
    pump();
    return job;
  }

  /* ── back from the background: jump to the state ─────────────────── */
  function fastForward(reason) {
    if (q.length <= FF_MIN) return false;
    var keep = q[q.length - 1];
    stats.dropped += q.length - 1;
    stats.fastForward++;
    q = [keep];
    keep.jump = true; keep.reason = reason;
    return true;
  }
  if (doc) doc.addEventListener('visibilitychange', function () { if (!doc.hidden) fastForward('visible'); });

  /* ── a stream of numbered server messages ────────────────────────── */
  var IMMEDIATE = { turn_timer: 1, quick_chat: 1, chat_message: 1, turn_timeout: 1, bot_thinking: 1,
                    player_disconnected: 1, player_reconnected: 1, player_replaced_with_bot: 1, you_were_replaced: 1,
                    room_player_joined: 1, room_closed: 1, waiting_state: 1, matchmaking_status: 1,
                    player_profile_updated: 1, friend_request_received: 1, friend_request_resolved: 1,
                    play_invite_received: 1, play_invite_resolved: 1,
                    rematch_offered: 1, rematch_offered_sent: 1, rematch_accepted: 1, rematch_declined: 1 };
  var BUNDLE_END = { state_snapshot: 1 };

  function stream(o) {
    o = o || {};
    var s = { last: o.last || 0 };
    var hold = {}, holdTimer = null, open = null, openTimer = null;

    function closeBundle() {
      clearTimeout(openTimer); openTimer = null;
      if (!open) return;
      var b = open; open = null;
      enqueue({ label: b.label, seq: b.seq, mine: b.mine, items: b.items,
                run: function (job) { b.items.forEach(function (it) { it.deliver(job); }); } });
    }
    function route(name, data, deliver) {
      if (IMMEDIATE[name]) { deliver({}); return; }
      if (o.perMessage) {                                   // the 2v2 table: one message, one job
        enqueue({ label: name, seq: data && data.seq || null, mine: !!(o.isMine && o.isMine(name, data)),
                  run: function (job) { return deliver(job); } });
        return;
      }
      // The server's answer to MY move (the page predicted it and waits to confirm): not queued behind a move
      // that is still settling - that one only ends because my own card is in the air.
      if (!open && name === 'state_snapshot' && o.isAck && o.isAck(data)) { deliver({}); return; }
      if (!open) open = { items: [], label: name, seq: data && data.seq || null, mine: true };
      open.items.push({ name: name, deliver: deliver });
      if (name === 'card_played' || name === 'cards_captured' || name === 'hand_dealt' || name === 'hand_dealt_private' ||
          name === 'round_over' || name === 'match_over') {
        open.label = name;
        var mine = o.mySeat ? o.mySeat(data) : false;
        if (!(typeof data.seat === 'number' && mine)) open.mine = false;       // someone else's move: it is shown
        if (name === 'hand_dealt' || name === 'hand_dealt_private' || name === 'round_over' || name === 'match_over') open.mine = false;
      }
      // A state with no move in it is shown in its turn.
      if (name === 'state_snapshot' && open.label === 'state_snapshot') open.mine = false;
      if (BUNDLE_END[name]) { closeBundle(); return; }
      clearTimeout(openTimer); openTimer = setTimeout(closeBundle, 120);     // a move whose snapshot never comes
    }
    function accept(name, data, deliver) {
      if (data && data.seq) s.last = Math.max(s.last, data.seq);
      route(name, data || {}, deliver);
    }
    function release() {
      clearTimeout(holdTimer); holdTimer = null;
      var again = true;
      while (again) {
        again = false;
        var next = hold[s.last + 1];
        if (next) { delete hold[s.last + 1]; accept(next.name, next.data, next.deliver); again = true; }
      }
      var keys = Object.keys(hold);
      if (keys.length) holdTimer = setTimeout(function () {       // the missing one never came: go on in order, ask for the state
        var from = s.last, ks = Object.keys(hold).map(Number).sort(function (a, b) { return a - b; });
        stats.gaps++;
        if (o.onGap) { try { o.onGap(from, ks[0]); } catch (e) { /* ignore */ } }
        ks.forEach(function (k) { var it = hold[k]; delete hold[k]; accept(it.name, it.data, it.deliver); });
      }, GAP_WAIT);
    }
    s.push = function (name, data, deliver) {
      var seq = data && data.seq;
      if (seq) {
        // Socket.IO rooms number every message once; the 2v2 table sends a move and its view with the same number.
        if (seq <= s.last && name !== 'state_snapshot' && !(o.allowEqual && seq === s.last)) { stats.duplicates++; return; }
        if (name === 'state_snapshot' && seq < s.last) { stats.duplicates++; return; }     // older than what was shown
        if (s.last && seq > s.last + 1 && !hold[seq]) {
          hold[seq] = { name: name, data: data, deliver: deliver };
          release();
          return;
        }
      }
      accept(name, data, deliver);
      release();
    };
    s.reset = function () {
      s.last = 0; hold = {};
      clearTimeout(holdTimer); holdTimer = null;
      clearTimeout(openTimer); openTimer = null; open = null;
      stats.dropped += q.length; q = [];
    };
    return s;
  }

  root.ChkTable = {
    enqueue: enqueue, stream: stream, fastForward: fastForward,
    busyProbe: function (fn) { probes.push(fn); },
    idle: function () { return !running && !q.length; },
    pending: function () { return q.length + (running ? 1 : 0); },
    stats: stats, log: log
  };
})(window);
