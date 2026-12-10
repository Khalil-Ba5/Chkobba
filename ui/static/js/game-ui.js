/* Game UI (branch game-ui): the phone HUD's live bits.
   - The connection dot outside games: the browser's online state (games
     keep theirs from js/socket-client.js).
   - The Friends badge: +1 when a request arrives (partials/friend_social.html
     fires "chk:friend-request"); the server renders the true count on every page.
   Later parts add the juice here (count-ups, reward moment, haptics). */
(function () {
  'use strict';
  var T = function (k, o) { return window.t ? window.t(k, o) : k; };

  function setDots() {
    if (document.body.classList.contains('session-game')) return;
    var on = navigator.onLine !== false;
    document.querySelectorAll('.has-phud .conn-dot').forEach(function (d) {
      d.classList.toggle('connected', on);
      d.classList.toggle('disconnected', !on);
      d.classList.remove('reconnecting');
      var label = T(on ? 'connection.connected' : 'connection.disconnected');
      d.setAttribute('aria-label', label); d.setAttribute('title', label);
    });
  }

  function bumpFriends(delta) {
    var b = document.getElementById('phud-friends-count');
    if (!b) return;
    var n = Math.max(0, (parseInt(b.getAttribute('data-count'), 10) || 0) + delta);
    b.setAttribute('data-count', String(n));
    b.textContent = n < 10 ? String(n) : '9+';
    b.hidden = n === 0;
    var link = document.getElementById('phud-friends');
    if (link) link.setAttribute('aria-label', n ? T('hud.friends_label', { count: n }) : T('account.friends'));
  }

  function init() {
    setDots();
    window.addEventListener('online', setDots);
    window.addEventListener('offline', setDots);
    document.addEventListener('chk:friend-request', function () { bumpFriends(1); });
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init); else init();
  window.ChkGameUI = { bumpFriends: bumpFriends };
})();
