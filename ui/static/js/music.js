/* Background music (window.ChkMusic).

   One track on every page: an oud piece (oud-c-arabian, 22 s), looped
   with a short fade where it starts again.
   <body data-music="menu|game"> only sets its level: a little lower at the
   tables (solo, online, 2v2), under the card sounds, than on the menu pages.

   - Follows the player's mute and volume (static/js/audio.js), so the sound
     button and the slider work on it, on iPhones too, and in every open tab.
   - Starts muted and is unmuted once Web Audio can carry its volume: an
     iPhone never plays it at full level.
   - The track keeps its place from page to page (and across a refresh), menu
     and tables alike: it goes on where it was, with a short fade.
   - Pauses while the tab is hidden. Nothing is downloaded while muted. */
(function () {
  'use strict';

  // Base volume before the player's volume. The file (RMS -31.8 dB) is
  // 11.7 dB quieter than the Saliha track it replaced: these give the same
  // levels as before (0.07 and 0.045 for Saliha).
  var TRACKS = {
    menu: { url: 'music', vol: 0.27 },
    game: { url: 'music', vol: 0.173 }
  };
  var FADE_MS = 1200;        // first start of a track
  var FADE_GO_ON_MS = 350;   // the same track going on after a page change
  var GO_ON_WINDOW = 15000;  // a saved place this recent counts as "going on"
  var POS_KEY = 'chk_music_pos:';
  var LOOP_FADE_MS = 1500;   // fade out before the end, in after the restart

  var A = window.ChkAudio, urls = window.CHK_SOUND_URLS || {};
  var kind = null, track = null, a = null, fadeIv = null;
  var placed = false, unmuting = false, fadeIn = FADE_MS;

  function target() {
    var p = A.settings();
    return p.muted ? 0 : track.vol * p.volume;
  }
  function fadeTo(v, ms, done) {
    clearInterval(fadeIv);
    var el = a, from = el._wantVol || 0, t0 = Date.now();
    fadeIv = setInterval(function () {
      var k = Math.min(1, (Date.now() - t0) / ms);
      A.setElementVolume(el, from + (v - from) * k);
      if (k >= 1) { clearInterval(fadeIv); if (done) done(); }
    }, 50);
  }

  // The place is kept per file (menu and tables share it), for this tab only.
  function savePos() {
    if (!a || !a.currentTime || !placed) return;
    try {
      sessionStorage.setItem(POS_KEY + track.url, JSON.stringify({ pos: a.currentTime, at: Date.now() }));
    } catch (e) {}
  }
  // Move to the saved place (plus the time spent away) before the first sound.
  function restorePos() {
    if (placed || !a) return;
    placed = true;
    try {
      var s = JSON.parse(sessionStorage.getItem(POS_KEY + track.url) || 'null');
      if (s && a.duration) {
        var away = Math.max(0, Date.now() - s.at);
        a.currentTime = (s.pos + away / 1000) % a.duration;
        if (away < GO_ON_WINDOW) fadeIn = FADE_GO_ON_MS;
      }
    } catch (e) {}
  }

  // Unmute and fade in, once the volume can be applied (see whenReady).
  // Several taps before that happens still give one fade-in.
  function unmute() {
    if (!a || a.paused || !a.muted || A.isMuted() || unmuting) return;
    unmuting = true;
    var el = a;
    A.whenReady(function () {
      unmuting = false;
      if (el !== a || a.paused || !a.muted || A.isMuted()) return;
      A.setElementVolume(a, 0);
      a.muted = false;
      fadeTo(target(), fadeIn);
      fadeIn = FADE_MS;
    });
  }

  function start() {
    if (!a || a._broken || A.isMuted() || document.hidden) return;
    if (!a.paused) {
      if (a.muted) unmute();
      else fadeTo(target(), 200);   // e.g. unmuted while the mute fade-out runs
      return;
    }
    if (a.preload !== 'auto') { a.preload = 'auto'; a.load(); }
    // Find the saved place first, so the track never jumps once heard.
    if (!placed) {
      if (a.readyState >= 1) restorePos();
      else { a.addEventListener('loadedmetadata', start, { once: true }); return; }
    }
    a.muted = true;
    var pr = a.play();
    if (pr && pr.then) pr.then(unmute, function () {});
    else unmute();
  }

  // The clip is cut mid-phrase: soften the jump back to its start.
  function loopFade() {
    if (this !== a || a.paused || a.muted || A.isMuted() || !a.duration) return;
    var left = a.duration - a.currentTime, win = LOOP_FADE_MS / 1000;
    if (!a._out && left < win) { a._out = true; fadeTo(0, left * 1000); }
    else if (a._out && a.currentTime < win) { a._out = false; fadeTo(target(), LOOP_FADE_MS); }
  }

  function stop() {
    if (!a || a.paused) return;
    savePos();
    fadeTo(0, 300, function () { a.pause(); });
  }

  function load(k) {
    kind = k;
    track = TRACKS[kind];
    placed = false; unmuting = false; fadeIn = FADE_MS;
    if (!track || !urls[track.url] || !A) { a = null; return; }
    a = new Audio();
    a.loop = true;
    // Muted players download nothing until they unmute.
    a.preload = A.isMuted() ? 'none' : 'auto';
    a.muted = true;
    a.addEventListener('error', function () { this._broken = true; });
    a.addEventListener('timeupdate', loopFade);
    a.src = urls[track.url];
    A.setElementVolume(a, 0);
  }

  // The page changes without a reload (the online waiting room becomes the
  // game): the same file only moves to the new level; another file fades the
  // old one out and starts.
  function switchTo(k) {
    if (k === kind || !TRACKS[k]) return;
    if (a && track && TRACKS[k].url === track.url) {
      kind = k; track = TRACKS[k];
      if (!a.paused && !a.muted) fadeTo(target(), 600);
      return;
    }
    var old = a;
    clearInterval(fadeIv);
    if (old && !old.paused) {
      savePos();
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
      else start();
    });
    document.addEventListener('visibilitychange', function () {
      if (!a) return;
      if (document.hidden) { savePos(); clearInterval(fadeIv); a.pause(); } else start();
    });
    // Back/forward can bring this page back from the browser's cache: it then
    // takes the place the other pages saved, instead of where it was left.
    window.addEventListener('pagehide', function () {
      savePos();
      if (a) { clearInterval(fadeIv); a.pause(); placed = false; }
    });
    window.addEventListener('pageshow', function (e) { if (e.persisted) start(); });
  }

  window.ChkMusic = { kind: function () { return kind; }, switchTo: switchTo, el: function () { return a; } };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
