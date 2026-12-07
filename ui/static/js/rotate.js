/* The "turn your phone upright" screen (css/rotate.css decides when it shows).
   It only covers the page: nothing is paused or disconnected. */
(function () {
  'use strict';
  function t(k) { return window.ChkI18n ? window.ChkI18n.t(k) : k; }
  function add() {
    if (document.getElementById('chk-rotate')) return;
    var el = document.createElement('div');
    el.id = 'chk-rotate';
    el.setAttribute('role', 'alert');
    el.innerHTML =
      '<svg viewBox="0 0 64 64" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="3" ' +
      'stroke-linecap="round" stroke-linejoin="round"><rect x="19" y="6" width="26" height="46" rx="5"/>' +
      '<line x1="29" y1="45" x2="35" y2="45"/><path d="M52 20a22 22 0 0 1 4 12"/><polyline points="58 26 56 32 50 30"/></svg>' +
      '<h2></h2><p></p>';
    el.querySelector('h2').textContent = t('rotate.title');
    el.querySelector('p').textContent = t('rotate.body');
    document.body.appendChild(el);
    var mq = window.matchMedia('(orientation: landscape) and (max-height: 500px) and (hover: none) and (pointer: coarse)');
    function sync() { document.documentElement.classList.toggle('chk-rotated', mq.matches); }
    sync();
    if (mq.addEventListener) mq.addEventListener('change', sync); else if (mq.addListener) mq.addListener(sync);
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', add); else add();
})();
