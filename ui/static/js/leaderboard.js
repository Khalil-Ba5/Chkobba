/* The leaderboard page: the countdown to the weekly reset (Monday 00:00,
   Tunis time; the server gives the seconds left, so the phone's clock does
   not matter) and the Players / Cities tabs. */
(function () {
  'use strict';
  var el = document.querySelector('[data-lb-countdown]');
  if (el) {
    var end = Date.now() + 1000 * (parseInt(el.getAttribute('data-reset-s'), 10) || 0);
    var tick = function () {
      var s = Math.max(0, Math.round((end - Date.now()) / 1000));
      if (s === 0) { location.reload(); return; }
      var d = Math.floor(s / 86400), h = Math.floor(s % 86400 / 3600), m = Math.floor(s % 3600 / 60);
      el.textContent = t('lb.reset_in', { time: d ? t('lb.left_dh', { d: d, h: h }) : t('lb.left_hm', { h: h, m: m }) });
    };
    setInterval(tick, 30000);
  }
  document.querySelectorAll('[data-lb-tab]').forEach(function (b) {
    b.addEventListener('click', function () {
      var key = b.getAttribute('data-lb-tab');
      document.querySelectorAll('[data-lb-tab]').forEach(function (x) { x.setAttribute('aria-selected', String(x === b)); });
      document.querySelectorAll('[data-lb-panel]').forEach(function (p) { p.hidden = p.getAttribute('data-lb-panel') !== key; });
      try { history.replaceState(null, '', key === 'cities' ? '#villes' : location.pathname); } catch (_e) {}
    });
  });
  if (location.hash === '#villes') {
    var c = document.querySelector('[data-lb-tab="cities"]'); if (c) c.click();
  }
})();
