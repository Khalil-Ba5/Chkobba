/* Panels beside the table (see partials/side_panels.html). Shared by solo,
   bot rooms, online 1v1 and 2v2: placement, the match figures and the move
   list. Pages feed it; it knows nothing about how they run a game. */
(function () {
  'use strict';

  var MOVES_SHOWN = 2;
  var root = null, seen = { you: '', opp: '' }, sweeps = {}, target = 11;

  function $(id) { return document.getElementById(id); }

  /* Wide screens have bare wood beside the table: use it. Anywhere narrower,
     the right-hand panel becomes a bar under the hand. */
  var placedFor = '';
  function layoutKey(felt) {
    var f = felt.getBoundingClientRect();
    return [window.innerWidth, window.innerHeight, Math.round(f.left), Math.round(f.top),
            Math.round(f.width), Math.round(f.height)].join(',');
  }
  function place() {
    var felt = document.querySelector('.felt');
    if (!root || !felt) return;
    // Same window and table as last time: the panels are already right, and
    // placing them again costs two full-page layouts (pages call this often).
    if (placedFor && layoutKey(felt) === placedFor) return;
    // Always measure the table as it is in the wide layout, so the choice
    // cannot flip back and forth with the table's own size.
    root.classList.add('wide'); root.classList.remove('dock');
    var f = felt.getBoundingClientRect();
    if (!f.width) return;
    // In 2v2 the side players sit next to the table: panels go outside them.
    var left = f.left, right = f.right;
    document.querySelectorAll('.team-side').forEach(function (el) {
      var r = el.getBoundingClientRect();
      left = Math.min(left, r.left); right = Math.max(right, r.right);
    });
    var obstacles = Array.from(document.querySelectorAll(
        '.zone-identity, #player-cap, #bot-cap, #turn-timer, .team-cap'))
      .map(function (el) { return el.getBoundingClientRect(); })
      .filter(function (r) { return r.width; });
    // Free vertical span of a column hugging one side of the table.
    function span(onLeft, w) {
      var x = onLeft ? left - 16 - w : right + 16;
      if (x < 12 || x + w > window.innerWidth - 12) return null;
      var top = 76, bottom = window.innerHeight - 14;
      obstacles.forEach(function (r) {
        if (r.right <= x || r.left >= x + w) return;
        if ((r.top + r.bottom) / 2 < window.innerHeight / 2) top = Math.max(top, r.bottom + 12);
        else bottom = Math.min(bottom, r.top - 12);
      });
      return { top: top, bottom: bottom };
    }
    // The two panels are a pair: same size, same height, centred on the table.
    var NEEDED = 450, widths = [260, 232, 204], box = null;
    for (var i = 0; i < widths.length && !box; i++) {
      var l = span(true, widths[i]), r = span(false, widths[i]);
      if (!l || !r) continue;
      var top = Math.max(l.top, r.top), bottom = Math.min(l.bottom, r.bottom);
      if (bottom - top < NEEDED) continue;
      var h = Math.min(bottom - top, Math.max(NEEDED + 30, f.height + 80));
      box = { w: widths[i], h: h, y: Math.max(top, Math.min((f.top + f.bottom - h) / 2, bottom - h)) };
    }
    root.classList.toggle('wide', !!box);
    root.classList.toggle('dock', !box);
    var match = root.querySelector('.qc-match'), other = root.querySelector('.qc-talk');
    match.removeAttribute('style'); other.removeAttribute('style');
    if (box) {
      var size = 'top:' + box.y + 'px;width:' + box.w + 'px;height:' + box.h + 'px;left:';
      match.style.cssText = size + (left - 16 - box.w) + 'px';
      other.style.cssText = size + (right + 16) + 'px';
    }
    placedFor = layoutKey(felt);
  }

  /* d: {scores:[us,them], target, opp, cards:[us,them], chkobbas:[us,them]} */
  function stats(d) {
    if (!root || !d || !d.scores) return;
    target = Number(d.target) || target;
    ['you', 'opp'].forEach(function (side, i) {
      $('qc-score-' + side).textContent = d.scores[i];
      $('qc-bar-' + side).style.width = Math.min(100, 100 * d.scores[i] / target) + '%';
      $('qc-cards-' + side).textContent = (d.cards && d.cards[i]) || 0;
      $('qc-chk-' + side).textContent = (d.chkobbas && d.chkobbas[i]) || 0;
    });
    $('qc-target').textContent = t('panels.first_to', { count: target });
    if (d.opp) $('qc-name-opp').textContent = d.opp;
  }

  /* One line per event, newest last; the bar shows only the latest. */
  function add(listId, who, text, mine, big) {
    var list = $(listId);
    if (!list) return;
    var empty = list.querySelector('.qc-empty');
    if (empty) empty.remove();
    var li = document.createElement('li');
    li.className = (mine ? 'mine' : 'theirs') + (big ? ' big' : '');
    var name = document.createElement('b');
    name.textContent = who;
    li.appendChild(name);
    li.appendChild(document.createTextNode(' ' + text));
    // Moves: only the two most recent, newest first. Talk: a running log.
    if (listId === 'qc-moves') {
      list.insertBefore(li, list.firstChild);
      while (list.children.length > MOVES_SHOWN) list.lastChild.remove();
    } else {
      list.appendChild(li);
      while (list.children.length > 30) list.firstChild.remove();
      list.scrollTop = list.scrollHeight;
    }
    // Against bots the bar reports moves; with a person it follows the talk too.
    var latest = $('qc-latest');
    if (!latest) return;
    latest.textContent = '';
    Array.from(li.childNodes).forEach(function (n) { latest.appendChild(n.cloneNode(true)); });
    latest.className = 'qc-latest ' + li.className;
  }

  /* a: {played, captured:[...], chkobba} */
  function move(who, a, mine) {
    if (!a || !a.played) return;
    var chk = a.chkobba || a.is_chkobba;
    // Your moves and theirs are separate texts: verbs agree with the subject.
    var k = mine ? 'moves.mine.' : 'moves.theirs.';
    // Card codes ("K♣") always read left to right, also inside Arabic text.
    var ltr = function (s) { return '\u2066' + s + '\u2069'; };
    var text = (a.captured && a.captured.length)
      ? t(k + (chk ? 'took_chkobba' : 'took'), { cards: a.captured.map(ltr).join(' '), card: ltr(a.played) })
      : t(k + 'played', { card: ltr(a.played) });
    // The subject of "played …" (fr "Tu", not the label "Toi").
    add('qc-moves', mine ? t('moves.you') : who, text, mine);
  }

  /* Solo keeps one "last action" per side in its state; list each new one. */
  function solo(st) {
    if (!root || !st || !st.match_scores) return;
    stats({
      scores: st.match_scores, target: st.target_score, opp: st.bot_name,
      cards: [st.human_captured_count, st.bot_captured_count],
      chkobbas: [st.human_chkobbas, st.bot_chkobbas]
    });
    var rows = [['you', st.last_human_action, st.human_chkobbas], ['opp', st.last_bot_action, st.bot_chkobbas]];
    // Oldest first, so the newest ends on top.
    if (st.last_played_by === 'human') rows.reverse();
    rows.forEach(function (row) {
      var side = row[0], a = row[1], count = row[2] || 0;
      var swept = sweeps[side] !== undefined && count > sweeps[side];
      sweeps[side] = count;
      // Updates differ in key order, and some omit the actions: compare the
      // cards themselves and keep the last one, so no move is listed twice.
      var key = a && a.played ? a.played + ':' + (a.captured || []).join() : '';
      if (!key || key === seen[side]) return;
      seen[side] = key;
      move(side === 'you' ? t('common.you') : (st.bot_name || t('common.bot')),
           { played: a.played, captured: a.captured, chkobba: swept }, side === 'you');
    });
    setTimeout(place, 60);
  }

  /* After a page load: the last move of each side, oldest first. */
  function seed(st, oppName) {
    if (!root || !st || seen.seeded) return;
    seen.seeded = true;
    var rows = [[t('common.you'), st.last_human_action, true], [oppName, st.last_bot_action, false]];
    if (st.last_played_by === 'human') rows.reverse();
    rows.forEach(function (r) { if (r[1] && r[1].played) move(r[0], r[1], r[2]); });
  }

  function setOpen(on) {
    var toggle = $('qc-toggle');
    root.classList.toggle('open', on);
    if (toggle) toggle.setAttribute('aria-expanded', on ? 'true' : 'false');
  }

  /* Call once the table and the panels are in the page. Safe to call again. */
  function init() {
    if (root) return true;
    root = $('side-panels');
    if (!root) return false;
    var toggle = $('qc-toggle');
    if (toggle) toggle.addEventListener('click', function () { setOpen(!root.classList.contains('open')); });
    document.addEventListener('click', function (e) {
      if (root.classList.contains('open') && !root.contains(e.target)) setOpen(false);
    });
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && root.classList.contains('open')) { setOpen(false); toggle.focus(); }
    });
    window.addEventListener('resize', place);
    var felt = document.querySelector('.felt');
    if (window.ResizeObserver && felt) new ResizeObserver(place).observe(felt);
    // Fonts and card faces can shift the seats after the first measure.
    window.addEventListener('load', place);
    place();
    return true;
  }

  window.ChkPanels = {
    init: init, place: place, stats: stats, add: add, move: move, solo: solo, seed: seed,
    close: function () { if (root) setOpen(false); }
  };
})();
