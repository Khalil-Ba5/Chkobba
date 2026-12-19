/* Whose turn it is, on every table (1v1, bots, 2v2, friends): four signals together.

   ChkTurn.set({ who, spot, seats, thinking })
     who      'me' | 'opp' | 'partner' | null (nobody: dealing, round over…)
     spot     the active seat's identity element (avatar + name)
     seats    every seat identity element (the others are dimmed)
     thinking false to hide the "…" next to the active player
     dotsIn   where the "…" goes (default: spot)
     dotsAfter or right after this element (a name that may be cut short)
     - body.turn-me / body.turn-wait: my hand lifts and lights up, or sinks,
       dims and cannot be tapped (css/turn.css);
     - the active seat gets a gold frame (blue: my partner's turn), "…" for others;
     - my turn starting: "Your turn!" above my hand for 1 s, a soft sound and a
       short vibration, once the previous move's animations have finished and
       no card is still on its way (a deal's later cards included).

   ChkTurn.clock({ host | hostFn, mine, deadline, total, key } | null)
     A ring around the active player's avatar (*host*; or hostFn(), asked again
     every time the clock draws and whenever the page changes, so a redrawn
     avatar gets its ring back at once) that empties with the
     time left, with the seconds in it: green, orange from 5 s, red and pulsing
     for the last 3 s. *deadline* is in server time (js/server-clock.js). The
     number never shows more than *total* (the server's animation allowance
     stays invisible). My last 3 s: a tick each second and a red glow along my
     edge of the table.

   Settings (profile, saved on the server): window.CHK_SOUND_PREF.vibrate / .ticks.
   Sounds follow the sound setting (ChkAudio). Reduced motion: css/turn.css. */
