/* Panels beside the table (see partials/side_panels.html). Shared by solo,
   bot rooms, online 1v1 and 2v2: placement, the match figures and the move
   list. Pages feed it; it knows nothing about how they run a game. */
(function () {
  'use strict';

  // "This match" shows only the last two moves (newest first): the page keeps no longer list.
  var MOVES_KEPT = 2;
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
  // Narrowest window with room for a panel column on each side of a table
  // (the narrowest column, 204 px, plus its 16 px gap and 12 px margin, twice,
  // around a 320 px table): below it the panels are always in the bottom bar.
  var MIN_WIDE = 2 * (204 + 16 + 12) + 320;
  function place() {
    var felt = document.querySelector('.felt');
    if (!root || !felt) return;
    // Phones: the bottom bar, decided without measuring anything. Measuring
    // switches the panels to the wide layout and back: two full-page layouts,
    // which pages used to pay on every move, in the middle of the animations.
    if (window.innerWidth < MIN_WIDE) {
      var key = 'narrow:' + window.innerWidth + 'x' + window.innerHeight;
      if (placedFor === key) return;
      root.classList.remove('wide'); root.classList.add('dock');
      var m0 = root.querySelector('.qc-match'), o0 = root.querySelector('.qc-talk');
      if (m0) m0.removeAttribute('style');
      if (o0) o0.removeAttribute('style');
      placedFor = key;
      fitTop();
      return;
    }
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
    // The score itself is above the table; the panel keeps the details.
    function put(id, v) { var el = $(id); if (el) el.textContent = v; }
    ['you', 'opp'].forEach(function (side, i) {
      put('qc-cards-' + side, (d.cards && d.cards[i]) || 0);
      put('qc-chk-' + side, (d.chkobbas && d.chkobbas[i]) || 0);
    });
    if (d.opp) put('qc-name-opp', d.opp);
  }

  /* Phones: the newest move, one line at the top of the table, between the
     score pills and the players across the table ("Yasmine took 4♥ with
     Q♦"); a tap opens "This match", which keeps them all. Before the first
     move it is empty and hidden. The only live move display on phones. */
  var LM_LINE = 20;                       // px, the line's height (css/bar.css .last-move-top)
  var lmQuiet = false;                    // seeding after a page load: no slide
  var still = window.matchMedia ? window.matchMedia('(prefers-reduced-motion: reduce)') : { matches: false };
  function lastMove(li) {
    var lm = $('last-move-top');
    if (!lm) return;
    var line = document.createElement('span');
    line.className = 'lm-line ' + li.className;
    Array.from(li.childNodes).forEach(function (n) { line.appendChild(n.cloneNode(true)); });
    lm.textContent = '';
    lm.appendChild(line);
    lm.classList.add('has-moves');
    fitTop();
    // Slides in from above (transform and opacity only).
    if (lmQuiet || still.matches || !line.animate) return;
    line.animate([{ transform: 'translateY(-8px)', opacity: 0 }, { transform: 'none', opacity: 1 }],
                 { duration: 240, easing: 'cubic-bezier(.2,.8,.2,1)' });
  }
  /* The line sits at the top of the free band under the header (the score
     pills) and above the first thing across the table: the opponent in 1v1,
     the partner in 2v2. Too little room (a phone on its side): hidden, never
     over a player. One read per move or resize. */
  var TOP_ABOVE = '.hud, #table-match-scores, .team-scores';
  var TOP_BELOW = '.opp-zone .zone-identity, #bot-cards, #bot-cap, #turn-timer, #seat-2 .seat-head, #seat-2 .seat-cards, .team-side, .felt';
  function fitTop() {
    var lm = $('last-move-top');
    if (!lm || !root || !root.classList.contains('dock') || !lm.classList.contains('has-moves')) return;
    var above = 0, below = window.innerHeight;
    document.querySelectorAll(TOP_ABOVE).forEach(function (el) {
      var r = el.getBoundingClientRect();
      if (r.height && r.bottom < window.innerHeight / 3) above = Math.max(above, r.bottom);
    });
    document.querySelectorAll(TOP_BELOW).forEach(function (el) {
      var r = el.getBoundingClientRect();
      if (r.height && r.top > above - 1) below = Math.min(below, r.top);
    });
    var free = below - above;
    lm.setAttribute('data-rows', free >= LM_LINE + 2 ? 1 : 0);
    // Right under the pills (at most 6 px lower): in 2v2 the partner sits close below.
    lm.style.top = Math.round(above + Math.max(1, Math.min(6, (free - LM_LINE) / 2))) + 'px';
  }

  /* A card code as a small chip, its suit in its colour ("7♦" red, "K♣" dark). */
  function chip(code) {
    var c = document.createElement('span');
    c.className = 'card-chip' + (/[♦♥]/.test(code) ? ' red' : '');
    c.setAttribute('dir', 'ltr');
    c.textContent = code;
    return c;
  }

  /* One line per event, newest last; the bar shows only the latest.
     *text*: a string, or nodes (a move, with its card chips).
     *from*: the sender's seat element (talk): a bubble by their avatar for 4 s. */
  function add(listId, who, text, mine, big, from) {
    var list = $(listId);
    if (!list) return;
    var empty = list.querySelector('.qc-empty');
    if (empty) empty.remove();
    var li = document.createElement('li');
    li.className = (mine ? 'mine' : 'theirs') + (big ? ' big' : '');
    var name = document.createElement('b');
    name.textContent = who;
    li.appendChild(name);
    if (typeof text === 'string') li.appendChild(document.createTextNode(' ' + text));
    else { li.appendChild(document.createTextNode(' ')); li.appendChild(text); }
    // Moves: the last two, newest first; the newest also on the table's
    // top line. Talk: a running log.
    if (listId === 'qc-moves') {
      list.insertBefore(li, list.firstChild);
      while (list.children.length > MOVES_KEPT) list.lastChild.remove();
      lastMove(li);
      return;
    } else {
      list.appendChild(li);
      while (list.children.length > 30) list.firstChild.remove();
      list.scrollTop = list.scrollHeight;
      if (root) root.classList.add('qc-moved');
      if (!mine) {
        if (from) bubble(from, text, big);
        if (!root.classList.contains('open')) root.classList.add('has-unread');
      }
    }
    // The bar's latest line follows the talk (moves have the top line).
    var latest = $('qc-latest');
    if (!latest) return;
    latest.textContent = '';
    Array.from(li.childNodes).forEach(function (n) { latest.appendChild(n.cloneNode(true)); });
    latest.className = 'qc-latest ' + li.className;
  }

  /* a: {played, captured:[...], chkobba} */
  function move(who, a, mine) {
    if (!a || !a.played) return;
    if (root) root.classList.add('qc-moved');        // the hello hint is for before the first move
    var chk = a.chkobba || a.is_chkobba;
    // Your moves and theirs are separate texts: verbs agree with the subject.
    var k = mine ? 'moves.mine.' : 'moves.theirs.';
    // The text with markers where the cards go, then the cards as chips
    // (each reads left to right, also inside Arabic text).
    var CARDS = '\u0001', CARD = '\u0002';
    var took = a.captured && a.captured.length;
    var raw = took ? t(k + (chk ? 'took_chkobba' : 'took'), { cards: CARDS, card: CARD })
                   : t(k + 'played', { card: CARD });
    var frag = document.createDocumentFragment();
    raw.split(/([\u0001\u0002])/).forEach(function (part) {
      if (part === CARDS) {
        a.captured.forEach(function (c, i) {
          if (i) frag.appendChild(document.createTextNode(' '));
          frag.appendChild(chip(c));
        });
      } else if (part === CARD) frag.appendChild(chip(a.played));
      else if (part) frag.appendChild(document.createTextNode(part));
    });
    // The subject of "played …" (fr "Tu", not the label "Toi").
    add('qc-moves', mine ? t('moves.you') : who, frag, mine);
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
    lmQuiet = true;
    rows.forEach(function (r) { if (r[1] && r[1].played) move(r[0], r[1], r[2]); });
    lmQuiet = false;
  }

  /* Narrow screens: three sheets above the bar (chat or the bot guide,
     "This match", the rules); opening one closes the others. */
  var SHEETS = { open: 'qc-toggle', 'open-match': 'qc-match-btn', 'open-rules': 'qc-rules-btn' };
  function sheet(cls, on) {
    Object.keys(SHEETS).forEach(function (c) {
      var state = c === cls ? on : (on ? false : root.classList.contains(c));
      root.classList.toggle(c, state);
      var b = $(SHEETS[c]);
      if (b && !(c === 'open' && b.hasAttribute('data-guide-toggle') && root.classList.contains('wide'))) {
        b.setAttribute('aria-expanded', state ? 'true' : 'false');
      }
    });
    setPicker(false);
    if (cls === 'open' && on) {
      root.classList.remove('has-unread');
      var log = $('qc-log');
      if (log) log.scrollTop = log.scrollHeight;          // the latest message in view
    }
  }
  function setOpen(on) { sheet('open', on); }
  function setMatch(on) { sheet('open-match', on); }
  function setRules(on) { sheet('open-rules', on); }
  /* Short bars: one button opens the reactions as a small picker. */
  function setPicker(on) {
    var b = $('qc-emoji-more');
    root.classList.toggle('picker', on);
    if (b) b.setAttribute('aria-expanded', on ? 'true' : 'false');
  }
  function anyOpen() {
    return ['open', 'open-match', 'open-rules', 'picker'].some(function (c) { return root.classList.contains(c); });
  }
  function closeAll() { Object.keys(SHEETS).forEach(function (c) { sheet(c, false); }); }

  /* A message or reaction from someone else: a bubble by their avatar for 4 s. */
  function bubble(from, text, big) {
    var old = from.querySelector('.qc-bubble');
    if (old) old.remove();
    var b = document.createElement('span');
    b.className = 'qc-bubble' + (big ? ' big' : '');
    b.setAttribute('dir', 'auto');
    b.textContent = text;
    from.appendChild(b);
    setTimeout(function () { b.classList.add('out'); }, 3700);
    setTimeout(function () { b.remove(); }, 4000);
  }

  /* The phone keyboard covers the bottom of the page: the open chat sheet
     sits on top of it (visualViewport), so its input stays in view. */
  function keyboard() {
    var vv = window.visualViewport;
    if (!vv) return;
    function fit() {
      var kb = Math.max(0, window.innerHeight - vv.height - vv.offsetTop);
      document.documentElement.style.setProperty('--kb', Math.round(kb) + 'px');
      document.documentElement.classList.toggle('kb-up', kb > 80);
    }
    vv.addEventListener('resize', fit);
    vv.addEventListener('scroll', fit);
    fit();
  }
  /* Wide screens, games against bots: "How to score" open or folded behind
     its Rules button; the choice is saved for this player (player_prefs). */
  function setGuide(open) {
    var toggle = $('qc-toggle');
    root.classList.toggle('guide-closed', !open);
    if (toggle) toggle.setAttribute('aria-expanded', open ? 'true' : 'false');
    var m = document.querySelector('meta[name="csrf-token"]');
    var body = { _csrf_token: m ? m.content : '', value: open ? 'on' : 'off' };
    body.key = 'score_help';                  // a player_prefs key, not a translation key
    fetch('/api/prefs', { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body) })
      .catch(function () {});
  }

  /* Call once the table and the panels are in the page. Safe to call again. */
  function init() {
    if (root) return true;
    root = $('side-panels');
    if (!root) return false;
    var toggle = $('qc-toggle');
    if (toggle) toggle.addEventListener('click', function () {
      if (root.classList.contains('wide') && toggle.hasAttribute('data-guide-toggle')) {
        setGuide(root.classList.contains('guide-closed'));
      } else {
        setOpen(!root.classList.contains('open'));
      }
    });
    var mb = $('qc-match-btn'), mc = $('qc-match-close');
    var rb = $('qc-rules-btn'), rc = $('qc-rules-close'), cc = $('qc-chat-close'), em = $('qc-emoji-more');
    if (mb) mb.addEventListener('click', function () { setMatch(!root.classList.contains('open-match')); });
    if (mc) mc.addEventListener('click', function () { setMatch(false); if (mb) mb.focus(); });
    if (rb) rb.addEventListener('click', function () { setRules(!root.classList.contains('open-rules')); });
    if (rc) rc.addEventListener('click', function () { setRules(false); if (rb) rb.focus(); });
    if (cc) cc.addEventListener('click', function () { setOpen(false); if (toggle) toggle.focus(); });
    if (em) em.addEventListener('click', function (e) {
      e.stopPropagation();
      var on = !root.classList.contains('picker');
      if (on) closeAll();
      setPicker(on);
    });
    // A reaction picked from the small picker: the picker closes.
    var emojis = $('qc-emojis');
    if (emojis) emojis.addEventListener('click', function (e) { if (e.target.closest('.qc-emoji')) setPicker(false); });
    document.addEventListener('click', function (e) {
      if (anyOpen() && !root.contains(e.target)) closeAll();
    });
    document.addEventListener('keydown', function (e) {
      if (e.key !== 'Escape' || !anyOpen()) return;
      var back = root.classList.contains('open-match') ? mb : root.classList.contains('open-rules') ? rb : toggle;
      closeAll();
      if (back) back.focus();
    });
    keyboard();
    var lm = $('last-move-top');
    if (lm) lm.addEventListener('click', function (e) { e.stopPropagation(); setMatch(true); });
    window.addEventListener('resize', place);
    window.addEventListener('resize', fitTop);
    var felt = document.querySelector('.felt');
    if (window.ResizeObserver && felt) new ResizeObserver(place).observe(felt);
    // Fonts and card faces can shift the seats after the first measure.
    window.addEventListener('load', place);
    place();
    return true;
  }

  /* A player's Chkobbas under their name (partials/chk_count.html): a broom
     and the number, named in full as a tooltip and for screen readers. */
  function chkCount(n) {
    n = Number(n) || 0;
    var label = String(t('table.chkobbas_count', { count: n })).replace(/[&<>"]/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c];
    });
    return '<span class="chk-count" role="img" aria-label="' + label + '" title="' + label + '">' +
           '<span aria-hidden="true">🧹</span> <b>' + n + '</b></span>';
  }

  /* The opponent's label on the 1v1 score bar (partials/table_match_scores.html):
     the full name if short, else its first word (at most 10 letters). */
  function scoreName(full) {
    var el = $('table-score-opp-lbl');
    full = String(full || '').trim();
    if (!el || !full) return;
    var first = full.split(' ')[0];
    el.textContent = full.length <= 12 ? full : (first.length > 10 ? first.slice(0, 10) + '…' : first);
    el.title = full;
  }

  window.ChkPanels = {
    chkCount: chkCount, scoreName: scoreName,
    init: init, place: place, stats: stats, add: add, move: move, solo: solo, seed: seed,
    close: function () { if (root) closeAll(); },
    bubble: bubble
  };
})();
