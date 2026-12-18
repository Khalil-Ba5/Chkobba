/* Decorative motion rests when nobody is looking: the page in the background
   (html.chk-away) pauses every endless animation (css/calm.css). While cards
   fly, js/chkobba-anim.js sets html.chk-flying, which pauses the small
   endless ones on the table so the card has the frame to itself. */
(function () {
  'use strict';
  var root = document.documentElement;
  function sync() { root.classList.toggle('chk-away', !!document.hidden); }
  document.addEventListener('visibilitychange', sync);
  window.addEventListener('pageshow', sync);
  window.addEventListener('pagehide', function () { root.classList.add('chk-away'); });
  sync();
})();
