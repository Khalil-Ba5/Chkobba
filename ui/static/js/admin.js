/* Admin pages: confirmation before destructive forms, and toasts that fade.

   <form data-confirm="Ban this player?">               one confirmation
   <form data-confirm="Delete?" data-confirm-word="DELETE">  a second one: type the word
   The server checks everything again; this only prevents slips. */
(function () {
  'use strict';
  var dlg, text, typeRow, word, input, yes, no, pending = null;

  function close() { dlg.hidden = true; pending = null; }

  function ask(form) {
    text.textContent = form.getAttribute('data-confirm');
    var w = form.getAttribute('data-confirm-word');
    typeRow.hidden = !w;
    input.value = '';
    word.textContent = w || '';
    yes.disabled = !!w;
    pending = form;
    dlg.hidden = false;
    (w ? input : yes).focus();
  }

  document.addEventListener('DOMContentLoaded', function () {
    dlg = document.getElementById('adm-confirm');
    if (!dlg) return;
    text = document.getElementById('adm-confirm-text');
    typeRow = document.getElementById('adm-confirm-type');
    word = document.getElementById('adm-confirm-word');
    input = document.getElementById('adm-confirm-input');
    yes = document.getElementById('adm-confirm-yes');
    no = document.getElementById('adm-confirm-no');
    input.addEventListener('input', function () { yes.disabled = input.value.trim() !== word.textContent; });
    no.addEventListener('click', close);
    dlg.addEventListener('keydown', function (e) { if (e.key === 'Escape') close(); });
    yes.addEventListener('click', function () {
      var f = pending; if (!f) return;
      f.dataset.confirmed = '1'; close();
      if (f.requestSubmit) f.requestSubmit(); else f.submit();
    });
    document.addEventListener('submit', function (e) {
      var f = e.target;
      if (!f.hasAttribute || !f.hasAttribute('data-confirm') || f.dataset.confirmed === '1') return;
      e.preventDefault(); ask(f);
    }, true);
    var toast = document.querySelector('.adm-toast.ok');
    if (toast) setTimeout(function () { toast.remove(); }, 5000);
  });
})();
