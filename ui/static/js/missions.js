/* The daily missions and the weekly chest (partials/missions.html,
   services/missions.py): claim a mission, use the free change, open the chest.
   The server decides everything; this only sends the tap and shows the answer
   (the full-screen reward moment of js/game-juice.js, then the page's two
   cards are fetched again so what you see is what the server holds). */
(function () {
  'use strict';
  var busy = false;

  function csrf() { var m = document.querySelector('meta[name="csrf-token"]'); return m ? m.content : ''; }

  function post(url, body) {
    body = body || {};
    body._csrf_token = csrf();
    return fetch(url, { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body) }).then(function (r) { return r.json().catch(function () { return { ok: false }; }); });
  }

  /* The two cards again, from the server (the same markup as the first render). */
  function refresh() {
    return fetch(location.pathname, { credentials: 'same-origin', headers: { 'X-Requested-With': 'fetch' } })
      .then(function (r) { return r.text(); })
      .then(function (html) {
        var doc = new DOMParser().parseFromString(html, 'text/html');
        ['missions', 'chest'].forEach(function (id) {
          var fresh = doc.getElementById(id), old = document.getElementById(id);
          if (fresh && old) old.replaceWith(fresh);
        });
        var dot = document.querySelector('.tabbar [data-tab="goals"] .tab-dot');
        var theirs = doc.querySelector('.tabbar [data-tab="goals"] .tab-dot');
        if (dot && theirs) dot.hidden = theirs.hidden;
        tick();
      })
      .catch(function () { /* the next visit shows it */ });
  }

  function fail(d) {
    var code = d && d.error;
    alert(ChkI18n.err(code === 'rate_limited' ? 'rate_limited' : (code || 'generic')));
  }

  function run(btn, url, body, done) {
    if (busy) return;
    busy = true; btn.disabled = true;
    post(url, body).then(function (d) {
      busy = false;
      if (d && d.ok) { done(d); } else { btn.disabled = false; fail(d); refresh(); }
    }).catch(function () { busy = false; btn.disabled = false; alert(ChkI18n.err('network')); });
  }

  document.addEventListener('click', function (e) {
    var b = e.target.closest('[data-mission-claim]');
    if (b) {
      var li = b.closest('[data-slot]');
      run(b, '/api/missions/claim', { slot: +li.getAttribute('data-slot') }, function (d) {
        if (!d.already && window.ChkReward) {
          ChkReward.show({ icon: 'goals', kicker: t('missions.reward_kicker'), title: t('missions.m.' + d.mission),
                           reward: t('missions.xp', { xp: d.xp }) });
        }
        refresh();
      });
      return;
    }
    b = e.target.closest('[data-mission-change]');
    if (b) {
      run(b, '/api/missions/change', { slot: +b.closest('[data-slot]').getAttribute('data-slot') }, refresh);
      return;
    }
    b = e.target.closest('[data-chest-open]');
    if (b) {
      run(b, '/api/missions/chest', {}, function (d) {
        if (!d.already && window.ChkReward) {
          ChkReward.show({ icon: 'gift', kicker: t('missions.chest_kicker'), title: t('missions.chest_reward_title'),
                          reward: t('missions.chest_prize', { xp: d.xp, item: t('badges.' + d.item) }) });
        }
        refresh();
      });
    }
  });

  /* "New missions in 5h 12min": counted down on the page, the page reloads at zero. */
  var timer = 0;
  function tick() {
    var els = document.querySelectorAll('[data-left]');
    var t0 = Date.now();
    els.forEach(function (el) {
      if (!el.hasAttribute('data-t0')) { el.setAttribute('data-t0', t0); }
    });
    if (timer) return;
    timer = setInterval(function () {
      document.querySelectorAll('[data-left]').forEach(function (el) {
        var left = Math.max(0, (+el.getAttribute('data-left')) - Math.floor((Date.now() - (+el.getAttribute('data-t0'))) / 1000));
        if (left === 0) { location.reload(); return; }
        el.textContent = t(el.getAttribute('data-key'), { time: t('missions.left_hm', { h: Math.floor(left / 3600), m: Math.floor(left % 3600 / 60) }) });
      });
    }, 30000);
  }
  tick();
})();
