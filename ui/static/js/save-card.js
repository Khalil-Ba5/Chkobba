/* The save card on the results screen (game pages): asked once the results
   show; the server decides (a guest, a win or a Chkobba, the home card's
   rules) and sends the card's HTML, or nothing. "Not now" counts like the
   home card's. ChkSaveCard.show(slot) */
(function () {
  'use strict';
  var asked = false;
  function csrf() {
    var m = document.querySelector('meta[name="csrf-token"]');
    return m ? m.getAttribute('content') : '';
  }
  function post(url, body) {
    body._csrf_token = csrf();
    return fetch(url, { method: 'POST', credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
      .then(function (r) { return r.json(); });
  }
  function show(slot) {
    if (!slot || asked) return;
    asked = true;                                       // once per page
    setTimeout(function () {                            // the game's result is stored first
      post('/api/account/results-prompt', {}).then(function (d) {
        if (!d || !d.html) return;
        slot.innerHTML = d.html;
        slot.hidden = false;
        var later = document.getElementById('acct-results-later');
        if (later) later.addEventListener('click', function () {
          slot.hidden = true;
          post('/api/account/prompt', { action: 'dismiss', moment: 'results' }).catch(function () {});
        });
      }).catch(function () {});
    }, 700);
  }
  window.ChkSaveCard = { show: show };
})();