(function (root) {
  'use strict';
  var doc = root.document;
  var cur = { who: null, gen: 0 };
  var clk = { key: null, timer: null, ring: null, num: null, lastSecs: null };

  function t(k) { return (root.ChkI18n && root.ChkI18n.t) ? root.ChkI18n.t(k) : k; }
  function pref(name) {
    var p = root.CHK_SOUND_PREF || {};
    return p[name] !== false;                            // default on
  }
  function soundOn() {
    var A = root.ChkAudio;
    if (!A) return false;
    try { return A.effectsOn(); } catch (e) { return false; }      // the Effects switch (and the tab's quick mute)
  }
  function volume() { try { return root.ChkAudio.settings().effectsVolume; } catch (e) { return 0.8; } }

  /* ── Soft sounds, made here (no files) ─────────────────────────────── */
  var ctx = null;
  function audio() {
    if (ctx) return ctx;
    var AC = root.AudioContext || root.webkitAudioContext;
    if (!AC) return null;
    try { ctx = new AC(); } catch (e) { ctx = null; }
    return ctx;
  }
  // Browsers start sound only after a tap: open the context on the first one.
  doc.addEventListener('pointerdown', function unlock() {
    var c = audio();
    if (c && c.state === 'suspended') c.resume();
    doc.removeEventListener('pointerdown', unlock, true);
  }, true);
  function tone(freq, start, dur, gain) {
    var c = audio();
    if (!c || c.state !== 'running') return;
    var o = c.createOscillator(), g = c.createGain(), at = c.currentTime + start;
    o.type = 'sine';
    o.frequency.value = freq;
    g.gain.setValueAtTime(0.0001, at);
    g.gain.exponentialRampToValueAtTime(Math.max(0.0002, gain * volume()), at + 0.015);
    g.gain.exponentialRampToValueAtTime(0.0001, at + dur);
    o.connect(g); g.connect(c.destination);
    o.start(at); o.stop(at + dur + 0.02);
  }
  function chime() { if (soundOn()) { tone(660, 0, 0.22, 0.10); tone(880, 0.11, 0.30, 0.09); } }
  function tick() { if (soundOn() && pref('ticks')) tone(1200, 0, 0.06, 0.06); }
  function buzz() {
    if (!pref('vibrate')) return;
    try { if (typeof root.navigator.vibrate === 'function') root.navigator.vibrate(40); } catch (e) { /* not supported */ }
  }

  /* ── Wait for the previous move's animations ───────────────────────── */
  function ours(a) {
    var el = a.effect && a.effect.target;
    return !!(el && el.closest && el.closest('.turn-ring, .turn-num, .turn-dots, .turn-cue, .turn-edge, #hand-cards'));
  }
  function running() {
    if (!doc.getAnimations) return [];
    return doc.getAnimations().filter(function (a) {
      if (a.playState !== 'running' || ours(a)) return false;
      try { return isFinite(a.effect.getComputedTiming().endTime); } catch (e) { return false; }
    });
  }
  // Flights already scheduled but not started yet (a deal lays its cards out
  // over several beats), or cards of my hand still waiting for theirs.
  function pending() {
    var A = root.ChkAnim;
    if (A && A.flightsActive && A.flightsActive() > 0) return true;
    // A card shown or carried on its way (an opponent's card turned over and
    // waiting at their hand, a copy in flight).
    if (doc.querySelector('body > .opp-reveal-card, body > .card-in-flight')) return true;
    var hand = doc.querySelectorAll('#hand-cards .hand-card');
    for (var i = 0; i < hand.length; i++) if (hand[i].style.visibility === 'hidden') return true;
    return false;
  }
  function frames2() {
    return new Promise(function (r) {
      if (!root.requestAnimationFrame) { setTimeout(r, 40); return; }
      root.requestAnimationFrame(function () { root.requestAnimationFrame(function () { r(); }); });
    });
  }
  // Resolves once nothing moves or is about to (at most 6 s).
  function settled() {
    var until = Date.now() + 6000;
    function check() {
      if (Date.now() > until) return null;
      var list = running();
      if (list.length) {
        var all = Promise.all(list.map(function (a) { return a.finished.catch(function () {}); }));
        var cap = new Promise(function (r) { setTimeout(r, 2500); });
        return Promise.race([all, cap]).then(frames2).then(check);
      }
      if (pending()) return new Promise(function (r) { setTimeout(r, 80); }).then(check);
      return null;
    }
    return frames2().then(check).then(function () { return new Promise(function (r) { setTimeout(r, 40); }); });
  }

  /* ── "Your turn!" ──────────────────────────────────────────────────── */
  function cueBox() {
    var zone = doc.querySelector('.player-zone');
    if (!zone) return null;
    var box = zone.querySelector('.turn-cue');
    if (!box) {
      box = doc.createElement('div');
      box.className = 'turn-cue';
      box.setAttribute('aria-hidden', 'true');              // the page's live region says it
      zone.appendChild(box);
    }
    return box;
  }
  // A tap on my hand means I have seen my turn: a cue still waiting is dropped.
  function seen(e) {
    if (cur.who === 'me' && e.target && e.target.closest && e.target.closest('#hand-cards')) cur.gen++;
  }
  doc.addEventListener('pointerdown', seen, true);
  doc.addEventListener('click', seen, true);
  function cue(gen) {
    settled().then(function () {
      if (gen !== cur.gen || cur.who !== 'me') return;
      if (pending()) { cue(gen); return; }               // a card took off meanwhile
      var box = cueBox();
      if (box) {
        box.textContent = t('turn.cue');
        box.classList.remove('show');
        void box.offsetWidth;                               // restart the fade
        box.classList.add('show');
        setTimeout(function () { box.classList.remove('show'); }, 1100);
      }
      chime();
      buzz();
    });
  }

  /* ── The active seat ───────────────────────────────────────────────── */
  function dots(el, after) {
    var d = doc.createElement('span');
    d.className = 'turn-dots';
    d.setAttribute('aria-hidden', 'true');
    d.innerHTML = '<i></i><i></i><i></i>';
    if (after) after.insertAdjacentElement('afterend', d); else el.appendChild(d);
  }
  function set(o) {
    o = o || {};
    var who = o.who || null, body = doc.body;
    body.classList.toggle('turn-me', who === 'me');
    body.classList.toggle('turn-wait', who === 'opp' || who === 'partner');
    (o.seats || []).forEach(function (s) {
      if (!s) return;
      s.classList.remove('turn-spot', 'turn-ally', 'turn-dim');
      if (who && s !== o.spot) s.classList.add('turn-dim');
    });
    doc.querySelectorAll('.turn-dots').forEach(function (d) { d.remove(); });
    if (o.spot && who) {
      o.spot.classList.remove('turn-dim');
      o.spot.classList.add('turn-spot');
      o.spot.classList.toggle('turn-ally', who === 'partner');
      // "…" only for a turn with no clock (the computer's): never in place of, or next to, the bar.
      if (who !== 'me' && o.thinking !== false && !clk.ring) dots(o.dotsIn || o.spot, o.dotsAfter);
    }
    if (who !== 'me') body.classList.remove('turn-final');
    if (who === 'me' && cur.who !== 'me') { cur.who = who; cue(++cur.gen); return; }
    if (who !== cur.who) cur.gen++;
    cur.who = who;
  }

  /* ── The turn clock ────────────────────────────────────────────────── */
  function nowMs() { return root.ChkClock ? root.ChkClock.now() : Date.now(); }
  // Any change of the page: is the ring still in its avatar? One cheap check per frame at most.
  var watching = false, checkQueued = false;
  function watch() {
    if (watching || !root.MutationObserver) return;
    watching = true;
    new root.MutationObserver(function () {
      if (!clk.ring || checkQueued) return;
      checkQueued = true;
      (root.requestAnimationFrame || setTimeout)(function () { checkQueued = false; if (clk.ensure) clk.ensure(); });
    }).observe(doc.body, { childList: true, subtree: true });
  }
  function stopClock() {
    clearTimeout(clk.timer);
    clk.timer = null;
    clk.ensure = null; clk.o = null; clk.host = null;
    if (clk.ring) clk.ring.remove();
    if (clk.num) clk.num.remove();
    clk.ring = clk.num = null;
    clk.key = null;
    clk.lastSecs = null;
    doc.body.classList.remove('turn-final');
    doc.querySelectorAll('.turn-ring-host').forEach(function (h) { h.classList.remove('turn-ring-host'); });
  }
  function edge() {
    var zone = doc.querySelector('.player-zone');
    if (zone && !zone.querySelector('.turn-edge')) {
      var e = doc.createElement('div');
      e.className = 'turn-edge';
      e.setAttribute('aria-hidden', 'true');
      zone.appendChild(e);
    }
  }
  function clock(o) {
    if (!o || !(o.host || o.hostFn) || !o.deadline) { stopClock(); return; }
    var total = o.total > 0 ? o.total : 12;
    function hostNow() { var c = clk.o || o; return (c.hostFn ? c.hostFn() : c.host) || null; }
    if (o.key && o.key === clk.key && clk.ring) {            // same turn: only make sure the ring is in the (maybe redrawn) avatar
      clk.o = o;
      if (clk.ensure) clk.ensure();
      return;
    }
    stopClock();
    clk.key = o.key || String(o.deadline);
    clk.o = o;
    var ring = doc.createElement('span');
    ring.className = 'turn-ring';
    ring.setAttribute('aria-hidden', 'true');
    var num = doc.createElement('b');
    num.className = 'turn-num';
    num.setAttribute('aria-hidden', 'true');
    clk.ring = ring; clk.num = num;
    clk.host = null;
    // The ring goes in the avatar; if the page redraws that avatar, it goes into the new one.
    function ensure() {
      if (clk.ring !== ring) return;
      var h = hostNow();
      if (!h || (ring.parentNode === h && num.parentNode === h && ring.isConnected)) return;
      doc.querySelectorAll('.turn-ring-host').forEach(function (x) { if (x !== h) x.classList.remove('turn-ring-host'); });
      h.classList.add('turn-ring-host');
      h.appendChild(ring);
      h.appendChild(num);              // beside the ring: its mask would cut the badge
      clk.host = h;
      doc.querySelectorAll('.turn-dots').forEach(function (d) { d.remove(); });   // a clock runs: no "…"
    }
    clk.ensure = ensure;
    ensure();
    watch();
    if (o.mine) edge();
    function draw() {
      if (clk.ring !== ring) return;
      ensure();
      var left = Math.max(0, (o.deadline - nowMs()) / 1000);
      var secs = Math.ceil(Math.min(left, total));
      ring.style.setProperty('--tt', Math.min(1, left / total).toFixed(3));
      num.textContent = String(secs);
      [ring, num].forEach(function (e) {
        e.classList.toggle('tr-warn', left <= 5 && left > 3);
        e.classList.toggle('tr-final', left <= 3);
      });
      var final = !!o.mine && left <= 3 && left > 0;
      doc.body.classList.toggle('turn-final', final);
      if (final && secs !== clk.lastSecs && secs > 0) tick();
      clk.lastSecs = secs;
      if (left <= 0) { doc.body.classList.remove('turn-final'); return; }
      var toNext = (left * 1000) % 1000 || 1000;
      clk.timer = setTimeout(draw, Math.min(250, toNext + 5));
    }
    draw();
  }

  root.ChkTurn = {
    set: set, clock: clock,
    who: function () { return cur.who; },
    // For tests and the screenshots.
    _chime: chime, _tick: tick, _buzz: buzz
  };
})(window);
