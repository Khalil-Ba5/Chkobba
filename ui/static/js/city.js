/* The city picker (partials/city_select.html): saves at once; one change a
   week (the server decides and says when the next one is possible). */
(function () {
  'use strict';
  function csrf() { var m = document.querySelector('meta[name="csrf-token"]'); return m ? m.content : ''; }
  document.querySelectorAll('[data-city-select]').forEach(function (sel) {
    var was = sel.value;
    var status = sel.parentNode.querySelector('[data-city-status]');
    sel.addEventListener('change', function () {
      sel.disabled = true;
      fetch('/api/profile/city', { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ _csrf_token: csrf(), city: sel.value }) })
        .then(function (r) { return r.json(); })
        .then(function (d) {
          if (d.ok) {
            was = sel.value;
            if (status) status.textContent = t('city.saved');
            if (sel.hasAttribute('data-reload')) location.reload();
            else sel.disabled = false;
            return;
          }
          sel.value = was;
          if (status) status.textContent = d.error === 'city_wait' ? t('city.wait') : ChkI18n.err(d.error);
          sel.disabled = d.error === 'city_wait';
        })
        .catch(function () { sel.value = was; sel.disabled = false; if (status) status.textContent = ChkI18n.err('network'); });
    });
  });
})();
