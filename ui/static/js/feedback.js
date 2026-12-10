/* "Feedback / Report a bug": any element with [data-feedback-open] (footer,
   account menu, which is also the game menu) opens a short form. The page
   path, screen size, language and the page's app version are attached
   here; the server adds the browser, its own version and the current game
   (POST /api/feedback). */
(function () {
  'use strict';
  var doc = document, dlg = null, MAX = 1000, KINDS = ['bug', 'idea', 'other'];
  function tr(k, o) { return (typeof window.t === 'function') ? window.t(k, o) : k; }
  function el(tag, attrs, text) {
    var e = doc.createElement(tag);
    for (var k in attrs || {}) if (Object.prototype.hasOwnProperty.call(attrs, k)) e.setAttribute(k, attrs[k]);
    if (text != null) e.textContent = text;
    return e;
  }
  function build() {
    dlg = el('dialog', { id: 'feedback-dialog', 'class': 'ux-dialog feedback-dialog', 'aria-labelledby': 'feedback-title' });
    var form = el('form', { method: 'dialog', id: 'feedback-form', novalidate: '' });
    form.appendChild(el('h2', { id: 'feedback-title' }, tr('feedback.title')));
    form.appendChild(el('p', {}, tr('feedback.intro')));
    var types = el('fieldset', { 'class': 'feedback-types' });
    types.appendChild(el('legend', {}, tr('feedback.type_label')));
    KINDS.forEach(function (k, i) {
      var lab = el('label', { 'class': 'feedback-type' });
      var r = el('input', { type: 'radio', name: 'kind', value: k });
      if (i === 0) r.checked = true;
      lab.appendChild(r);
      lab.appendChild(el('span', {}, tr('feedback.type.' + k)));
      types.appendChild(lab);
    });
    form.appendChild(types);
    form.appendChild(el('label', { 'for': 'feedback-message' }, tr('feedback.message_label')));
    var msg = el('textarea', { id: 'feedback-message', name: 'message', maxlength: String(MAX), rows: '5',
      placeholder: tr('feedback.message_placeholder') });
    form.appendChild(msg);
    var count = el('small', { 'class': 'feedback-count', 'aria-live': 'polite', dir: 'ltr' }, '0 / ' + MAX);
    form.appendChild(count);
    form.appendChild(el('label', { 'for': 'feedback-email' }, tr('feedback.email_label')));
    var email = el('input', { id: 'feedback-email', name: 'email', type: 'email', autocomplete: 'email', dir: 'ltr', maxlength: '254' });
    form.appendChild(email);
    form.appendChild(el('small', { 'class': 'feedback-note' }, tr('feedback.attached')));
    var err = el('p', { 'class': 'form-error', role: 'alert' }); err.hidden = true;
    form.appendChild(err);
    var done = el('p', { 'class': 'feedback-done', role: 'status' }, tr('feedback.thanks')); done.hidden = true;
    form.appendChild(done);
    var actions = el('div', { 'class': 'dialog-actions' });
    var cancel = el('button', { type: 'button', 'class': 'lobby-btn lobby-btn-ghost', id: 'feedback-cancel' }, tr('common.cancel'));
    var send = el('button', { type: 'submit', 'class': 'btn-gold lobby-btn', id: 'feedback-send' }, tr('feedback.send'));
    actions.appendChild(cancel); actions.appendChild(send);
    form.appendChild(actions);
    dlg.appendChild(form);
    doc.body.appendChild(dlg);

    msg.addEventListener('input', function () { count.textContent = msg.value.length + ' / ' + MAX; });
    cancel.addEventListener('click', close);
    form.addEventListener('submit', function (e) {
      e.preventDefault();
      err.hidden = true;
      var text = msg.value.trim();
      if (!text) { err.textContent = tr('errors.feedback_empty'); err.hidden = false; msg.focus(); return; }
      var m = doc.querySelector('meta[name="csrf-token"]');
      var body = {
        _csrf_token: m ? m.content : '', kind: (form.querySelector('input[name="kind"]:checked') || {}).value || 'other',
        message: text, email: email.value.trim(), page: location.pathname,
        screen: screen.width + 'x' + screen.height + ' @' + (window.devicePixelRatio || 1) + ' · ' + innerWidth + 'x' + innerHeight,
        lang: doc.documentElement.lang || '',
        app_version: window.CHK_VERSION || ''       // the version this page was loaded with
      };
      send.disabled = true; send.textContent = tr('feedback.sending');
      fetch('/api/feedback', { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body) }).then(function (r) { return r.json(); }).then(function (d) {
        send.disabled = false; send.textContent = tr('feedback.send');
        if (d && d.ok) {
          done.hidden = false; msg.value = ''; email.value = ''; count.textContent = '0 / ' + MAX;
          setTimeout(close, 1800);
          return;
        }
        err.textContent = (window.ChkI18n && ChkI18n.err) ? ChkI18n.err((d && d.error) || 'generic') : tr('errors.generic');
        err.hidden = false;
      }).catch(function () {
        send.disabled = false; send.textContent = tr('feedback.send');
        err.textContent = tr('errors.network'); err.hidden = false;
      });
    });
  }
  function open() {
    if (!dlg) build();
    dlg.querySelector('.feedback-done').hidden = true;
    dlg.querySelector('.form-error').hidden = true;
    if (dlg.showModal) dlg.showModal(); else dlg.setAttribute('open', '');
    dlg.querySelector('textarea').focus();
  }
  function close() { if (dlg) { if (dlg.close) dlg.close(); else dlg.removeAttribute('open'); } }
  doc.addEventListener('click', function (e) {
    var b = e.target.closest && e.target.closest('[data-feedback-open]');
    if (!b) return;
    e.preventDefault();
    var menu = doc.getElementById('hud-user-dropdown');
    if (menu && menu.contains(b)) { menu.hidden = true; }
    open();
  });
  window.ChkFeedback = { open: open };
})();
