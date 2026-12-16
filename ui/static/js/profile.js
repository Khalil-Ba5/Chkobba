/* The profile page (profile.html): the summary toggle (all / online / vs
   bots), the settings (dates: js/dates.js), and
   "Delete my account" (typed DELETE, then POST /api/account/delete). */
(function () {
  'use strict';
  var doc = document;
  function $(id) { return doc.getElementById(id); }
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

  // ── This week / All time (the big tiles) ──
  var perBtns = doc.querySelectorAll('[data-period]');
  perBtns.forEach(function (b) {
    b.addEventListener('click', function () {
      var p = b.dataset.period;
      perBtns.forEach(function (x) { var on = x === b; x.classList.toggle('on', on); x.setAttribute('aria-pressed', on ? 'true' : 'false'); });
      doc.querySelectorAll('#profile-period dd[data-pkey]').forEach(function (dd) {
        var s = dd.querySelector('span'); if (s) s.textContent = dd.getAttribute('data-' + p);
      });
      var note = doc.querySelector('[data-period-note]'); if (note) note.hidden = p !== 'week';
    });
  });

  // ── Player number: copy (digits only; the add field takes it with or without spaces) ──
  var numCopy = $('pf-number-copy'), numDone = $('pf-number-done');
  if (numCopy) numCopy.addEventListener('click', function () {
    var n = numCopy.dataset.number;
    function done() { numDone.hidden = false; setTimeout(function () { numDone.hidden = true; }, 2000); }
    if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(n).then(done, function () { window.prompt('', n); });
    else window.prompt('', n);
  });

  // ── Blocked players: unblock ──
  var blockedList = $('blocked-list');
  if (blockedList) blockedList.addEventListener('click', function (e) {
    var b = e.target.closest('.js-unblock');
    if (!b) return;
    b.disabled = true;
    post('/api/blocks/remove', { guest_id: b.dataset.guestId }).then(function (d) {
      if (!d.ok) { b.disabled = false; return; }
      var li = b.closest('li');
      if (li) li.remove();
      if (!blockedList.children.length) $('blocked-empty').hidden = false;
    }, function () { b.disabled = false; });
  });

  // Dates (Today / Yesterday / the date): js/dates.js.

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
  // Turn cues (js/turn-ui.js): the input names its player_prefs entry.
  document.querySelectorAll('.set-switch[data-pref]').forEach(function (sw) {
    sw.addEventListener('change', function () {
      var body = { value: sw.checked ? 'on' : 'off' };
      body.key = sw.getAttribute('data-pref');
      post('/api/prefs', body);
      // This page follows at once (Vibrations: js/game-juice.js, js/turn-ui.js).
      var cues = { turn_vibrate: 'vibrate', turn_ticks: 'ticks' };
      if (cues[body.key]) {
        window.CHK_SOUND_PREF = window.CHK_SOUND_PREF || {};
        window.CHK_SOUND_PREF[cues[body.key]] = sw.checked;
        if (sw.checked && body.key === 'turn_vibrate' && window.ChkJuice) window.ChkJuice.haptic(10);
      }
    });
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
