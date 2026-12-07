/* Messages from the server to every player page (loaded on every page, in
   partials/i18n_head.html, before the page's own scripts):

   - a ban: a banner on every page while it lasts, and a dialog when a
     blocked action is tried (socket event 'sanction', or an API answer
     403 {error: 'banned'});
   - a mute: the dialog when a chat message is refused;
   - more kinds are added by later sections (announcements, maintenance,
     a game ended by an admin).

   window.CHK_NOTICES comes from the server with the page (ui/app.py,
   player_notices()). Every socket the page opens is hooked through
   window.io, so no page has to wire anything. Texts are in locales/*.json
   (moderation.*). */
(function () {
  'use strict';
  var N = window.CHK_NOTICES || {};
  var hooks = [];                    // functions(socket) that add listeners
  window.ChkNotices = { onSocket: function (f) { hooks.push(f); }, show: dialog, banner: banner, dateText: dateText };

  function t(k, p) { return window.ChkI18n ? window.ChkI18n.t(k, p) : k; }

  function dateText(iso) {
    try {
      return new Intl.DateTimeFormat(document.documentElement.lang || undefined,
        { dateStyle: 'long', timeStyle: 'short' }).format(new Date(iso));
    } catch (e) { return iso; }
  }

  /* ── Banners (top of the page) and the dialog ────────────────────────── */
  function strip() {
    var el = document.getElementById('chk-notices');
    if (!el) {
      el = document.createElement('div');
      el.id = 'chk-notices';
      el.className = 'chk-notices';
      el.setAttribute('role', 'region');
      el.setAttribute('aria-label', t('moderation.notices'));
      document.body.insertBefore(el, document.body.firstChild);
    }
    return el;
  }

  // banner(id, kind, title, lines, dismiss): one banner per id (replaced when shown again).
  function banner(id, kind, title, lines, onDismiss) {
    var box = strip();
    var old = document.getElementById('chk-notice-' + id);
    if (old) old.remove();
    var b = document.createElement('div');
    b.id = 'chk-notice-' + id;
    b.className = 'chk-notice chk-notice-' + kind;
    b.setAttribute('role', kind === 'danger' ? 'alert' : 'status');
    var body = document.createElement('div');
    body.className = 'chk-notice-body';
    if (title) { var h = document.createElement('strong'); h.textContent = title; body.appendChild(h); }
    (lines || []).forEach(function (l) { if (!l) return; var p = document.createElement('span'); p.textContent = l; body.appendChild(p); });
    b.appendChild(body);
    if (onDismiss) {
      var x = document.createElement('button');
      x.type = 'button';
      x.className = 'chk-notice-x';
      x.setAttribute('aria-label', t('moderation.dismiss'));
      x.textContent = '×';
      x.addEventListener('click', function () { b.remove(); onDismiss(); });
      b.appendChild(x);
    }
    box.appendChild(b);
    return b;
  }

  function dialog(title, lines, button, onOk) {
    var old = document.getElementById('chk-notice-dialog');
    if (old) old.remove();
    var d = document.createElement('div');
    d.id = 'chk-notice-dialog';
    d.className = 'chk-notice-dialog';
    d.setAttribute('role', 'alertdialog');
    d.setAttribute('aria-modal', 'true');
    var box = document.createElement('div');
    box.className = 'chk-notice-dialog-box';
    var h = document.createElement('h2'); h.id = 'chk-notice-dialog-title'; h.textContent = title; box.appendChild(h);
    d.setAttribute('aria-labelledby', h.id);
    (lines || []).forEach(function (l) { if (!l) return; var p = document.createElement('p'); p.textContent = l; box.appendChild(p); });
    var ok = document.createElement('button');
    ok.type = 'button';
    ok.className = 'chk-notice-ok';
    ok.textContent = button || t('moderation.ok');
    ok.addEventListener('click', function () { d.remove(); if (onOk) onOk(); });
    box.appendChild(ok);
    d.appendChild(box);
    document.body.appendChild(d);
    ok.focus();
  }

  /* ── Bans and mutes ──────────────────────────────────────────────────── */
  function sanctionLines(s) {
    var reason = t('moderation.reason', { reason: t('moderation.category.' + (s.category || 'other')) });
    if (s.kind === 'mute') {
      return { title: t('moderation.mute_title'),
               lines: [s.ends_at ? t('moderation.mute_until', { date: dateText(s.ends_at) }) : t('moderation.mute_permanent'), reason] };
    }
    return { title: t('moderation.ban_title'),
             lines: [s.ends_at ? t('moderation.ban_until', { date: dateText(s.ends_at) }) : t('moderation.ban_permanent'),
                     reason, t('moderation.ban_bots')] };
  }

  function showSanction(s) {
    if (!s) return;
    var m = sanctionLines(s);
    dialog(m.title, m.lines);
    if (s.kind === 'ban') banner('ban', 'danger', m.title, m.lines);
  }

  hooks.push(function (sock) {
    sock.on('sanction', showSanction);
    // The account was deleted by an admin: this browser starts over as a new guest.
    sock.on('account_deleted', function () { location.href = '/'; });
    // A moderator ended the game this player is in.
    sock.on('admin_game_ended', function (d) {
      d = d || {};
      var line = d.outcome !== 'forfeit' ? t('moderation.game_cancelled')
        : d.you === 'lost' ? t('moderation.game_forfeit_you')
        : t('moderation.game_forfeit_won', { name: d.loser_name || '' });
      dialog(t('moderation.game_ended_title'), [line], t('moderation.back_home'),
             function () { location.href = '/'; });
    });
  });

  // API answers: a refused action shows why.
  if (window.fetch) {
    var _fetch = window.fetch;
    window.fetch = function () {
      return _fetch.apply(this, arguments).then(function (r) {
        if (r && r.status === 403) {
          r.clone().json().then(function (d) {
            if (d && d.error === 'banned' && d.sanction) showSanction(d.sanction);
          }).catch(function () {});
        }
        return r;
      });
    };
  }

  /* ── Every socket the page opens ─────────────────────────────────────── */
  function hook(sock) {
    if (!sock || sock.__chkNotices) return sock;
    sock.__chkNotices = true;
    hooks.forEach(function (f) { try { f(sock); } catch (e) {} });
    return sock;
  }
  function wrapIo(real) {
    if (!real || real.__chkWrapped) return real;
    var w = function () { return hook(real.apply(this, arguments)); };
    for (var k in real) { if (Object.prototype.hasOwnProperty.call(real, k)) w[k] = real[k]; }
    w.__chkWrapped = true;
    return w;
  }
  var _io = wrapIo(window.io);
  try {
    Object.defineProperty(window, 'io', {
      configurable: true,
      get: function () { return _io; },
      set: function (v) { _io = wrapIo(v); }
    });
  } catch (e) {}

  /* ── With the page ───────────────────────────────────────────────────── */
  function start() {
    if (N.sanction) { var m = sanctionLines(N.sanction); banner('ban', 'danger', m.title, m.lines); }
    if (window.ChkNotices.onStart) window.ChkNotices.onStart.forEach(function (f) { f(N); });
  }
  window.ChkNotices.onStart = [];
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
  else start();
})();
