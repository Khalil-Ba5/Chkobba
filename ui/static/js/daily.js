/* The daily reward (partials/daily_reward.html, services/daily.py): the claim
   button wherever it shows, and the popup of the first home visit of the day
   (once per Tunis day in this browser; the server decides what can be claimed). */
(function () {
  'use strict';
  var pop = document.getElementById('daily-pop');

  function csrf() { var m = document.querySelector('meta[name="csrf-token"]'); return m ? m.content : ''; }
  function close() { if (pop) pop.hidden = true; }

  /* The full-screen reward moment of js/game-juice.js (the same as a goal, a mission, the chest). */
  function moment(d) {
    if (!window.ChkReward || d.already) return;
    ChkReward.show({ icon: 'gift', kicker: t('daily.popup_title'), title: t('daily.day', { n: d.day }),
                     reward: t('daily.claimed', { xp: d.xp }) });
    if (d.frame_new) {
      ChkReward.show({ icon: 'streak', kicker: t('daily.title'), title: t('daily.frame_won'), reward: t('badges.frame_mint') });
    }
  }

  function claimed(d) {
    document.querySelectorAll('[data-daily-claim]').forEach(function (b) { b.remove(); });
    document.querySelectorAll('[data-daily-result]').forEach(function (p) {
      p.textContent = t('daily.claimed', { xp: d.xp }) + (d.frame_new ? ' · ' + t('daily.frame_won') : '') +
        ' ' + t('daily.come_back', { n: d.day % 7 + 1 });
      p.hidden = false;
    });
    document.querySelectorAll('.daily-step[data-n="' + d.day + '"]').forEach(function (s) {
      s.classList.remove('is-next'); s.classList.add('is-done');
    });
    document.querySelectorAll('[data-daily-chip]').forEach(function (c) {
      c.classList.remove('is-ready'); c.removeAttribute('aria-label');
      var go = c.querySelector('.daily-chip-go'); if (go) go.remove();
      var txt = c.querySelector('.daily-chip-text'); if (txt) txt.textContent = t('daily.chip_done', { count: d.streak });
    });
    var dot = document.querySelector('.tabbar [data-tab="goals"] .tab-dot');
    // A reached mission not yet seen, or a chest to open (js/missions.js), keeps the dot lit.
    if (dot && !document.querySelector('[data-chest-open], .mission.is-new')) dot.hidden = true;
    close();
    moment(d);
  }

  document.addEventListener('click', function (e) {
    var b = e.target.closest('[data-daily-claim]');
    if (b && !b.disabled) {
      b.disabled = true;
      fetch('/api/daily/claim', { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ _csrf_token: csrf() }) })
        .then(function (r) { return r.json(); })
        .then(function (d) { if (d.ok) claimed(d); else { b.disabled = false; alert(ChkI18n.err(d.error)); } })
        .catch(function () { b.disabled = false; alert(ChkI18n.err('network')); });
      return;
    }
    if (e.target.closest('[data-daily-later]') || e.target === pop) close();
  });
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape') close(); });

  if (pop) {
    var key = 'chk_daily_pop', day = pop.getAttribute('data-today'), seen = null;
    try { seen = localStorage.getItem(key); localStorage.setItem(key, day); } catch (_e) {}
    // After any reward moment (a goal, a level: js/game-juice.js) has been closed: one thing at a time.
    var show = function () {
      if (document.querySelector('.reward-moment')) { setTimeout(show, 600); return; }
      pop.hidden = false;
      var go = pop.querySelector('[data-daily-claim]'); if (go) go.focus({ preventScroll: true });
    };
    if (seen !== day) setTimeout(show, 700);
  }
})();
