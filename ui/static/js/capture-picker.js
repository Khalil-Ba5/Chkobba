/* Capture picker: when a hand card can take more than one group of table cards,
   offer each legal group as its own button, so nobody has to guess which of the
   glowing cards belong together. Shared by solo, 1v1 and 2v2. */
(function () {
  'use strict';

  var bar = null, options = [], observer = null;

  function tableCard(ti) {
    return document.querySelector('#table-cards .table-card[data-table-index="' + ti + '"]');
  }

  function tableCards() {
    return document.querySelectorAll('#table-cards .table-card:not(.table-slot-empty)');
  }

  function preview(opt) {
    tableCards().forEach(function (el) {
      var inside = !!opt && opt.table_indices.indexOf(parseInt(el.dataset.tableIndex, 10)) >= 0;
      el.classList.toggle('group-preview', inside);
      el.classList.toggle('group-dim', !!opt && !inside);
    });
  }

  function cardLabel(ti) {
    var el = tableCard(ti);
    var str = el ? (el.dataset.cardStr || el.textContent.trim()) : '?';
    var span = document.createElement('span');
    span.className = 'cap-card' + (/[♥♦]/.test(str) ? ' red' : '');
    span.textContent = str;
    return span;
  }

  function hide() {
    if (observer) { observer.disconnect(); observer = null; }
    if (bar) { bar.remove(); bar = null; }
    options = [];
    preview(null);
  }

  function place() {
    var hand = document.getElementById('hand-cards');
    if (!bar || !hand) return;
    var top = hand.getBoundingClientRect().top;
    bar.style.bottom = Math.max(8, window.innerHeight - top + 14) + 'px';
  }

  /* opts: [{table_indices:[...]}]; onPick(opt) plays that group. */
  function show(opts, onPick) {
    hide();
    if (!opts || opts.length < 2) return;
    options = opts;
    bar = document.createElement('div');
    bar.className = 'capture-picker';
    bar.setAttribute('role', 'group');
    bar.setAttribute('aria-label', t('capture.choose'));
    opts.forEach(function (opt) {
      var btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'capture-option';
      btn._opt = opt;
      var verb = document.createElement('span');
      verb.className = 'cap-verb';
      verb.textContent = t('capture.take');
      btn.appendChild(verb);
      opt.table_indices.forEach(function (ti, i) {
        if (i) btn.appendChild(document.createTextNode('+'));
        btn.appendChild(cardLabel(ti));
      });
      ['pointerenter', 'focus'].forEach(function (ev) {
        btn.addEventListener(ev, function () { preview(opt); });
      });
      ['pointerleave', 'blur'].forEach(function (ev) {
        btn.addEventListener(ev, function () { preview(null); });
      });
      btn.addEventListener('click', function () { hide(); onPick(opt); });
      bar.appendChild(btn);
    });
    document.body.appendChild(bar);
    place();
    // A rebuilt table or hand means the choice is stale.
    observer = new MutationObserver(hide);
    ['table-cards', 'hand-cards'].forEach(function (id) {
      var el = document.getElementById(id);
      if (el) observer.observe(el, { childList: true });
    });
  }

  /* After tapping table cards: only groups containing all of them stay available. */
  function narrow(selected) {
    if (!bar) return;
    var possible = {};
    bar.querySelectorAll('.capture-option').forEach(function (btn) {
      var fits = selected.every(function (ti) { return btn._opt.table_indices.indexOf(ti) >= 0; });
      btn.hidden = !fits;
      if (fits) btn._opt.table_indices.forEach(function (ti) { possible[ti] = true; });
    });
    tableCards().forEach(function (el) {
      var ok = !!possible[parseInt(el.dataset.tableIndex, 10)];
      el.classList.toggle('valid-capture', ok);
      el.classList.toggle('highlighted', ok);
    });
  }

  window.addEventListener('resize', place);
  window.ChkCapture = { show: show, hide: hide, narrow: narrow };
})();
