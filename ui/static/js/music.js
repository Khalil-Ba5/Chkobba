/* Background music (window.ChkMusic).

   One loop per page, chosen by <body data-music="menu|game">:
   - menu: the lounge track (home, lobby, profile, the 2v2 start page);
   - game: the game track (solo, online and 2v2 tables).

   - Follows the player's mute and volume (static/js/audio.js), so the sound
     button and the slider work on it, on iPhones too.
   - Starts muted (allowed without a tap) and is unmuted once Web Audio can
     carry its volume: an iPhone never plays it at full level.
   - Keeps its place when you go from page to page with the same track.
   - Pauses while the tab is hidden. */
(function () {
  'use strict';

  // Base volume before the player's volume. Both files are mastered about
  // 16-18 dB louder than the card sounds: the music sits under them.
  var TRACKS = {
    menu: { url: 'music_menu', vol: 0.045 },
    game: { url: 'music_game', vol: 0.035 }
  };
  var FADE_MS = 1200;
  var POS_KEY = 'chk_music_pos';

  var A = window.ChkAudio, urls = window.CHK_SOUND_URLS || {};
  var kind = null, track = null, a = null, fadeIv = null;

  function target() {
    var p = A.settings();
    return p.muted ? 0 : track.vol * p.volume;
  }
  function fadeTo(v, ms, done) {
    clearInterval(fadeIv);
    var from = a._wantVol || 0, t0 = Date.now();
    fadeIv = setInterval(function () {
      var k = Math.min(1, (Date.now() - t0) / ms);
      A.setElementVolume(a, from + (v - from) * k);
      if (k >= 1) { clearInterval(fadeIv); if (done) done(); }
    }, 50);
  }

  function savePos() {
    if (!a || !a.currentTime) return;
    try {
      sessionStorage.setItem(POS_KEY, JSON.stringify({ kind: kind, pos: a.currentTime, at: Date.now() }));
    } catch (e) {}
  }
  function restorePos() {
    try {
      var s = JSON.parse(sessionStorage.getItem(POS_KEY) || 'null');
      if (s && s.kind === kind && a.duration) {
        a.currentTime = (s.pos + (Date.now() - s.at) / 1000) % a.duration;
      }
    } catch (e) {}
  }

  // Unmute and fade in, once the volume can be applied (see whenReady).
  function unmute() {
    if (!a || a.paused || !a.muted || A.isMuted()) return;
    A.whenReady(function () {
      if (a.paused || A.isMuted()) return;
      A.setElementVolume(a, 0);
      a.muted = false;
      fadeTo(target(), FADE_MS);
    });
  }

  function start() {
    if (!a || A.isMuted() || document.hidden) return;
    if (!a.paused) { unmute(); return; }
    a.muted = true;
    var pr = a.play();
    if (pr && pr.then) pr.then(unmute, function () {});
    else unmute();
  }

  function stop() {
    if (!a || a.paused) return;
    savePos();
    fadeTo(0, 300, function () { a.pause(); });
  }

  function load(k) {
    kind = k;
    track = TRACKS[kind];
    if (!track || !urls[track.url] || !A) { a = null; return; }
    a = new Audio(urls[track.url]);
    a.loop = true;
    a.preload = 'auto';
    a.muted = true;
    A.setElementVolume(a, 0);
    if (a.readyState >= 1) restorePos();
    else a.addEventListener('loadedmetadata', restorePos, { once: true });
  }

  // The page changes without a reload (the online waiting room becomes the
  // game): fade the old track out and start the other one.
  function switchTo(k) {
    if (k === kind || !TRACKS[k]) return;
    var old = a;
    if (old && !old.paused) {
      savePos();
      clearInterval(fadeIv);
      var v0 = old._wantVol || 0, t0 = Date.now();
      var iv = setInterval(function () {
        var f = Math.min(1, (Date.now() - t0) / 600);
        A.setElementVolume(old, v0 * (1 - f));
        if (f >= 1) { clearInterval(iv); old.pause(); }
      }, 50);
    }
    load(k);
    start();
  }

  function init() {
    load(document.body && document.body.getAttribute('data-music'));
    if (!A) return;
    start();
    // The first tap, click or key lets the browser play sound.
    ['pointerdown', 'keydown', 'touchend'].forEach(function (ev) {
      document.addEventListener(ev, start, true);
    });
    window.addEventListener('chk-audio-change', function () {
      if (!a) return;
      if (A.isMuted()) stop();
      else if (a.paused || a.muted) start();
      else fadeTo(target(), 200);
    });
    document.addEventListener('visibilitychange', function () {
      if (!a) return;
      if (document.hidden) { savePos(); a.pause(); } else start();
    });
    window.addEventListener('pagehide', savePos);
  }

  window.ChkMusic = { kind: function () { return kind; }, switchTo: switchTo, el: function () { return a; } };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
