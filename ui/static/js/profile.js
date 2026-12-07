/* The profile page (profile.html): the summary toggle (all / online / vs
   bots), dates in the player's own time zone and language, the settings, and
   "Delete my account" (typed DELETE, then POST /api/account/delete). */
(function () {
  'use strict';
  var doc = document;
  function $(id) { return doc.getElementById(id); }
  var lang = doc.documentElement.lang || 'en';
  function csrf() { var m = doc.querySelector('meta[name="csrf-token"]'); return m ? m.content : ''; }
  function post(url, body) {
    body._csrf_token = csrf();
    return fetch(url, { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body) }).then(function (r) { return r.json().then(function (d) { d._status = r.status; return d; }); });
  }

  // ── Summary toggle ──
  var sumBtns = doc.querySelectorAll('[data-sum]');
  sumBtns.forEach(function (b) {
    b.addEventListener('click', function () {
      var f = b.dataset.sum;
      sumBtns.forEach(function (x) { var on = x === b; x.classList.toggle('on', on); x.setAttribute('aria-pressed', on ? 'true' : 'false'); });
      doc.querySelectorAll('#profile-summary dd[data-key]').forEach(function (dd) { dd.textContent = dd.getAttribute('data-' + f); });
    });
  });

  // ── Dates: Today / Yesterday / the date, in the player's own time zone ──
  function dayStart(d) { return new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime(); }
  function fmtDate(d, withYear) {
    try {
      return d.toLocaleDateString(lang, withYear ? { day: 'numeric', month: 'short', year: 'numeric' } : { day: 'numeric', month: 'short' });
    } catch (e) { return d.toISOString().slice(0, 10); }
  }
  var now = new Date();
  doc.querySelectorAll('time.js-day').forEach(function (el) {
    var d = new Date(el.getAttribute('datetime'));
    if (isNaN(d)) return;
    var gap = Math.round((dayStart(now) - dayStart(d)) / 86400000);
    el.textContent = gap === 0 ? t('history.today') : gap === 1 ? t('history.yesterday')
      : fmtDate(d, d.getFullYear() !== now.getFullYear());
    el.title = d.toLocaleString(lang);
  });
  doc.querySelectorAll('time.js-date').forEach(function (el) {
    var d = new Date(el.getAttribute('datetime'));
    if (!isNaN(d)) el.textContent = fmtDate(d, true);
  });

  // ── Settings ──
  var A = window.ChkAudio;
  var snd = $('set-sound'), vol = $('set-volume');
  function paintSound() {
    if (!A) return;
    var s = A.settings();
    if (snd) snd.checked = !s.muted;
    if (vol) vol.value = s.volume;
  }
  if (A) {
    paintSound();
    window.addEventListener('chk-audio-change', paintSound);
    if (snd) snd.addEventListener('change', function () { A.setMuted(!snd.checked); });
    if (vol) vol.addEventListener('input', function () {
      A.setVolume(+vol.value);
      if (+vol.value > 0 && A.isMuted()) A.setMuted(false);
    });
  }
  var langSel = $('set-lang');
  if (langSel) langSel.addEventListener('change', function () {
    post('/api/profile/locale', { locale: langSel.value }).then(function () { location.reload(); });
  });
  var help = $('set-score-help');
  if (help) help.addEventListener('change', function () {
    var body = { value: help.checked ? 'on' : 'off' };
    body.key = 'score_help';                  // a player_prefs key, not a translation key
    post('/api/prefs', body);
  });

  // ── Delete my account: a dialog, then the word DELETE typed ──
  var dlg = $('delete-dialog'), word = $('delete-word'), go = $('delete-go'), err = $('delete-error');
  var open = $('delete-account-btn');
  if (dlg && open) {
    open.addEventListener('click', function () {
      word.value = ''; go.disabled = true; err.hidden = true;
      if (dlg.showModal) dlg.showModal(); else dlg.setAttribute('open', '');
      word.focus();
    });
    word.addEventListener('input', function () { go.disabled = word.value.trim() !== 'DELETE'; });
    $('delete-cancel').addEventListener('click', function () { dlg.close ? dlg.close() : dlg.removeAttribute('open'); });
    go.addEventListener('click', function () {
      go.disabled = true;
      post('/api/account/delete', { confirm: word.value.trim() }).then(function (d) {
        if (d.ok) { location.href = d.redirect || '/'; return; }
        err.textContent = (window.ChkI18n && ChkI18n.err) ? ChkI18n.err(d.error) : d.error;
        err.hidden = false; go.disabled = false;
      }).catch(function () { go.disabled = false; });
    });
  }
})();
