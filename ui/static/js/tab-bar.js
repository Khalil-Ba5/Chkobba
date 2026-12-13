/* The phone tab bar's dot on "Goals": a goal reached since this browser last
   opened the Goals page. window.CHK_ME (partials/game_ui_head.html) has the
   player's reached goals; keyed by the public player number. */
(function () {
  'use strict';
  var me = window.CHK_ME, bar = document.getElementById('tabbar');
  if (!me || !bar) return;
  var key = 'chk_goals_seen:' + me.id, seen = null;
  try { seen = JSON.parse(localStorage.getItem(key)); } catch (_e) {}
  var onGoals = !!bar.querySelector('[data-tab="goals"][aria-current]');
  var news = !!seen && me.goals.some(function (g) { return seen.indexOf(g) < 0; });
  // First look on this browser: what is already reached is not news.
  if (!seen || onGoals) { try { localStorage.setItem(key, JSON.stringify(me.goals)); } catch (_e) {} }
  var dot = bar.querySelector('.tab-dot');
  if (dot) dot.hidden = onGoals || !news;
})();
