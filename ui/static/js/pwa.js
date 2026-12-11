/* The installable app (REPORT.md "PWA"): registers the service worker
 * (/sw.js, ui/templates/pwa/sw.js). */
(function () {
  'use strict';
  var Pwa = window.ChkPwa = window.ChkPwa || {};

  Pwa.standalone = function () {
    return (window.matchMedia && window.matchMedia('(display-mode: standalone)').matches) ||
      window.navigator.standalone === true;
  };

  function register() {
    if (!('serviceWorker' in navigator)) return;
    navigator.serviceWorker.register('/sw.js', { scope: '/' }).then(function (reg) {
      Pwa.registration = reg;
      if (Pwa.onRegistered) Pwa.onRegistered(reg);
    }).catch(function () { /* no worker: the site works as before */ });
  }

  if (document.readyState === 'complete') register();
  else window.addEventListener('load', register);
})();
