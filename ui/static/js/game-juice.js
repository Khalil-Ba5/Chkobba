/* Game UI, part 6: the juice. Loaded (defer) on every page by
   partials/game_ui_head.html.
   - ChkJuice.countUp(el, to): numbers count up in 400–600 ms; every
     [data-countup] element does it when it first shows.
   - ChkReward.show({title, reward, icon}): the full-screen reward moment
     (big title, the reward, a short confetti burst on a canvas: transform /
     opacity only; tap to skip; no confetti with prefers-reduced-motion).
     Shown on its own for a level up, a goal completed and the Founder
     reward (first save): the page gives this player's record as
     window.CHK_ME; the last one seen is kept in this browser.
   - ChkJuice.haptic(): 10 ms on Android (navigator.vibrate), for button
     presses, card play and Chkobba; follows Profile → Settings → Vibrations
     (window.CHK_SOUND_PREF.vibrate); skipped silently where unsupported.
   - The sound chip: on the first tap, "🔊 Turn the sound on?" once, if the
     sound is off and the player never chose (remembered in this browser).
   - Screen changes: the View Transitions API where supported (CSS), a
     short fade otherwise (css/game-ui.css "6"). */
(function () {
  'use strict';
  var root = window;
  var T = function (k, o) { return root.t ? root.t(k, o) : k; };
  var reduced = function () {
    return !!(root.matchMedia && root.matchMedia('(prefers-reduced-motion: reduce)').matches);
  };
  function store(k, v) {
    try { if (v === undefined) return localStorage.getItem(k); localStorage.setItem(k, v); } catch (e) { return null; }
    return null;
  }

  /* ── Haptics ──────────────────────────────────────────────────────────── */
  function hapticsOn() { return (root.CHK_SOUND_PREF || {}).vibrate !== false; }
  function haptic(ms) {
    if (!hapticsOn()) return;
    try { if (typeof navigator.vibrate === 'function') navigator.vibrate(ms || 10); } catch (e) { /* unsupported */ }
  }
  var PRESS = '.lobby-btn, .btn-gold, .m-play-btn, .m-tile, .btn-deal, .btn-secondary, .btn-play-card, ' +
              '.fv-yes, .qc-match-btn, .btn-lobby-join, .btn-rematch, .res-btn, .hud-icon-btn, .seg-btn';
  document.addEventListener('pointerdown', function (e) {
    var b = e.target && e.target.closest && e.target.closest(PRESS);
    if (b && !b.disabled) haptic(10);
  }, { passive: true });

  /* ── Count-up ─────────────────────────────────────────────────────────── */
  function fmt(n, el) {
    var lang = document.documentElement.lang || 'en';
    var s = Math.round(n).toLocaleString(lang === 'ar-TN' ? 'fr' : lang);   // Western digits, as the rest of the page
    return (el && el.getAttribute('data-countup-suffix')) ? s + el.getAttribute('data-countup-suffix') : s;
  }
  function countUp(el, to, opts) {
    if (!el) return;
    opts = opts || {};
    var from = typeof opts.from === 'number' ? opts.from : 0;
    to = Number(to);
    if (!isFinite(to)) return;
    if (reduced() || to === from) { el.textContent = fmt(to, el); return; }
    var ms = opts.ms || Math.min(600, 400 + Math.abs(to - from) * 4);
    var t0 = null;
    el.classList.add('is-counting');
    function step(ts) {
      if (t0 === null) t0 = ts;
      var p = Math.min(1, (ts - t0) / ms);
      var k = 1 - Math.pow(1 - p, 3);                       // ease out
      el.textContent = fmt(from + (to - from) * k, el);
      if (p < 1) root.requestAnimationFrame(step);
      else { el.classList.remove('is-counting'); if (opts.done) opts.done(); }
    }
    el.textContent = fmt(from, el);
    root.requestAnimationFrame(step);
  }
  function wireCountUps() {
    var els = [].slice.call(document.querySelectorAll('[data-countup]'));
    if (!els.length) return;
    var run = function (el) {
      if (el._counted) return;
      el._counted = true;
      countUp(el, parseFloat(el.getAttribute('data-countup')));
    };
    if (!('IntersectionObserver' in root)) { els.forEach(run); return; }
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (en) { if (en.isIntersecting) { run(en.target); io.unobserve(en.target); } });
    }, { threshold: 0.4 });
    els.forEach(function (el) { io.observe(el); });
  }

  /* ── Confetti: a canvas, drawn with transforms; gold and cream only, under 1 s */
  var COLORS = ['#d4af37', '#e3c766', '#f3ead7', '#b8962e'];
  function confetti(canvas) {
    var ctx = canvas.getContext && canvas.getContext('2d');
    if (!ctx || reduced()) return function () {};
    var dpr = Math.min(2, root.devicePixelRatio || 1);
    var W = canvas.clientWidth, H = canvas.clientHeight;
    canvas.width = W * dpr; canvas.height = H * dpr;
    var bits = [];
    for (var i = 0; i < 70; i++) {
      var a = -Math.PI / 2 + (Math.random() - 0.5) * 1.6;
      var v = (0.55 + Math.random() * 0.6) * Math.min(W, 700) / 600;
      bits.push({ x: W / 2, y: H * 0.42, vx: Math.cos(a) * v * 11, vy: Math.sin(a) * v * 14,
                  r: Math.random() * 6.28, vr: (Math.random() - 0.5) * 0.35,
                  w: 6 + Math.random() * 6, h: 3 + Math.random() * 4, c: COLORS[i % COLORS.length] });
    }
    var start = null, raf = 0, LIFE = 950;
    function frame(ts) {
      if (start === null) start = ts;
      var age = ts - start;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, W, H);
      ctx.globalAlpha = Math.max(0, 1 - Math.max(0, age - LIFE * 0.5) / (LIFE * 0.5));
      bits.forEach(function (b) {
        b.vy += 0.35; b.vx *= 0.985; b.x += b.vx; b.y += b.vy; b.r += b.vr;
        ctx.setTransform(dpr, 0, 0, dpr, b.x * dpr, b.y * dpr);
        ctx.rotate(b.r);
        ctx.fillStyle = b.c;
        ctx.fillRect(-b.w / 2, -b.h / 2, b.w, b.h);
      });
      if (age < LIFE) raf = root.requestAnimationFrame(frame);
      else ctx.clearRect(0, 0, canvas.width, canvas.height);
    }
    raf = root.requestAnimationFrame(frame);
    return function () { root.cancelAnimationFrame(raf); };
  }

  /* ── The reward moment ────────────────────────────────────────────────── */
  var queue = [], showing = false;
  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return '&#' + c.charCodeAt(0) + ';'; }); }
  function show(o) {
    if (showing) { queue.push(o); return; }
    showing = true;
    var icon = o.icon && root.CHK_EMOJI && root.CHK_EMOJI[o.icon];
    var el = document.createElement('div');
    el.className = 'reward-moment';
    el.setAttribute('role', 'dialog');
    el.setAttribute('aria-modal', 'true');
    el.setAttribute('aria-labelledby', 'reward-moment-title');
    el.innerHTML = '<canvas class="reward-confetti" aria-hidden="true"></canvas>'
      + '<div class="reward-card">'
      + (icon ? '<img class="reward-icon" src="' + esc(icon) + '" alt="" width="112" height="112">' : '')
      + '<p class="reward-kicker">' + esc(o.kicker || '') + '</p>'
      + '<h2 class="reward-title" id="reward-moment-title">' + esc(o.title) + '</h2>'
      + (o.reward ? '<p class="reward-prize">' + esc(o.reward) + '</p>' : '')
      + '<button type="button" class="btn-gold reward-ok">' + esc(T('reward.ok')) + '</button>'
      + '<p class="reward-skip">' + esc(T('reward.tap_to_skip')) + '</p>'
      + '</div>';
    document.body.appendChild(el);
    var stop = function () {};
    var prevFocus = document.activeElement;
    var closed = false;
    function close() {
      if (closed) return;
      closed = true;
      stop();
      el.classList.add('is-leaving');
      setTimeout(function () {
        el.remove();
        showing = false;
        if (prevFocus && prevFocus.focus) { try { prevFocus.focus(); } catch (e) { /* gone */ } }
        if (queue.length) show(queue.shift());
      }, reduced() ? 0 : 180);
    }
    el.addEventListener('click', close);                 // tap anywhere to skip
    el.addEventListener('keydown', function (e) { if (e.key === 'Escape' || e.key === 'Enter') { e.preventDefault(); close(); } });
    root.requestAnimationFrame(function () {
      el.classList.add('is-in');
      stop = confetti(el.querySelector('.reward-confetti'));
      var ok = el.querySelector('.reward-ok');
      if (ok) ok.focus();
    });
    haptic(30);
    if (root.ChkAudio && root.ChkAudio.play) { try { root.ChkAudio.play('chkobba'); } catch (e) { /* no sound */ } }
  }

  var GOAL_ICON = { win: 'trophy', chkobba: 'chkobba', haya: 'haya' };   // as on the home page

  /* What changed since this browser last saw the player's record. */
  function checkRewards() {
    var me = root.CHK_ME;
    if (!me || !me.id || document.body.classList.contains('session-game')) return;
    var key = 'chk_me_seen_' + me.id;
    var before = null;
    try { before = JSON.parse(store(key) || 'null'); } catch (e) { before = null; }
    store(key, JSON.stringify({ level: me.level, goals: me.goals, founder: me.founder }));
    if (!before) return;                                 // first time here: nothing to celebrate yet
    if (me.founder && !before.founder) {
      show({ icon: 'founder', kicker: T('reward.founder_kicker'), title: T('reward.founder_title'),
             reward: T('reward.founder_prize', { xp: me.founder_xp }) });
    }
    (me.goals || []).forEach(function (g) {
      if ((before.goals || []).indexOf(g) === -1) {
        show({ icon: GOAL_ICON[g] || 'goals', kicker: T('reward.goal_kicker'), title: T('goals.' + g),
               reward: T('goals.reward', { xp: me.goal_xp || 0 }) });
      }
    });
    if (me.level > (before.level || 0)) {
      show({ icon: 'xp', kicker: T('reward.level_kicker'), title: T('reward.level_title', { level: me.level }),
             reward: T('reward.level_prize') });
    }
  }

  /* ── The sound chip ───────────────────────────────────────────────────── */
  function soundChip() {
    var A = root.ChkAudio;
    if (!A || !A.undecided || !A.undecided() || store('chk_sound_chip')) return;
    store('chk_sound_chip', '1');
    var chip = document.createElement('div');
    chip.className = 'sound-chip';
    chip.setAttribute('role', 'status');
    var icons = root.CHK_ICONS;   /* the flat icon sprite (partials/emoji.html icon) */
    chip.innerHTML = '<button type="button" class="sound-chip-yes">'
      + (icons ? '<svg class="uic" width="22" height="22" aria-hidden="true"><use href="' + esc(icons) + '#i-sound-on"/></svg>' : '')
      + '<span>' + esc(T('sound.chip')) + '</span></button>'
      + '<button type="button" class="sound-chip-no" aria-label="' + esc(T('common.close')) + '">×</button>';
    document.body.appendChild(chip);
    var done = function () { chip.classList.add('is-leaving'); setTimeout(function () { chip.remove(); }, 200); };
    chip.querySelector('.sound-chip-yes').addEventListener('click', function () {
      try { A.enableAll(); } catch (e) { /* no audio */ }            // music and effects, both on
      done();
    });
    chip.querySelector('.sound-chip-no').addEventListener('click', function () {
      try { A.setMusic(false); A.setEffects(false); } catch (e) { /* no audio */ }   // a choice too: stays off
      done();
    });
    setTimeout(done, 10000);
  }
  function onFirstTap() {
    document.removeEventListener('pointerdown', onFirstTap, true);
    setTimeout(soundChip, 50);
  }

  /* ── The results screen (partials/results_hero.html) ──────────────────
     fill({outcome, my, opp, oppLabel, feats}): the 2v2 pages, which end
     without a reload. The XP of this game: 10, 20 more for a win, 50 per
     first goal reached (services/stats.py level); where the page's record
     does not count the game yet (data-xp-in="0"), the level shown moves. */
  function levelOf(xp) {
    var lvl = Math.floor(Math.sqrt(xp / 25)) + 1;
    var lo = 25 * (lvl - 1) * (lvl - 1), hi = 25 * lvl * lvl;
    return { level: lvl, progress: Math.round(100 * (xp - lo) / (hi - lo)) };
  }
  function fillResults(o) {
    var hero = document.getElementById('res-hero');
    if (!hero) return;
    o = o || {};
    if (o.outcome) hero.setAttribute('data-outcome', o.outcome);
    var outcome = hero.getAttribute('data-outcome');
    var my = document.getElementById('res-my'), opp = document.getElementById('res-opp');
    if (o.oppLabel) document.getElementById('res-opp-label').textContent = o.oppLabel;
    var f = o.feats || {};
    if (o.feats) {
      var ul = document.getElementById('res-highlights'), html = '';
      var em = function (k) { var u = root.CHK_EMOJI && root.CHK_EMOJI[k]; return u ? '<img class="emoji3d" src="' + esc(u) + '" alt="" width="28" height="28">' : ''; };
      if (f.chk) html += '<li class="res-hl">' + em('chkobba') + '<b>' + f.chk + '</b> ' + esc(T('results.chkobbas', { count: f.chk })) + '</li>';
      if (f.haya) html += '<li class="res-hl">' + em('haya') + esc(T('results.haya')) + '</li>';
      ul.innerHTML = html;
    }
    var win = outcome === 'win';
    var gain = 10 + (win ? 20 : 0);
    var me = root.CHK_ME || {}, goals = me.goals || [];
    var inPage = hero.getAttribute('data-xp-in') === '1';
    if (!inPage) {
      [['win', win], ['chkobba', f.chk > 0], ['haya', f.haya > 0]].forEach(function (g) {
        if (g[1] && goals.indexOf(g[0]) === -1) gain += me.goal_xp || 50;
      });
      var now = levelOf((parseInt(hero.getAttribute('data-xp'), 10) || 0) + gain);
      document.getElementById('res-level').textContent = T('account.level_short', { level: now.level });
      var bar = document.getElementById('res-bar');
      bar.style.width = now.progress + '%';
      bar.parentNode.setAttribute('aria-valuenow', String(now.progress));
      bar.style.animation = 'none'; void bar.offsetWidth; bar.style.animation = '';   // fill again
    }
    var g = document.getElementById('res-gain');
    g.hidden = false;
    g.textContent = '+' + gain + ' XP';
    countUp(my, typeof o.my === 'number' ? o.my : parseFloat(my.getAttribute('data-countup')));
    countUp(opp, typeof o.opp === 'number' ? o.opp : parseFloat(opp.getAttribute('data-countup')));
    my._counted = opp._counted = true;
    haptic(win ? 30 : 10);
  }

  function init() {
    var hero = document.getElementById('res-hero');
    if (hero && hero.getAttribute('data-outcome')) fillResults({});   // a page shown after the match
    wireCountUps();
    setTimeout(checkRewards, 350);
    document.addEventListener('pointerdown', onFirstTap, true);
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init); else init();
  root.ChkJuice = { countUp: countUp, haptic: haptic, confetti: confetti };
  root.ChkReward = { show: show, check: checkRewards };
  root.ChkResults = { fill: fillResults, levelOf: levelOf };
})();
