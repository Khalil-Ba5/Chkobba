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

  // Dialog buttons: [data-close] closes; [data-reload] also reloads the page.
  doc.querySelectorAll('dialog.acct-dialog [data-close]').forEach(function (b) {
    b.addEventListener('click', function () {
      closeDialog(b.closest('dialog'));
      if (b.hasAttribute('data-reload')) location.reload();
    });
  });
  function errIn(d, code) { showErr(d && d.querySelector('.form-error'), code); }

  // ── Recovery code: create, show again / renew (after a confirmation) ──
  var rShow = $('recovery-show'), rConfirm = $('recovery-confirm'), rUse = $('recovery-use');
  function showCode(code) {
    $('recovery-code').textContent = code;
    var copy = $('recovery-copy');
    copy.textContent = copy.getAttribute('data-label') || copy.textContent;
    openDialog(rShow);
  }
  function recovery(action, confirmed, moment) {
    return post('/api/account/recovery', { action: action, confirm: !!confirmed, moment: moment || '' }).then(function (d) {
      if (d.ok) { closeDialog(rConfirm); var sd = $('save-dialog'); if (sd && sd.open) closeDialog(sd); showCode(d.code); if (d.reward) flash('reward'); return; }
      if (rConfirm && rConfirm.open) errIn(rConfirm, d.error); else showErr(acctErr, d.error);
    }).catch(function () { showErr(acctErr, 'network'); });
  }
  doc.querySelectorAll('.js-recovery').forEach(function (b) {
    b.addEventListener('click', function () {
      var action = b.getAttribute('data-action');
      if (action === 'create') { recovery('create', false, b.getAttribute('data-moment')); return; }
      ['recovery-confirm-title', 'recovery-confirm-text', 'recovery-confirm-go'].forEach(function (id) {
        $(id).textContent = $(id).getAttribute('data-' + action);
      });
      rConfirm.querySelector('.form-error').hidden = true;
      $('recovery-confirm-go').onclick = function () { recovery(action, true); };
      openDialog(rConfirm);
    });
  });
  if (rShow) {
    var copyBtn = $('recovery-copy');
    copyBtn.setAttribute('data-label', copyBtn.textContent);
    copyBtn.addEventListener('click', function () {
      var code = $('recovery-code').textContent;
      var done = function () { copyBtn.textContent = copyBtn.getAttribute('data-done'); };
      if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(code).then(done, function () {});
      else {
        var r = doc.createRange(); r.selectNodeContents($('recovery-code'));
        var sel = getSelection(); sel.removeAllRanges(); sel.addRange(r);
        try { doc.execCommand('copy'); done(); } catch (e) {}
      }
    });
    $('recovery-download').addEventListener('click', function () {
      var b = $('recovery-download');
      var text = b.getAttribute('data-text') + '\n\n' + $('recovery-code').textContent + '\n\n' + location.origin + '\n';
      var a = doc.createElement('a');
      a.href = URL.createObjectURL(new Blob([text], { type: 'text/plain;charset=utf-8' }));
      a.download = b.getAttribute('data-filename');
      doc.body.appendChild(a); a.click();
      setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 1000);
    });
  }

  // ── "I already have an account" → a recovery code ──
  function openRecoveryUse() {
    if (!rUse) return;
    rUse.querySelector('.form-error').hidden = true;
    $('recovery-input').value = '';
    openDialog(rUse);
    $('recovery-input').focus();
  }
  doc.querySelectorAll('.js-open-recovery-use').forEach(function (b) { b.addEventListener('click', openRecoveryUse); });
  if (rUse) {
    $('recovery-use-form').addEventListener('submit', function (e) {
      e.preventDefault();
      var go = $('recovery-use-go');
      go.disabled = true;
      post('/api/account/recovery/use', { code: $('recovery-input').value }).then(function (d) {
        go.disabled = false;
        if (d.ok) { location.href = d.redirect || '/'; return; }
        errIn(rUse, d.error);
      }).catch(function () { go.disabled = false; errIn(rUse, 'network'); });
    });
  }

  // ── "I already have an account": the sheet ──
  var sheet = $('signin-sheet');
  function openSignin() {
    if (!sheet) { location.href = '/settings?signin=1#account'; return; }
    openDialog(sheet);
  }
  doc.querySelectorAll('.js-open-signin').forEach(function (b) { b.addEventListener('click', openSignin); });
  if (sheet) {
    sheet.addEventListener('click', function (e) { if (e.target === sheet) closeDialog(sheet); });   // the dimmed area
    sheet.querySelectorAll('.js-open-recovery-use').forEach(function (b) {
      b.addEventListener('click', function () { closeDialog(sheet); });
    });
    // Phones: swipe the sheet down to close it (not with reduced motion: it just closes).
    var still = window.matchMedia('(prefers-reduced-motion: reduce)'), y0 = null, dy = 0;
    sheet.addEventListener('touchstart', function (e) {
      if (e.touches.length !== 1 || !e.target.closest('.acct-sheet-handle, .acct-sheet-head')) { y0 = null; return; }
      y0 = e.touches[0].clientY; dy = 0;
    }, { passive: true });
    sheet.addEventListener('touchmove', function (e) {
      if (y0 === null) return;
      dy = Math.max(0, e.touches[0].clientY - y0);
      if (!still.matches) { sheet.style.transition = 'none'; sheet.style.transform = 'translateY(' + dy + 'px)'; }
    }, { passive: true });
    sheet.addEventListener('touchend', function () {
      if (y0 === null) return;
      y0 = null;
      sheet.style.transition = ''; sheet.style.transform = '';
      if (dy > 90) closeDialog(sheet);
    });
  }
  try { if (new URLSearchParams(location.search).get('signin') === '1') {
    var qq = new URLSearchParams(location.search); qq.delete('signin');
    history.replaceState(null, '', location.pathname + (qq.toString() ? '?' + qq : '') + location.hash);
    openSignin();
  } } catch (e) {}

  // ── Keep the saved account, or merge (a sign-in while this browser has progress) ──
  var mDlg = $('merge-choice');
  if (mDlg) {
    mDlg.querySelectorAll('[data-choice]').forEach(function (b) {
      b.addEventListener('click', function () {
        mDlg.querySelectorAll('button').forEach(function (x) { x.disabled = true; });
        post('/api/account/choose', { choice: b.getAttribute('data-choice') }).then(function (d) {
          if (d.ok) { location.href = d.redirect || '/'; return; }
          mDlg.querySelectorAll('button').forEach(function (x) { x.disabled = false; });
          errIn(mDlg, d.error);
        }).catch(function () { mDlg.querySelectorAll('button').forEach(function (x) { x.disabled = false; }); errIn(mDlg, 'network'); });
      });
    });
    mDlg.addEventListener('cancel', function (e) { e.preventDefault(); });   // a choice is needed (Cancel is a button)
    openDialog(mDlg);
  }

  // ── The "save your progress" card: Not now ──
  var prompt = $('acct-prompt');
  if (prompt) {
    $('acct-prompt-later').addEventListener('click', function () {
      prompt.hidden = true;
      post('/api/account/prompt', { action: 'dismiss', moment: prompt.getAttribute('data-moment') }).catch(function () {});
    });
  }

  // ── A moment that needs a saved account (adding a friend) ──
  var saveDlg = $('save-dialog');
  function openSave(moment) {
    if (!saveDlg) return false;
    moment = moment || 'friend';
    // The reason shown and the moment counted follow where the save started.
    var why = $('save-why');
    if (why) why.textContent = why.getAttribute(moment === 'friend' ? 'data-friend' : 'data-other');
    saveDlg.querySelectorAll('input[name="moment"]').forEach(function (i) { i.value = moment; });
    var code = $('save-with-code');
    if (code) code.setAttribute('data-moment', moment);
    openDialog(saveDlg);
    return true;
  }
  doc.querySelectorAll('.js-open-save').forEach(function (b) {
    b.addEventListener('click', function () { openSave(b.getAttribute('data-moment') || 'profile'); });
  });
  // ?save=<moment>: from a card on another page (the results screen's "recovery code").
  try {
    var sq = new URLSearchParams(location.search), sm = sq.get('save');
    if (sm) {
      sq.delete('save');
      history.replaceState(null, '', location.pathname + (sq.toString() ? '?' + sq : '') + location.hash);
      if (/^[a-z0-9_]{1,24}$/.test(sm)) openSave(sm);
    }
  } catch (e) {}

  // ── In-app browsers: open this page in the real browser, or copy the link ──
  function pageUrl() { return location.origin + location.pathname + '?signin=1'; }
  doc.querySelectorAll('.js-open-browser').forEach(function (b) {
    b.addEventListener('click', function () {
      var url = pageUrl(), ua = navigator.userAgent || '';
      if (/Android/i.test(ua)) {
        location.href = 'intent://' + url.replace(/^https?:\/\//, '') + '#Intent;scheme=' +
          location.protocol.replace(':', '') + ';action=android.intent.action.VIEW;end';
      } else if (/iPhone|iPad|iPod/i.test(ua)) {
        location.href = 'x-safari-' + url;
      } else {
        window.open(url, '_blank', 'noopener');
      }
    });
  });
  doc.querySelectorAll('.js-copy-link').forEach(function (b) {
    b.addEventListener('click', function () {
      var url = pageUrl(), done = function () { b.textContent = b.getAttribute('data-done'); };
      if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(url).then(done, function () { window.prompt('', url); });
      else window.prompt('', url);
    });
  });

  // ── Back from Google / Facebook: ?account=<status> says how it went ──
  var FLASH = ['linked', 'already', 'taken', 'other_linked', 'cancelled', 'failed', 'unavailable', 'rate_limited',
               'signed_in', 'merged', 'kept', 'switched', 'deleted', 'no_photo', 'reward'];
  function flash(status) {
    if (FLASH.indexOf(status) < 0 || !window.ChkI18n) return;
    var el = doc.createElement('div');
    el.className = 'acct-flash' + (/^(linked|already|signed_in|merged|kept|switched|reward)$/.test(status) ? ' ok' : '');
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
      // A first save: the reward says it all ("saved: +100 XP and the Founder frame").
      if (!(st === 'linked' && $('acct-reward-new'))) flash(st);
    }
    if ($('acct-reward-new')) flash('reward');
  } catch (e) {}

  window.ChkAccount = { openSave: openSave, openSignin: openSignin, openRecoveryUse: openRecoveryUse, flash: flash, post: post, openDialog: openDialog, closeDialog: closeDialog, showErr: showErr };
})();
