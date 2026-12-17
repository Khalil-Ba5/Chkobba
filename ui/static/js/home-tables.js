/* The phone home's "Open tables": the lobby's own list, joined the way the
   lobby joins. Loads only where the section shows: pushed over a socket
   ("lobby_tables" on every change), /api/lobby/tables every 30 s only while
   that socket is down. */
(function () {
  'use strict';
  var box = document.getElementById('m-tables');
  if (!box) return;
  var SHOWN = 4;
  var phone = window.matchMedia('(max-width: 820px)');
  var el = function (id) { return document.getElementById('m-tables-' + id); };
  var list = el('list'), busy = false;

  function post(url) {
    var token = document.querySelector('meta[name="csrf-token"]').getAttribute('content');
    return fetch(url, { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ _csrf_token: token }) })
      .then(function (r) { return r.json().then(function (d) { d._ok = r.ok; return d; }); });
  }
  function make(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }
  function row(tb) {
    var li = make('li', 'm-table-row');
    li.insertAdjacentHTML('beforeend', ChkAvatar.img(tb.host_avatar_url, tb.host_name, ''));
    var text = make('span', 'm-table-text');
    var name = make('b', '', t('home.m.tables_row', { name: tb.host_name }));
    name.dir = 'auto';
    text.appendChild(name);
    // Each part isolated: in right-to-left text "1v1 · 11" would otherwise swap.
    text.appendChild(make('small', '', [t('mode.' + tb.mode), t('home.m.points', { count: tb.target }),
      tb.seats_taken + '/' + tb.seats_total].map(function (x) { return '\u2068' + x + '\u2069'; }).join(' · ')));
    li.appendChild(text);
    var go;
    if (tb.mine) {
      go = make('a', 'lobby-btn lobby-btn-ghost m-table-join', t('lobby.back_to_table'));
      go.href = tb.url;
    } else {
      go = make('button', 'lobby-btn m-table-join', t('lobby.join'));
      go.type = 'button';
      go.addEventListener('click', function () {
        go.disabled = true;
        post(tb.mode === '2v2' ? '/api/t/' + tb.room_id + '/join' : '/api/rooms/' + tb.room_id + '/join').then(function (d) {
          if (d._ok) { location.href = tb.url; return; }
          alert(ChkI18n.err(d.error || 'room_full'));
          load();
        }).catch(function () { go.disabled = false; });
      });
    }
    li.appendChild(go);
    return li;
  }
  function show(state, tables) {
    box.dataset.state = state;
    el('loading').hidden = state !== 'loading';
    el('error').hidden = state !== 'error';
    el('empty').hidden = state !== 'empty';
    list.hidden = state !== 'list';
    el('count').hidden = state !== 'list';
    if (state !== 'list') return;
    el('count').textContent = t('home.m.tables_waiting', { count: tables.length });
    list.replaceChildren.apply(list, tables.slice(0, SHOWN).map(row));
  }
  function load() {
    if (busy || document.hidden || !phone.matches) return;
    busy = true;
    fetch('/api/lobby/tables', { credentials: 'same-origin' })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(function (d) { var tb = d.tables || []; show(tb.length ? 'list' : 'empty', tb); })
      .catch(function () { show('error', []); })
      .then(function () { busy = false; });
  }
  el('create').addEventListener('click', function () {
    var b = this, size = document.querySelector('#m-size [aria-pressed="true"]');
    var two = !!size && size.getAttribute('data-size') === '2v2';
    b.disabled = true;
    post(two ? '/api/t/public' : '/api/rooms/public').then(function (d) {
      if (d.room_id) location.href = (two ? '/t/' : '/play/') + d.room_id;
      else { b.disabled = false; alert(ChkI18n.err(d.error || 'room_create_failed')); }
    }).catch(function () { b.disabled = false; });
  });
  load();
  var sock = null;
  function live() {
    if (sock || !phone.matches || typeof root_io !== 'function') return;
    sock = root_io(window.ChkConn ? window.ChkConn.options() : { transports: ['websocket', 'polling'] });
    sock.on('connect', function () { sock.emit('join_lobby'); });
    sock.on('lobby_tables', function (d) {
      var tb = (d && d.tables) || [];
      show(tb.length ? 'list' : 'empty', tb);
    });
  }
  var root_io = window.io;
  live();
  phone.addEventListener('change', live);
  setInterval(function () { if (!sock || !sock.connected) load(); }, 30000);
  document.addEventListener('visibilitychange', load);
  phone.addEventListener('change', load);
  window.addEventListener('pageshow', function (e) {
    if (!e.persisted) return;
    el('create').disabled = false;
    load();
  });
})();
