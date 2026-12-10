/* The one place game sounds are played (window.ChkAudio).

   - Preloads every effect once; each play reuses a small pool of players.
   - Volume and mute are saved per player (localStorage, keyed by guest id).
   - No stacking: the same sound asked for twice within its gap plays once,
     and a new voice line cuts the previous one instead of talking over it.

   Files: /static/assets/sounds/<name>.mp3 (URLs come from
   partials/sound_urls.html so they carry a cache-busting version). */
(function () {
  'use strict';

  // name -> base volume (0..1, before the player's volume), min gap in ms.
  // Optional: file (play another sound's file), start (skip that many seconds
  // of lead-in silence), fadeAt / fadeMs (fade out from that point, in ms).
  var SOUNDS = {
    card_play:     { vol: 0.40, gap: 60 },
    card_flip:     { vol: 0.30, gap: 60, file: 'card_play' },
    capture:       { vol: 0.35, gap: 120 },
    tap:           { vol: 0.25, gap: 60 },
    deal:          { vol: 0.25, gap: 40 },
    deal_start:    { vol: 0.25, gap: 400 },
    // One card leaving the deck: a single flick cut from deal_start (its first
    // snap, 0.19-0.45 s). Played as each dealt card leaves, so the sound
    // follows the cards whatever the deal's length.
    deal_card:     { vol: 0.32, gap: 90, file: 'deal_start', start: 0.19, fadeAt: 200, fadeMs: 70 },
    // Chkobba and 7aya land with the same heavy thud (its file opens with
    // 0.33 s of silence and rings for 3 s: start on the hit, fade the tail).
    // The file is mastered about 22 dB louder than the card sounds, so its
    // base volume is low: it still stands out, without hurting on a phone.
    chkobba:       { vol: 0.12, gap: 800, file: 'thud', start: 0.32, fadeAt: 1200, fadeMs: 800 },
    haya:          { vol: 0.12, gap: 600, file: 'thud', start: 0.32, fadeAt: 1200, fadeMs: 800 }
  };
  var POOL = 3;            // most copies of one sound playing at once
  var DEFAULTS = { volume: 0.8, muted: false };

  var urls = window.CHK_SOUND_URLS || {};
  var pools = {}, loaded = {}, lastAt = {}, voiceNow = null, prefs = null, undecided = false;

  /* Volume that works on iPhones too. Safari on iOS ignores audio.volume
     (every element plays at full level), but it obeys a Web Audio gain node.
     The audio context can only start on a tap, click or key, so until then an
     element keeps plain .volume; once the context runs, every element is
     routed through its own gain node and its volume is applied again. */
  var ctx = null, tracked = [];
  function audioCtx() {
    if (ctx) return ctx;
    var AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) return null;
    try { ctx = new AC(); } catch (e) { ctx = null; }
    return ctx;
  }
  function unlock() {
    var c = audioCtx();
    if (!c || c.state === 'running' || !c.resume) { reapply(); return; }
    var pr = c.resume();
    if (pr && pr.then) pr.then(reapply, function () {});
  }
  // Run cb once Web Audio can carry the volume (at once where there is none).
  // On iPhones this keeps a loop from playing at full level before the gain
  // node exists. Call it from a tap or click so the context may start.
  function whenReady(cb) {
    var c = audioCtx();
    if (!c || c.state === 'running' || !c.resume) { cb(); return; }
    var pr = c.resume();
    if (pr && pr.then) pr.then(function () { reapply(); cb(); }, function () {});
  }
  function reapply() {
    if (!ctx || ctx.state !== 'running') return;
    tracked.forEach(function (a) { setElementVolume(a, a._wantVol); });
  }
  ['pointerdown', 'touchend', 'keydown'].forEach(function (ev) {
    document.addEventListener(ev, unlock, true);
  });
  document.addEventListener('visibilitychange', function () { if (!document.hidden && ctx) unlock(); });

  function setElementVolume(a, v) {
    if (!a) return;
    v = Math.max(0, Math.min(1, Number(v) || 0));
    a._wantVol = v;
    if (tracked.indexOf(a) === -1) tracked.push(a);
    if (!a._gain && ctx && ctx.state === 'running') {
      try {
        var src = ctx.createMediaElementSource(a);
        var g = ctx.createGain();
        src.connect(g); g.connect(ctx.destination);
        a._gain = g;
      } catch (e) { a._gain = null; }
    }
    if (a._gain) {
      a._gain.gain.value = v;
      try { a.volume = 1; } catch (e) {}
    } else {
      try { a.volume = v; } catch (e) {}
    }
  }

  // Sound settings are saved on the server for the player (player_prefs,
  // given to the page as CHK_SOUND_PREF). This browser's copy is only the
  // fallback, for a first visit before anything was saved on the server.
  // (Older copies were keyed by the guest id: picked up once.)
  var KEY = 'chk_audio';
  function storeKey() { return KEY; }
  function readSaved() {
    var raw = localStorage.getItem(KEY);
    if (raw) return JSON.parse(raw);
    for (var i = 0; i < localStorage.length; i++) {
      var k = localStorage.key(i);
      if (k && k.indexOf('chk_audio:') === 0) return JSON.parse(localStorage.getItem(k) || 'null');
    }
    return null;
  }

  function load() {
    if (prefs) return prefs;
    prefs = { volume: DEFAULTS.volume, muted: DEFAULTS.muted };
    try {
      var saved = readSaved();
      if (!saved) {
        // Before this module there was one shared on/off switch.
        saved = { muted: localStorage.getItem('chk_sound') === 'off' };
      }
      if (typeof saved.volume === 'number') prefs.volume = Math.max(0, Math.min(1, saved.volume));
      prefs.muted = !!saved.muted;
    } catch (e) {}
    var server = window.CHK_SOUND_PREF || {};
    if (typeof server.volume === 'number') prefs.volume = Math.max(0, Math.min(1, server.volume));
    if (typeof server.muted === 'boolean') prefs.muted = server.muted;
    // Never chosen (here or on the server): silent until the player answers
    // the "Turn the sound on?" chip (js/game-juice.js) or the sound button.
    try { undecided = !readSaved() && !localStorage.getItem('chk_sound') && typeof server.muted !== 'boolean'; } catch (e) { undecided = false; }
    if (undecided) prefs.muted = true;
    return prefs;
  }

  // Save on the server, once the player stops moving the slider.
  var pushTimer = null;
  function pushToServer() {
    clearTimeout(pushTimer);
    pushTimer = setTimeout(function () {
      var m = document.querySelector('meta[name="csrf-token"]');
      if (!m || !window.fetch) return;
      var body = { _csrf_token: m.content, prefs: {} };
      body.prefs.sound = prefs.muted ? 'off' : 'on';
      body.prefs.volume = String(Math.round(prefs.volume * 100));
      window.CHK_SOUND_PREF = Object.assign({}, window.CHK_SOUND_PREF,     // keeps vibrate / ticks
        { muted: prefs.muted, volume: Math.round(prefs.volume * 100) / 100 });
      fetch('/api/prefs', { method: 'POST', credentials: 'same-origin', keepalive: true,
        headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }).catch(function () {});
    }, 600);
  }

  function save() {
    undecided = false;
    try {
      localStorage.setItem(storeKey(), JSON.stringify(prefs));
      localStorage.setItem('chk_sound', prefs.muted ? 'off' : 'on');   // older pages read this
    } catch (e) {}
    pushToServer();
    try { window.dispatchEvent(new CustomEvent('chk-audio-change', { detail: settings() })); } catch (e) {}
  }

  function urlFor(name) {
    var s = SOUNDS[name];
    return urls[(s && s.file) || name] || null;
  }

  function pool(name) {
    if (pools[name]) return pools[name];
    var u = urlFor(name);
    if (!u) return null;
    var first = new Audio();
    first.preload = 'auto';
    first.onerror = function () { this._broken = true; };
    pools[name] = [first];
    // The whole file in one request, which the browser keeps (versioned URL,
    // cached a year). Given the URL, a media element asks for byte ranges and
    // a half-loaded file is fetched again on every page.
    // loaded[name]: settles once the sound can play (or failed), for ready().
    if (window.fetch && window.URL && URL.createObjectURL) {
      loaded[name] = fetch(u).then(function (r) { if (!r.ok) throw new Error(r.status); return r.blob(); })
        .then(function (b) {
          var src = URL.createObjectURL(b);
          pools[name].forEach(function (a) { a.src = src; });
          return canPlay(first);
        })
        .catch(function () { pools[name].forEach(function (a) { if (!a.getAttribute('src')) a.src = u; }); });
    } else {
      first.src = u;
      loaded[name] = canPlay(first);
    }
    return pools[name];
  }

  function preload() { Object.keys(SOUNDS).forEach(pool); }

  // Resolves when the element has enough data to start at once (or gives up).
  function canPlay(a) {
    return new Promise(function (done) {
      if (a.readyState >= 3) return done();
      var t = setTimeout(done, 3000);
      function ok() { clearTimeout(t); a.removeEventListener('canplaythrough', ok); a.removeEventListener('error', ok); done(); }
      a.addEventListener('canplaythrough', ok);
      a.addEventListener('error', ok);
    });
  }

  // Every sound loaded and ready to start (ChkAnim.prepare waits for it).
  function soundsReady() {
    preload();
    return Promise.all(Object.keys(loaded).map(function (k) { return loaded[k]; }));
  }

  function play(name, volScale) {
    var s = SOUNDS[name];
    if (!s || load().muted || prefs.volume <= 0) return null;
    var now = Date.now();
    if (lastAt[name] && now - lastAt[name] < s.gap) return null;
    lastAt[name] = now;
    var p = pool(name);
    if (!p || p[0]._broken) return null;
    var a = null;
    for (var i = 0; i < p.length; i++) { if (p[i].paused || p[i].ended) { a = p[i]; break; } }
    if (!a) {
      if (p.length >= POOL) return null;
      a = p[0].cloneNode(true);
      p.push(a);
    }
    if (s.voice) {
      if (voiceNow && voiceNow !== a) { try { voiceNow.pause(); } catch (e) {} }
      voiceNow = a;
    }
    try {
      clearInterval(a._fadeIv);
      a.currentTime = s.start || 0;
      var vol = Math.max(0, Math.min(1, s.vol * (volScale == null ? 1 : volScale) * prefs.volume));
      if (a._gain && ctx && ctx.state !== 'running') unlock();
      setElementVolume(a, vol);
      var pr = a.play();
      if (pr && pr.catch) pr.catch(function () {});
      if (s.fadeAt) fadeOut(a, vol, s.fadeAt, s.fadeMs || 400);
    } catch (e) {}
    return a;
  }

  // Lower the volume to 0 over fadeMs, starting fadeAt ms from now, then stop.
  function fadeOut(a, vol, fadeAt, fadeMs) {
    var t0 = Date.now() + fadeAt, step = 40;
    a._fadeIv = setInterval(function () {
      var k = (Date.now() - t0) / fadeMs;
      if (k <= 0) return;
      if (k >= 1 || a.paused) {
        clearInterval(a._fadeIv);
        try { a.pause(); } catch (e) {}
        return;
      }
      setElementVolume(a, vol * (1 - k));
    }, step);
  }

  function settings() { load(); return { volume: prefs.volume, muted: prefs.muted }; }
  function setMuted(on) { load(); prefs.muted = !!on; save(); }
  function setVolume(v) { load(); prefs.volume = Math.max(0, Math.min(1, Number(v) || 0)); save(); }

  window.ChkAudio = {
    play: play, preload: preload, ready: soundsReady, settings: settings,
    isMuted: function () { return load().muted; },
    undecided: function () { load(); return undecided; },
    setMuted: setMuted, toggleMuted: function () { setMuted(!load().muted); return prefs.muted; },
    setVolume: setVolume, SOUNDS: Object.keys(SOUNDS),
    setElementVolume: setElementVolume, whenReady: whenReady
  };

  // Old helper names used by the pages and the animation module.
  var OLD = { play: 'card_play', tak: 'tap', capture: 'capture',
              dealing_start: 'deal_start', dealing_middle: 'deal' };
  window.ChkAudio.legacy = function (kind) { return OLD[kind] || kind; };

  // Card sounds every page uses.
  window.playCardPlaySound = function () { play('card_play'); };
  window.playCardCaptureSound = function () { play('capture'); };
  window.playCardFlipSound = function () { play('card_flip'); };
  window.playCardDealMiddleSound = function () { play('deal'); };
  window.playCardDealStartSound = function () {
    play('deal');
    setTimeout(function () { play('deal'); }, 240);
  };

  /* Any button with data-audio-toggle mutes/unmutes and shows the state. */
  function paintToggles() {
    var m = load().muted;
    document.querySelectorAll('[data-audio-toggle]').forEach(function (b) {
      b.classList.toggle('is-muted', m);
      b.setAttribute('aria-pressed', m ? 'true' : 'false');
      b.title = t(m ? 'sound.off_hint' : 'sound.on_hint');
    });
  }
  document.addEventListener('click', function (e) {
    var b = e.target.closest && e.target.closest('[data-audio-toggle]');
    if (!b) return;
    window.ChkAudio.toggleMuted();
  });
  window.addEventListener('chk-audio-change', paintToggles);

  // Mute or volume changed in another tab: follow it here too.
  window.addEventListener('storage', function (e) {
    if (e.key !== storeKey()) return;
    prefs = null; load();
    try { window.dispatchEvent(new CustomEvent('chk-audio-change', { detail: settings() })); } catch (err) {}
  });

  function ready() { preload(); paintToggles(); }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', ready);
  else ready();
})();
