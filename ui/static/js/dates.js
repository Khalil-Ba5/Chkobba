/* Dates in the player's own time zone and language (profile history, home
   "Recent games"): <time class="js-day" datetime="ISO"> becomes Today /
   Yesterday / "7 Dec" (the year only when it is not this one);
   <time class="js-date"> always shows the full date. The server already wrote
   the same words in UTC, for a page without scripts. */
(function () {
  'use strict';
  var doc = document;
  function lang() { return doc.documentElement.lang || 'en'; }
  function dayStart(d) { return new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime(); }
  function fmtDate(d, withYear) {
    try {
      return d.toLocaleDateString(lang(), withYear ? { day: 'numeric', month: 'short', year: 'numeric' } : { day: 'numeric', month: 'short' });
    } catch (e) { return d.toISOString().slice(0, 10); }
  }
  function tr(k, fb) { return (typeof window.t === 'function') ? window.t(k) : fb; }
  function relabel(root) {
    var now = new Date();
    (root || doc).querySelectorAll('time.js-day').forEach(function (el) {
      var d = new Date(el.getAttribute('datetime'));
      if (isNaN(d)) return;
      var gap = Math.round((dayStart(now) - dayStart(d)) / 86400000);
      el.textContent = gap === 0 ? tr('history.today', 'Today') : gap === 1 ? tr('history.yesterday', 'Yesterday')
        : fmtDate(d, d.getFullYear() !== now.getFullYear());
      el.title = d.toLocaleString(lang());
    });
    (root || doc).querySelectorAll('time.js-date').forEach(function (el) {
      var d = new Date(el.getAttribute('datetime'));
      if (!isNaN(d)) el.textContent = fmtDate(d, true);
    });
  }
  window.ChkDates = { relabel: relabel, dayStart: dayStart };
  if (doc.readyState === 'loading') doc.addEventListener('DOMContentLoaded', function () { relabel(); });
  else relabel();
})();
