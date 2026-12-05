/* Page texts: i18next over /locales/<lang>.json (loaded by /i18n/<lang>.js
   as window.CHK_I18N, before this file).

   t(key, params)    the text of key; plurals come from params.count
   ChkI18n.tx(msg)   a server message: {key, params} or a key string
   ChkI18n.err(code) an error code from the server ("room_not_found" …)

   Numbers are inserted as they are (String(n)), so every language shows the
   Western digits 0-9. Never build a sentence from pieces: add a key. */
(function () {
  'use strict';
  var cfg = window.CHK_I18N || { lng: 'en', dir: 'ltr', res: { en: {} } };
  var resources = {};
  Object.keys(cfg.res || {}).forEach(function (l) { resources[l] = { translation: cfg.res[l] }; });

  window.i18next.init({
    lng: cfg.lng,
    fallbackLng: 'en',
    resources: resources,
    initAsync: false,                 // resources are inline: ready at once
    interpolation: { escapeValue: false },   // callers use textContent or escape
    nsSeparator: false,
    returnNull: false,
    returnEmptyString: false
  });

  /* In right-to-left text a Latin name or a card code ("Yasmine", "K♣")
     next to digits can come out in the wrong order: each text parameter is
     isolated (U+2068 … U+2069) so it keeps its own direction. */
  var RTL = cfg.dir === 'rtl';
  function isolate(params) {
    if (!RTL || !params) return params;
    var out = {};
    Object.keys(params).forEach(function (k) {
      var v = params[k];
      out[k] = (typeof v === 'string' && v && k !== 'defaultValue') ? '\u2068' + v + '\u2069' : v;
    });
    return out;
  }
  function t(key, params) { return window.i18next.t(key, isolate(params)); }

  function tx(msg) {
    if (!msg) return '';
    if (typeof msg === 'string') return t(msg);
    return t(msg.key, msg.params || {});
  }

  function err(code) {
    if (!code) return t('errors.generic');
    return t('errors.' + code, { defaultValue: t('errors.generic') });
  }

  function csrf() {
    var m = document.querySelector('meta[name="csrf-token"]');
    if (m) return m.getAttribute('content');
    var i = document.querySelector('input[name="_csrf_token"]');
    return i ? i.value : '';
  }

  /* Save the language (profile + cookie + this browser) and reload. */
  function setLanguage(lang) {
    try { localStorage.setItem('chk_lang', lang); } catch (_e) {}
    return fetch('/api/profile/locale', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ locale: lang, _csrf_token: csrf() })
    }).then(function () { window.location.reload(); },
            function () { window.location.reload(); });
  }

  window.ChkI18n = { t: t, tx: tx, err: err, lang: cfg.lng, dir: cfg.dir, setLanguage: setLanguage };
  window.t = t;

  /* The server only knows the cookie and the profile; a guest who chose a
     language in this browser before (localStorage) but lost the cookie gets
     it back here. */
  try {
    var saved = localStorage.getItem('chk_lang');
    if (saved && saved !== cfg.lng && !document.cookie.match(/(?:^|; )chk_lang=/) &&
        !sessionStorage.getItem('chk_lang_restored')) {
      sessionStorage.setItem('chk_lang_restored', '1');   // once per tab, never a reload loop
      setLanguage(saved);
    }
  } catch (_e) {}
})();
