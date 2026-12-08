/* Saved accounts on the page (window.ChkAccount; ui/accounts.py).

   - Profile → Account: unlink a sign-in method, use the stored photo or not.
   - After a sign-in: the photo choice ("Use my photo" / "Keep my current
     picture", the second is the default and has the focus).
   Errors are shown in the player's language (errors.<code>). */
(function () {
  'use strict';
  var doc = document;
  function $(id) { return doc.getElementById(id); }
  function csrf() { var m = doc.querySelector('meta[name="csrf-token"]'); return m ? m.content : ''; }
  function post(url, body) {
    body = body || {};
    body._csrf_token = csrf();
    return fetch(url, { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body) }).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (d) { d._status = r.status; return d; });
    });
  }
  function errText(code) {
    return (window.ChkI18n && ChkI18n.err) ? ChkI18n.err(code || 'generic') : (code || 'error');
  }
  function showErr(el, code) { if (!el) return; el.textContent = errText(code); el.hidden = false; }
  function openDialog(d) { if (!d) return; if (d.showModal) { if (!d.open) d.showModal(); } else d.setAttribute('open', ''); }
  function closeDialog(d) { if (!d) return; if (d.close) d.close(); else d.removeAttribute('open'); }
  function setAvatars(url) {
    if (!url) return;
    doc.querySelectorAll('.human-avatar-slot img, .avatar-hs img, img.hs-avatar-img').forEach(function (img) { img.src = url; });
  }

  // ── Profile → Account ──
  var acctErr = $('acct-error');
  doc.querySelectorAll('.js-unlink').forEach(function (b) {
    b.addEventListener('click', function () {
      if (b.disabled) return;
      b.disabled = true;
      post('/api/account/unlink', { method: b.getAttribute('data-method') }).then(function (d) {
        if (d.ok) { location.reload(); return; }
        b.disabled = false; showErr(acctErr, d.error);
      }).catch(function () { b.disabled = false; showErr(acctErr, 'network'); });
    });
  });
  doc.querySelectorAll('.js-photo-toggle').forEach(function (b) {
    b.addEventListener('click', function () {
      b.disabled = true;
      post('/api/account/photo', { choice: b.getAttribute('data-choice') }).then(function (d) {
        if (d.ok) { location.reload(); return; }
        b.disabled = false; showErr(acctErr, d.error);
      }).catch(function () { b.disabled = false; showErr(acctErr, 'network'); });
    });
  });

  // ── The photo choice after a sign-in ──
  var photoDlg = $('photo-choice');
  if (photoDlg) {
    var keep = $('photo-keep'), use = $('photo-use'), perr = $('photo-error');
    function answer(choice, btn) {
      keep.disabled = use.disabled = true;
      post('/api/account/photo', { choice: choice }).then(function (d) {
        keep.disabled = use.disabled = false;
        if (!d.ok) { showErr(perr, d.error); return; }
        setAvatars(d.avatar_url);
        closeDialog(photoDlg);
        if (choice === 'use') location.reload();
      }).catch(function () { keep.disabled = use.disabled = false; showErr(perr, 'network'); });
    }
    keep.addEventListener('click', function () { answer('keep', keep); });
    use.addEventListener('click', function () { answer('use', use); });
    photoDlg.addEventListener('cancel', function (e) { e.preventDefault(); answer('keep', keep); });   // Escape = keep
    openDialog(photoDlg);
    keep.focus();
  }

  // ── Back from Google / Facebook: ?account=<status> says how it went ──
  var FLASH = ['linked', 'already', 'taken', 'other_linked', 'cancelled', 'failed', 'unavailable', 'rate_limited',
               'signed_in', 'merged', 'kept', 'switched', 'deleted'];
  function flash(status) {
    if (FLASH.indexOf(status) < 0 || !window.ChkI18n) return;
    var el = doc.createElement('div');
    el.className = 'acct-flash' + (/^(linked|already|signed_in|merged|kept|switched)$/.test(status) ? ' ok' : '');
    el.setAttribute('role', 'status');
    el.textContent = ChkI18n.t('account.flash.' + status);
    doc.body.appendChild(el);
    setTimeout(function () { el.classList.add('out'); }, 5000);
    setTimeout(function () { el.remove(); }, 5600);
  }
  try {
    var q = new URLSearchParams(location.search), st = q.get('account');
    if (st) {
      q.delete('account');
      history.replaceState(null, '', location.pathname + (q.toString() ? '?' + q : '') + location.hash);
      flash(st);
    }
  } catch (e) {}

  window.ChkAccount = { flash: flash, post: post, openDialog: openDialog, closeDialog: closeDialog, showErr: showErr };
})();
