/**
 * chkobba-anim.js — shared animation & card-DOM core.
 *
 * Single source of truth for everything that was previously duplicated between
 * index.html (solo) and play.html (1v1): tempo constants, card HTML builders,
 * the FLIP/scatter table animation, deck-deal flights and the capture fly.
 * The game state machine and socket glue stay page-side; this module is
 * deliberately stateless except for tiny presentation-only memory.
 *
 * Exposed as `window.ChkAnim`. Load before the page's engine IIFE.
 */
(function () {
  'use strict';

  /* ── Tempo — the single knob for all card motion ─────────────────────────
     Every card movement in every mode takes its duration and easing from here.
     Rules for all of them:
     - only transform and opacity move (shadows and glows are separate layers
       whose opacity moves); no size, filter or layout change while a card moves;
     - a card on its way is a copy in the top layer (body, z-index 998–1020),
       never inside the table, panels or bars, so nothing covers or clips it;
     - the real card is hidden until its copy lands, then shown in the same
       frame the copy goes (no gap, no double);
     - travel uses EASE; rows of cards glide over SHIFT_MS with EASE;
     - prefers-reduced-motion: no travel, copies fade where they are
       (REDUCED_MOTION), rows do not glide, the cut card is placed directly.
     Values elsewhere that must stay in step with these:
     - css/turn.css: the hand lift (.22s) and "Your turn!" (shown only once no
       card moves or is about to: js/turn-ui.js);
     - style.css .opp-reveal-inner: --flip-ms is set from BOT_REVEAL_FLIP_MS. */
  /* Every number below comes from js/table-constants.js (one place). */
  var K = window.ChkTableConst;
  var EASE = K.EASE;
  var ANIM_SPEED = 1.0;                      // kept for the pages that read it; durations are final numbers in K
  var DEAL_ANIM_MULT = 1.7 / ANIM_SPEED;
  function dealMs(x) { return Math.max(32, Math.round(x / DEAL_ANIM_MULT)); }
  function animMs(x) { return Math.max(16, Math.round(x / ANIM_SPEED)); }

  /* Capture choreography: the played card LANDS on its target, holds long
     enough to be read, then everything sweeps to the pile together. */
  var CAPTURE_TRAVEL_MS = K.CAPTURE_TRAVEL_MS;
  var CAPTURE_HOLD_MS = K.CAPTURE_HOLD_MS;
  var CAPTURE_SWEEP_MS = K.CAPTURE_SWEEP_MS;
  var CAPTURE_FLY_BASE_MS = CAPTURE_TRAVEL_MS + CAPTURE_HOLD_MS + CAPTURE_SWEEP_MS;
  var CAPTURE_FLY_PER_EXTRA_MS = K.CAPTURE_FLY_PER_EXTRA_MS;
  var CAPTURE_FLY_MIN_MS = K.CAPTURE_FLY_MIN_MS;
  /* A card played to the table, and the others making room for it. */
  var PLAY_MS = K.PLAY_MS;
  var SHIFT_MS = K.SHIFT_MS;
  /* Deals go one card at a time, in the real dealing order (see _dealOrder),
     so each player sees their cards arrive one by one. */
  var DEAL_FLY_MS = K.DEAL_FLY_MS;
  var DEAL_STEP_MS = K.DEAL_STEP_MS;
  var CAPTURE_SYNC_PAD_MS = K.CAPTURE_SYNC_PAD_MS;             // sync buffer, not motion
  var OPP_CAPTURE_REVEAL_MS = K.OPP_CAPTURE_REVEAL_MS;
  var BOT_REVEAL_FLIP_MS = K.BOT_REVEAL_FLIP_MS;               // must match CSS --flip-ms
  var BOT_REVEAL_SETTLE_MS = K.BOT_REVEAL_SETTLE_MS;
  var BOT_REVEAL_WATCHDOG_MS = K.BOT_REVEAL_WATCHDOG_MS;
  var BOT_POST_REVEAL_CAPTURE_MS = K.BOT_POST_REVEAL_CAPTURE_MS;
  var BOT_CHKOBBA_PRE_ANIM_MS = K.BOT_CHKOBBA_PRE_ANIM_MS;
  /* Chkobba: the banner, shake and voice start, and after CHKOBBA_MS the
     swept cards leave for the pile while the banner is still up. The whole
     moment lasts about CHKOBBA_TOTAL_MS. */
  var CHKOBBA_MS = K.CHKOBBA_MS;
  var CHKOBBA_TOTAL_MS = K.CHKOBBA_TOTAL_MS;
  var HAYA_CARD = '7\u2666';                 // 7 of dinari (diamonds)

  /* Mirrors _place_card_in_slots() in app.py — column fill priority [3,1,2,1,3]. */
  var TABLE_COLUMN_PRIORITIES = [3, 1, 2, 1, 3];
  var TABLE_INITIAL_COLUMNS = 5;

  /* ── Pure helpers ────────────────────────────────────────────────────── */
  function isRed(card) { return card && (card.indexOf('♥') >= 0 || card.indexOf('♦') >= 0); }
  function rectObj(r) { return { left: r.left, top: r.top, width: r.width, height: r.height }; }

  function cardStrOnEl(el) {
    if (!el) return '';
    return (el.dataset.cardStr || el.getAttribute('data-card-str') || el.textContent || '').trim();
  }

  // Deterministic hash: same card string → same scatter position.
  function hashStr(s) {
    var h = 0;
    for (var i = 0; i < s.length; i++) { h = ((h << 5) - h) + s.charCodeAt(i); h |= 0; }
    return Math.abs(h);
  }

  function snapshotFlyRects(elements) {
    return elements.map(function (el) {
      try { return rectObj(el.getBoundingClientRect()); }
      catch (e) { return { left: 0, top: 0, width: 0, height: 0 }; }
    });
  }

  /* Accessible name for a card string like "7♦" → "7 of Dinari" (cards.* texts). */
  var SUIT_KEYS = { '♦': 'dinari', '♥': 'hearts', '♠': 'spades', '♣': 'clubs' };
  function cardAriaLabel(cardStr) {
    if (!cardStr || cardStr.length < 2) return cardStr || '';
    var T = window.ChkI18n.t, rank = cardStr.slice(0, -1), suit = SUIT_KEYS[cardStr.slice(-1)];
    if (!suit) return cardStr;
    return T('cards.name', { rank: T('cards.rank.' + rank), suit: T('cards.suit.' + suit) });
  }
  /* Attributes appended to selectable cards so keyboard/SR users can play. */
  function _selAttrs(cardStr) {
    return ' tabindex="0" role="button" aria-label="' + cardAriaLabel(cardStr) + '"';
  }

  /* "7♦" → real card face (idempotent): corner indices plus either a proper
     pip arrangement (A,2–7, laid out like a physical card, bottom pips
     inverted) or a picture of the traditional court (J/Q/K). */
  var _PIP_COUNT = { 'A': 1, '2': 2, '3': 3, '4': 4, '5': 5, '6': 6, '7': 7 };
  /* Picture cards: static/img/court/<rank><suit letter>.webp */
  var _COURT_SUIT = { '♠': 'S', '♥': 'H', '♦': 'D', '♣': 'C' };
  // Versioned URLs from the page (partials/i18n_head.html), so a changed picture is fetched again.
  function courtSrc(rank, suit) {
    var path = 'img/court/' + rank + _COURT_SUIT[suit] + '.webp';
    return (window.CHK_ASSET_URLS && window.CHK_ASSET_URLS[path]) || '/static/' + path;
  }
  // Fetched up front, so a court never appears blank as it is dealt.
  var _courtCache = [];
  ['K', 'Q', 'J'].forEach(function (rank) {
    Object.keys(_COURT_SUIT).forEach(function (suit) {
      var img = new Image(); img.src = courtSrc(rank, suit); _courtCache.push(img);
    });
  });
  function enhance(el) {
    if (el.querySelector('.c-tl')) return; // already enhanced
    var t = el.textContent.trim();
    if (!t || el.classList.contains('card-back') || el.classList.contains('table-slot-empty')) return;
    var suit = t.slice(-1), rank = t.slice(0, -1);
    if (!rank) return;
    el.dataset.cardStr = t;
    var center;
    var n = _PIP_COUNT[rank];
    if (n) {
      var pips = '';
      for (var i = 0; i < n; i++) pips += '<i class="pip">' + suit + '</i>';
      center = '<span class="c-pips pips-' + n + '">' + pips + '</span>';
    } else {
      // The picture carries the suit signs; the letter says what it is worth.
      el.classList.add('court-art');
      center = '<img class="c-art" src="' + courtSrc(rank, suit) + '" alt="" draggable="false" decoding="sync" loading="eager">';
    }
    // Corners show only the rank — the pips/court carry the suit (and its color).
    // 6 and 9 are underlined: the upside-down corner must not read as the other.
    var ul = (rank === '6' || rank === '9') ? ' c-ul' : '';
    el.innerHTML = '<span class="c-tl' + ul + '">' + rank + '</span>' +
                   center +
                   '<span class="c-br' + ul + '">' + rank + '</span>';
  }

  /* ── Table-slot math (mirrors the server's placement) ────────────────── */
  function columnFillPriority(j) {
    return j < TABLE_COLUMN_PRIORITIES.length ? TABLE_COLUMN_PRIORITIES[j] : (10 + j);
  }
  function ensureSlotObjects(slots, idx) {
    while (slots.length <= idx) slots.push({ card: null, table_index: null });
  }
  function firstEmptySlotByPriority(slots) {
    var numCols = Math.max(TABLE_INITIAL_COLUMNS, Math.ceil(slots.length / 2));
    var candidates = [];
    for (var j = 0; j < numCols; j++) {
      var pri = columnFillPriority(j);
      for (var half = 0; half < 2; half++) {
        var idx = 2 * j + half;
        ensureSlotObjects(slots, idx);
        if (slots[idx].card === null) {
          candidates.push({ pri: pri, col: j, half: half, idx: idx });
        }
      }
    }
    if (!candidates.length) return null;
    candidates.sort(function (a, b) {
      if (a.pri !== b.pri) return a.pri - b.pri;
      if (a.col !== b.col) return a.col - b.col;
      return a.half - b.half;
    });
    return candidates[0].idx;
  }
  function columnVisualOrder(j) { return j; }

  /* ── Card HTML builders ──────────────────────────────────────────────── */
  /* Hand fan: rotation + drop per card so the hand arcs like held cards. */
  function _fanVars(i, n) {
    if (n < 2) return '';
    var mid = (n - 1) / 2;
    var fr = (i - mid) * 5;                       // degrees
    var fy = Math.pow(Math.abs(i - mid), 1.6) * 5; // px sag toward the edges
    return ' style="--fr:' + fr.toFixed(1) + 'deg;--fy:' + fy.toFixed(1) + 'px"';
  }
  function buildHand(cards, canSelect) {
    if (!cards || !cards.length) return '<span class="zone-empty">' + window.ChkI18n.t('table.no_cards') + '</span>';
    var sel = canSelect ? ' selectable' : '';
    var n = cards.length;
    return cards.map(function (c, i) {
      return '<div class="card hand-card' + sel + (isRed(c) ? ' red-suit' : '') +
             '" data-hand-index="' + i + '" data-card-str="' + c + '"' + _fanVars(i, n) +
             (canSelect ? _selAttrs(c) : '') + '>' + c + '</div>';
    }).join('');
  }
  /* Apply fan vars to an already-rendered hand (e.g. the server-rendered one). */
  function fanHand(container) {
    if (!container) return;
    var cards = container.querySelectorAll('.hand-card');
    var n = cards.length, mid = (n - 1) / 2;
    if (n < 2) return;
    cards.forEach(function (c, i) {
      c.style.setProperty('--fr', ((i - mid) * 5).toFixed(1) + 'deg');
      c.style.setProperty('--fy', (Math.pow(Math.abs(i - mid), 1.6) * 5).toFixed(1) + 'px');
    });
  }

  function flyClass(cardStr, lastCard, lastBy) {
    if (!cardStr || cardStr !== lastCard) return '';
    return lastBy === 'bot' ? ' fly-from-bot' : ' fly-from-human';
  }

  function slotHtml(slot, sel, lastCard, lastBy) {
    if (!slot || !slot.card) return '<div class="card-spacer"></div>';
    var fly = flyClass(slot.card, lastCard, lastBy);
    var ti = (slot.table_index != null) ? slot.table_index : '';
    return '<div class="card table-card' + (isRed(slot.card) ? ' red-suit' : '') + ' selectable' + fly +
           '" data-table-index="' + ti + '" data-card-str="' + slot.card + '"' +
           _selAttrs(slot.card) + '>' + slot.card + '</div>';
  }

  function buildTable(slots, sel, lastCard, lastBy) {
    if (!slots) return '<p class="felt-empty">' + window.ChkI18n.t('table.empty') + '</p>';
    var hasSome = slots.some(function (s) { return s && s.card; });
    if (!hasSome) return '<p class="felt-empty">' + window.ChkI18n.t('table.empty') + '</p>';
    var html = '';
    for (var i = 0; i < slots.length; i += 2) {
      var colIdx = Math.floor(i / 2);
      var hasCol = (slots[i] && slots[i].card) || (slots[i + 1] && slots[i + 1].card);
      if (colIdx < TABLE_INITIAL_COLUMNS || hasCol) {
        html += '<div class="table-col" style="order:' + columnVisualOrder(colIdx) + '">';
        html += slotHtml(slots[i], sel, lastCard, lastBy);
        html += slotHtml(slots[i + 1], sel, lastCard, lastBy);
        html += '</div>';
      }
    }
    return html;
  }

  function buildRoundEndTableFromSweepCards(cards) {
    if (!cards || !cards.length) return '<p class="felt-empty">' + window.ChkI18n.t('table.empty') + '</p>';
    var html = '';
    for (var i = 0; i < cards.length; i += 2) {
      var c0 = cards[i], c1 = cards[i + 1];
      html += '<div class="table-col">';
      html += c0
        ? '<div class="card table-card' + (isRed(c0) ? ' red-suit' : '') + '" data-table-index="" data-card-str="' + c0 + '">' + c0 + '</div>'
        : '<div class="card table-slot-empty" aria-hidden="true"></div>';
      html += c1
        ? '<div class="card table-card' + (isRed(c1) ? ' red-suit' : '') + '" data-table-index="" data-card-str="' + c1 + '">' + c1 + '</div>'
        : '<div class="card table-slot-empty" aria-hidden="true"></div>';
      html += '</div>';
    }
    return html;
  }

  function buildCapPile(count) {
    if (!count) return '';
    var layers = count >= 20 ? 5 : count >= 12 ? 4 : count >= 5 ? 3 : count >= 2 ? 2 : 1;
    var h = '';
    for (var i = 0; i < layers; i++) h += '<div class="card card-back pile-card"></div>';
    h += '<span class="cap-count">' + count + '</span>';
    return h;
  }

  function buildBotHand(count, hasPending, pendingCard) {
    var h = '';
    // When showing the pending played card, subtract 1 from hidden backs so total
    // visual card count stays equal to the bot's actual hand size (not count+1).
    var hiddenCount = (hasPending && pendingCard) ? Math.max(0, count - 1) : count;
    for (var i = 0; i < hiddenCount; i++) h += '<div class="card card-back"></div>';
    if (hasPending && pendingCard)
      h += '<div class="card bot-capture-card card-back" data-pending-card="' + pendingCard + '" data-revealed="0"></div>';
    if (!hiddenCount && !hasPending) h += '<span class="zone-empty">' + window.ChkI18n.t('table.no_cards') + '</span>';
    return h;
  }

  /* ── Position snapshots + FLIP scatter ───────────────────────────────── */
  function takeSnap(fromEl, isBot) {
    var snap = { played: null, bot: null, table: {} };
    if (fromEl) {
      var r = rectObj(fromEl.getBoundingClientRect());
      if (isBot) snap.bot = r; else snap.played = r;
    }
    var tc = document.getElementById('table-cards');
    if (tc) tc.querySelectorAll('.table-card:not(.table-slot-empty)').forEach(function (el) {
      var cs = el.dataset.cardStr; if (cs) snap.table[cs] = rectObj(el.getBoundingClientRect());
    });
    return snap;
  }

  // Card string last given the cardAppear animation — prevents re-animating the
  // same just-played table card on every subsequent table re-render.
  var _lastAppearedCard = null;

  /* Keep every table card on the felt and clear of the deck: when a big table
     spills over (many columns, small screen), the cards shrink step by step,
     keeping their shape, until they fit. Same rule in every mode. */
  function _overlaps(a, b) {
    return Math.min(a.right, b.right) - Math.max(a.left, b.left) > 1 &&
           Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 1;
  }
  var _fitMemo = { key: '', w: 0, pad: null, base: 0 };
  // Per felt size: the biggest table seen to fit with full-size cards.
  var _roomy = {};
  // From the slot string: columns, the tallest column (in cards) and cards.
  function _shape(occ) {
    var cols = occ.split('|').filter(function (c) { return c.length; });
    if (!cols.length) cols = [occ];
    var rows = 0, n = 0;
    cols.forEach(function (c) {
      var k = (c.match(/1/g) || []).length;
      n += k; rows = Math.max(rows, c.length);
    });
    return { cols: cols.length, rows: rows, n: n };
  }
  // Extra room on the right or below the table cards (pad {r, b}), or none.
  function _pad(container, pad, basePad) {
    if (pad && pad.r) container.style.paddingRight = (basePad.r + pad.r) + 'px';
    else container.style.removeProperty('padding-right');
    if (pad && pad.b) container.style.paddingBottom = (basePad.b + pad.b) + 'px';
    else container.style.removeProperty('padding-bottom');
  }
  function fitTable(container) {
    container = container || document.getElementById('table-cards');
    var felt = container && container.closest('.felt');
    if (!felt) return;
    // Same felt size and the same slots filled as last time: reuse the answer
    // (the search below costs a layout per step; this runs on every render).
    // Every slot, inside its column: '1' a card, '0' an empty slot, '|' a new column.
    var occ = '';
    container.querySelectorAll('.table-card, .table-col').forEach(function (n) {
      occ += n.classList.contains('table-col') ? '|' : (n.classList.contains('table-slot-empty') ? '0' : '1');
    });
    var deckLayers = felt.querySelectorAll('.deck-badge .pile-card').length;
    var fs = _feltSize(felt);
    var memoKey = fs.w + 'x' + fs.h + ':' + occ + ':' + deckLayers;
    if (memoKey === _fitMemo.key) {
      if (_fitMemo.w && _fitMemo.w < _fitMemo.base) {
        container.style.setProperty('--card-w', _fitMemo.w.toFixed(1) + 'px');
        container.style.setProperty('--card-h', (_fitMemo.w * _fitMemo.ratio).toFixed(1) + 'px');
      } else {
        container.style.removeProperty('--card-w');
        container.style.removeProperty('--card-h');
      }
      _pad(container, _fitMemo.pad, _fitMemo.basePad);
      return;
    }
    container.style.removeProperty('--card-w');
    container.style.removeProperty('--card-h');
    _pad(container, null, 0);
    // No more columns, no taller column and no bigger deck than a table that
    // fitted at full size here: it fits too, without measuring anything.
    var shape = _shape(occ), roomy = _roomy[fs.w + 'x' + fs.h];
    if (roomy && shape.cols <= roomy.cols && shape.rows <= roomy.rows && shape.n <= roomy.n &&
        deckLayers <= roomy.deck) {
      _fitMemo = { key: memoKey, w: Infinity, pad: null, base: 0, ratio: 1, basePad: null };
      return;
    }
    var cards = container.querySelectorAll('.table-card:not(.table-slot-empty)');
    if (!cards.length) return;
    // Measured, not read from CSS: the variables may hold min()/calc().
    var base = cards[0].offsetWidth, ratio = cards[0].offsetHeight / base;
    if (!(base > 0 && ratio > 0)) return;
    var deck = felt.querySelector('.deck-badge');
    // The deck as seen: its count and its fanned stack (which spreads beyond the badge).
    function deckRect() {
      if (!deck) return null;
      var u = null;
      [deck].concat(Array.from(deck.querySelectorAll('.pile-card, .deck-count'))).forEach(function (n) {
        var r = n.getBoundingClientRect();
        if (!r.width || !r.height || getComputedStyle(n).visibility === 'hidden') return;
        u = u ? { left: Math.min(u.left, r.left), top: Math.min(u.top, r.top),
                  right: Math.max(u.right, r.right), bottom: Math.max(u.bottom, r.bottom) }
              : { left: r.left, top: r.top, right: r.right, bottom: r.bottom };
      });
      if (u) { u.width = u.right - u.left; u.height = u.bottom - u.top; }
      return u;
    }
    var cs0 = getComputedStyle(container);
    var basePad = { r: parseFloat(cs0.paddingRight) || 0, b: parseFloat(cs0.paddingBottom) || 0 };
    var EDGE = 6;   // stay inside the felt's rim
    function set(w, pad) {
      if (w < base) {
        container.style.setProperty('--card-w', w.toFixed(1) + 'px');
        container.style.setProperty('--card-h', (w * ratio).toFixed(1) + 'px');
      } else {
        container.style.removeProperty('--card-w');
        container.style.removeProperty('--card-h');
      }
      _pad(container, pad, basePad);
    }
    function fits() {
      var f = felt.getBoundingClientRect(), d = deckRect();
      for (var i = 0; i < cards.length; i++) {
        var r = cards[i].getBoundingClientRect();
        if (r.left < f.left + EDGE || r.right > f.right - EDGE || r.top < f.top + EDGE || r.bottom > f.bottom - EDGE) return false;
        if (d && d.width && _overlaps(r, { left: d.left - 3, right: d.right + 3, top: d.top - 3, bottom: d.bottom + 3 })) return false;
      }
      return true;
    }
    // Largest size that fits: the cards centred, or raised above the deck, or
    // moved left of its strip (the first that keeps them biggest wins).
    var dr = deckRect();
    var ways = [null];
    if (dr && dr.width) {
      ways.push({ b: dr.height + 6 }, { b: 2 * (dr.height + 6) }, { r: dr.width + 6 });
    }
    var best = null;
    ways.forEach(function (pad) {
      for (var w = base; w >= 34; w *= 0.96) {
        if (best && w <= best.w) return;
        set(w, pad);
        if (fits()) { best = { w: w, pad: pad }; return; }
      }
    });
    if (best) set(best.w, best.pad); else set(34, null);
    if (best && best.w >= base && !best.pad) {
      var rk = fs.w + 'x' + fs.h, was = _roomy[rk];
      if (!was || (shape.cols >= was.cols && shape.rows >= was.rows && shape.n >= was.n && deckLayers >= was.deck)) {
        _roomy[rk] = { cols: shape.cols, rows: shape.rows, n: shape.n, deck: deckLayers };
      }
    }
    _fitMemo = { key: memoKey, w: best ? best.w : 34, pad: best ? best.pad : null, base: base, ratio: ratio,
                 basePad: basePad };
  }
  /* The felt's size, kept by a ResizeObserver: reading clientWidth right
     after the table is redrawn forced a layout on every play, even when the
     answer was remembered. A change of size fits the table again. */
  var _felts = [];
  function _feltSize(felt) {
    for (var i = 0; i < _felts.length; i++) {
      var f = _felts[i];
      if (f.el !== felt) continue;
      if (f.live) { f.w = felt.clientWidth; f.h = felt.clientHeight; }   // no ResizeObserver
      return f;
    }
    var s = { el: felt, w: felt.clientWidth, h: felt.clientHeight };
    _felts.push(s);
    if (window.ResizeObserver) {
      new ResizeObserver(function () {
        var w = felt.clientWidth, h = felt.clientHeight;
        if (w === s.w && h === s.h) return;
        s.w = w; s.h = h;
        requestAnimationFrame(function () { fitTable(); });
      }).observe(felt);
    } else {
      s.live = true;
    }
    return s;
  }
  var _fitTimer = null;
  window.addEventListener('resize', function () {
    clearTimeout(_fitTimer);
    _fitTimer = setTimeout(function () { fitTable(); }, 120);
  });

  function scatterAndFlip(container, snap) {
    var cards = Array.from(container.querySelectorAll('.table-card'));
    cards.forEach(function (c) {
      if (c.classList.contains('table-slot-empty')) return;
      var cs = c.dataset.cardStr || '';
      var h = hashStr(cs);
      var idx = Array.from(c.parentNode.children).indexOf(c);
      var top = (idx % 2 === 0);
      // A slight hand-placed look, small enough that neighbours never touch.
      var yb = top ? -2 : 2;
      c.style.setProperty('--rx', (((h % 11) - 5) * 0.5).toFixed(1) + 'deg');
      c.style.setProperty('--tx', ((Math.floor(h / 17) % 5) - 2).toFixed(1) + 'px');
      c.style.setProperty('--ty', (yb + ((Math.floor(h / 31) % 5) - 2)).toFixed(1) + 'px');
    });
    fitTable(container);   // after the offsets, which move cards a few pixels
    if (!snap) {
      var appearCard = container.querySelector('.fly-from-human,.fly-from-bot');
      // Only play the appear animation when this card genuinely just landed —
      // not on every table re-render (which made an unchanged card "refresh").
      if (appearCard) {
        var acs = appearCard.dataset.cardStr || '';
        if (acs && acs !== _lastAppearedCard) {
          appearCard.style.animation = 'cardAppear .25s ease';
          _lastAppearedCard = acs;
        }
      }
      return;
    }
    var newCard = container.querySelector('.fly-from-human,.fly-from-bot');
    var fromBot = newCard && newCard.classList.contains('fly-from-bot');
    if (newCard) {
      newCard.classList.remove('fly-from-human', 'fly-from-bot');
      // Already on the table before this redraw: it was played earlier and
      // only slides, it does not fly in again from the player.
      if (snap.table && snap.table[newCard.dataset.cardStr]) newCard = null;
      else if (newCard.dataset.cardStr) _lastAppearedCard = newCard.dataset.cardStr;
    }
    var fromRect = fromBot ? snap.bot : snap.played;
    var toAnim = [], moves = [];
    // Every position is read before anything is written: reading after each
    // card's transform forced one layout per card (the slow frame after an
    // opponent's card is revealed).
    cards.forEach(function (c) {
      if (c.classList.contains('table-slot-empty')) return;
      var isNew = (c === newCard);
      var old = isNew ? fromRect : (snap.table && snap.table[c.dataset.cardStr]);
      if (!old) return;
      // The played card flies above the page, not inside the felt: the felt
      // clips its children (rounded corners), which used to cut off the card
      // while it was still crossing the felt's edge.
      if (isNew) { toAnim.push({ el: c, isNew: true, from: old }); return; }
      moves.push({ c: c, old: old, nr: c.getBoundingClientRect() });
    });
    // The played card takes off while the layout is still clean.
    toAnim.forEach(function (it) { if (!REDUCED_MOTION) _flyIn(it.el, it.from); });
    moves.forEach(function (m) {
      var c = m.c, old = m.old, nr = m.nr, isNew = false;
      var dx = (old.left + old.width / 2) - (nr.left + nr.width / 2);
      var dy = (old.top + old.height / 2) - (nr.top + nr.height / 2);
      if (!isNew && Math.abs(dx) < 1.5 && Math.abs(dy) < 1.5) return;
      var rx = c.style.getPropertyValue('--rx') || '0deg';
      var tx = c.style.getPropertyValue('--tx') || '0px';
      var ty = c.style.getPropertyValue('--ty') || '0px';
      c.style.animation = 'none'; c.style.transition = 'none';
      c.style.zIndex = isNew ? '50' : '20';
      c.style.transform = 'rotate(' + rx + ') translate(' + tx + ',' + ty + ')' +
                          ' translate(' + dx.toFixed(1) + 'px,' + dy.toFixed(1) + 'px)' +
                          (isNew ? ' scale(1.05)' : '');
      toAnim.push({ el: c, isNew: isNew });
    });
    if (!toAnim.length) return;
    function settle(it) {
      it.el.style.zIndex = ''; it.el.style.transition = ''; it.el.style.animation = '';
      it.el.style.willChange = '';
    }
    toAnim.forEach(function (it) {
      if (REDUCED_MOTION) { it.el.style.transform = ''; settle(it); return; }
      if (it.isNew) return;                     // already on its way
      requestAnimationFrame(function () {
        requestAnimationFrame(function () {
          var ms = it.isNew ? PLAY_MS : SHIFT_MS;
          it.el.style.willChange = 'transform';
          it.el.style.transition = 'transform ' + ms + 'ms ' + EASE;
          it.el.style.transform = '';
          setTimeout(function () { settle(it); }, ms + 20);
        });
      });
    });
  }

  /* A card played to the table: a copy on top of everything travels from
     where it was played (hand or opponent) to its resting place, then the real
     table card is shown under it. Nothing can cover or clip it on the way. */
  var _flyingIn = null;
  /* Hides the table card with this value until its flight lands. A style rule,
     not just the element: a state update during the flight redraws the table
     with a new element for the same card, which used to show up early. */
  function _hideLanding(cardStr) {
    if (!cardStr || !document.head) return null;
    var s = document.createElement('style');
    var v = String(cardStr).replace(/["\\]/g, '\\$&');
    s.textContent = '.table-card[data-card-str="' + v + '"]:not(.card-in-flight){visibility:hidden !important}';
    document.head.appendChild(s);
    return s;
  }
  function _flyIn(el, from, opts) {
    if (!from || REDUCED_MOTION || !document.body) return false;
    var to = el.getBoundingClientRect();
    if (!to.width) return false;
    if (_flyingIn && _flyingIn.ghost.parentNode) _flyingIn.done();
    var g = _ghost(el, from);
    // From a card shown at another size (the cut popup): start at that size.
    if (opts && opts.matchSize && g.w) g.el.style.transform += ' scale(' + (from.width / g.w).toFixed(3) + ')';
    g.el.style.zIndex = '999';
    el.style.visibility = 'hidden';
    var hideRule = _hideLanding(el.dataset && el.dataset.cardStr);
    document.body.appendChild(g.el);
    var dx = (to.left + to.width / 2) - g.cx, dy = (to.top + to.height / 2) - g.cy;
    var flyAnim = _arcFly(g.el, dx, dy, { dur: PLAY_MS, endRot: g.rot, endScale: 1, arc: 0.6,
                                          shadowEnd: '0 6px 16px rgba(0,0,0,.55)' });
    var job = { ghost: g.el, card: el.dataset && el.dataset.cardStr };
    var live = _track(function () {
      el.style.visibility = '';
      if (hideRule && hideRule.parentNode) hideRule.parentNode.removeChild(hideRule);
      if (g.el.parentNode) g.el.parentNode.removeChild(g.el);
      if (_flyingIn === job) _flyingIn = null;
    });
    job.done = live.end;
    _flyingIn = job;
    _landOn(flyAnim, PLAY_MS + 700, job.done);
    return true;
  }

  /* The cut card: the page notes where the popup showed it just before the
     popup closes; the deal then flies it from there to the hand or the table. */
  var _cutFrom = null;
  function noteCutCard(el) {
    var r = el && el.getBoundingClientRect();
    _cutFrom = r && r.width ? { card: cardStrOnEl(el), r: rectObj(r), t: Date.now() } : null;
  }

  /* ── Flights: deck deals + capture fly ───────────────────────────────── */
  // Deck stack can be hidden or not laid out yet — avoid (0,0) top-left fly origin.
  function getDeckFlyOrigin() {
    var deck = document.querySelector('.deck-stack');
    if (deck) {
      var dr = deck.getBoundingClientRect();
      if (dr.width > 8 && dr.height > 8)
        return { x: dr.left + dr.width / 2, y: dr.top + dr.height / 2 };
    }
    var felt = document.querySelector('.felt-cards') || document.querySelector('.felt') || document.querySelector('.board');
    if (felt) {
      var fr = felt.getBoundingClientRect();
      if (fr.width > 8 && fr.height > 8)
        return { x: fr.right - Math.min(64, fr.width * 0.1), y: fr.top + Math.min(80, fr.height * 0.14) };
    }
    var w = window.innerWidth, h = window.innerHeight;
    return { x: w * 0.86, y: h * 0.26 };
  }

  function pileFlyDurationMs(base, n) {
    base = base || CAPTURE_FLY_BASE_MS;
    n = n || 0;
    if (n <= 1) return CAPTURE_FLY_MIN_MS;
    return base + Math.min(5, n - 2) * CAPTURE_FLY_PER_EXTRA_MS;
  }

  /* ── Flight physics ──────────────────────────────────────────────────────
     Cards travel along a slight ARC (not a straight line), rotate in flight
     toward their landing angle, and get a lift-then-settle shadow: the shadow
     grows and softens mid-flight (card "picked up") and tightens on landing.
     Uses the Web Animations API; falls back to the old straight transition
     where unsupported, and jumps instantly under prefers-reduced-motion. */
  var REDUCED_MOTION = !!(window.matchMedia &&
    window.matchMedia('(prefers-reduced-motion: reduce)').matches);

  /* Sound gate + haptics (shared micro-feedback). */
  /* Every sound goes through the audio manager (static/js/audio.js), which
     owns mute, volume and de-duplication. Old names are mapped there. */
  function _soundOn() { return !!(window.ChkAudio && window.ChkAudio.effectsOn()); }
  function _sfx(kind) {
    try { if (window.ChkAudio) window.ChkAudio.play(window.ChkAudio.legacy(kind)); } catch (e) {}
  }
  // Profile → Settings → Vibrations (window.CHK_SOUND_PREF.vibrate) turns these off too.
  function haptic(pattern) {
    if ((window.CHK_SOUND_PREF || {}).vibrate === false) return;
    try { if (navigator.vibrate) navigator.vibrate(pattern); } catch (e) {}
  }

  /* ── Live flights ────────────────────────────────────────────────────────
     Every moving copy is registered here, so all of them can be ended at once
     when the tab is hidden or the window is resized: ending a flight removes
     the copy and shows the real card, which the layout already has in the
     right place. Pages hear 'chk-anim-flush' and redraw from their state. */
  var _live = [];
  function _track(end) {
    var job = { ended: false };
    job.end = function () {
      if (job.ended) return;
      job.ended = true;
      var i = _live.indexOf(job);
      if (i >= 0) _live.splice(i, 1);
      if (!_live.length) document.documentElement.classList.remove('chk-flying');
      try { end(); } catch (e) {}
    };
    _live.push(job);
    document.documentElement.classList.add('chk-flying');
    return job;
  }
  function finishAll(reason) {
    var jobs = _live.slice();
    jobs.forEach(function (j) { j.end(); });
    document.querySelectorAll('.card-in-flight, .chk-particle, .fx-banner, .felt-flash').forEach(function (e) {
      if (e.parentNode) e.parentNode.removeChild(e);
    });
    try { window.dispatchEvent(new CustomEvent('chk-anim-flush', { detail: { reason: reason || '' } })); } catch (e) {}
    return jobs.length;
  }
  function flightsActive() { return _live.length; }
  /* Calls fn once nothing flies any more (polled; at most maxMs, then it goes anyway). The next
     step of a move - a deal, the next card - starts from here, never from a guess at when the
     previous one ends: two moves are never on the table at once. */
  function whenIdle(fn, maxMs) {
    var t0 = Date.now(), cap = maxMs || 1500;
    (function check() {
      var busy = _live.length || document.querySelector('body > .card-in-flight, body > .opp-reveal-card, body > .fly-layer');
      if (!busy || Date.now() - t0 > cap) { fn(); return; }
      setTimeout(check, 24);
    })();
  }

  /* Compositor-only motion: flights animate transform and opacity. A copy
     gets will-change while it moves; it is removed when it lands. */
  function _flying(el) {
    el.classList.add('card-in-flight');
    el.style.willChange = 'transform, opacity';
  }
  /* Lift shadow / glow as a child whose opacity is animated (box-shadow
     itself would be repainted every frame). */
  function _layer(el, cls) {
    var l = document.createElement('span');
    l.className = 'fly-layer ' + cls;
    l.setAttribute('aria-hidden', 'true');
    el.appendChild(l);
    return l;
  }

  function _arcFly(clone, dx, dy, o) {
    o = o || {};
    var dur = o.dur || 600;
    var endRot = o.endRot || 0;
    var endScale = o.endScale != null ? o.endScale : 1;
    var fade = o.fade;      // final opacity (undefined = stay opaque)
    var endT = 'translate(' + dx.toFixed(1) + 'px,' + dy.toFixed(1) + 'px)' +
               ' rotate(' + endRot + 'deg) scale(' + endScale + ')';
    _flying(clone);

    if (REDUCED_MOTION) {
      // No travel: the copy fades where it is over the same time; the real
      // card fades in when the caller shows it (_reveal).
      if (clone.animate) return clone.animate([{ opacity: 1 }, { opacity: 0 }],
        { duration: Math.round(dur * 0.6), delay: o.delay || 0, fill: 'both' });
      clone.style.opacity = '0';
      return null;
    }
    if (!clone.animate) {  // legacy fallback: straight line, same timing contract
      clone.style.transition = 'transform ' + dur + 'ms cubic-bezier(.2,.8,.2,1)' +
        (fade != null ? ', opacity ' + Math.round(dur * 0.35) + 'ms ease ' + Math.round(dur * 0.65) + 'ms' : '');
      if (o.delay) clone.style.transitionDelay = o.delay + 'ms';
      clone.style.transform = endT;
      if (fade != null) clone.style.opacity = String(fade);
      return null;
    }

    var dist = Math.sqrt(dx * dx + dy * dy) || 1;
    // Perpendicular bulge, biased upward so cards arc over the table.
    var px = -dy / dist, py = dx / dist;
    if (py > 0) { px = -px; py = -py; }
    var bulge = Math.min(56, dist * 0.16) * (o.arc != null ? o.arc : 1);
    var mx = dx / 2 + px * bulge, my = dy / 2 + py * bulge;
    var midScale = o.midScale != null ? o.midScale : Math.max(endScale, 1.05);
    // Real 3D: the card rises off the table (translateZ toward the camera) and
    // pitches slightly (rotateX) at the top of its flight, then lands flat.
    // perspective() is per-element, so no ancestor/stacking side effects.
    var zLift = Math.min(50, dist * 0.12);
    var pitch = Math.min(12, 4 + dist * 0.02);
    // The copies carry their transform inline (_ghost): no style pass needed.
    var start = clone.style.transform || getComputedStyle(clone).transform;
    if (!start || start === 'none') start = 'matrix(1,0,0,1,0,0)';

    var frames = [
      { transform: start, offset: 0, easing: 'cubic-bezier(.3,.1,.5,1)' },
      { transform: 'perspective(900px) translate(' + mx.toFixed(1) + 'px,' + my.toFixed(1) + 'px)' +
                   ' translateZ(' + zLift.toFixed(0) + 'px) rotateX(' + pitch.toFixed(1) + 'deg)' +
                   ' rotate(' + (endRot * 0.5).toFixed(1) + 'deg) scale(' + midScale + ')',
        offset: 0.55, easing: 'cubic-bezier(.35,.2,.25,1)' }
    ];
    if (fade != null) frames.push({ opacity: 1, offset: 0.7 });
    frames.push({ transform: 'perspective(900px) translate' +
                  '(' + dx.toFixed(1) + 'px,' + dy.toFixed(1) + 'px)' +
                  ' translateZ(0px) rotateX(0deg)' +
                  ' rotate(' + endRot + 'deg) scale(' + endScale + ')',
                  opacity: fade != null ? fade : 1, offset: 1 });
    var timing = { duration: dur, delay: o.delay || 0, fill: 'both' };
    var anim = clone.animate(frames, timing);
    // Lifted: a bigger, softer shadow grows mid-flight and goes on landing.
    _layer(clone, 'fly-lift').animate(
      [{ opacity: 0 }, { opacity: 1, offset: 0.55 }, { opacity: 0 }], timing);
    return anim;
  }

  /* A flight ends when ITS animation has finished, never on a timer counted from when it was asked
     for: the animation starts a frame or two later (more under load), and a timer that ends the
     copy first cuts the flight short. fallbackMs only covers an animation that never starts. */
  function _landOn(anim, fallbackMs, fn) {
    var done = false;
    function f() { if (done) return; done = true; fn(); }
    if (anim && anim.finished) anim.finished.then(f, f);
    setTimeout(f, fallbackMs);
  }
  /* Same for a group of copies started together (a capture sweep). */
  function _landAllOn(els, fallbackMs, fn) {
    var done = false;
    function f() { if (done) return; done = true; fn(); }
    var tries = 0;
    setTimeout(function chk() {
      var running = els.some(function (e) {
        return e && e.getAnimations && e.getAnimations({ subtree: true }).some(function (a) {
          var t = a.effect && a.effect.getComputedTiming ? a.effect.getComputedTiming() : null;
          return (a.playState === 'running' || a.playState === 'pending') && (!t || isFinite(t.endTime));
        });
      });
      if (running && tries++ < 25) setTimeout(chk, 30); else f();
    }, fallbackMs);
  }

  /* The real card appears where it belongs; under reduced motion it fades in. */
  function _reveal(el) {
    if (!el) return;
    el.style.visibility = 'visible';
    if (REDUCED_MOTION && el.animate) el.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 180 });
  }

  /* Landing flip: a card that flew face-down turns over as it arrives (deal).
     Reuses the .opp-reveal-* flip CSS; the wrapper is fixed at the card's rect. */
  function _landingFlip(el) {
    if (REDUCED_MOTION) { _reveal(el); return; }
    var r;
    try { r = el.getBoundingClientRect(); } catch (e) { r = null; }
    if (!r || r.width < 2) { el.style.visibility = 'visible'; return; }
    var ms = K.LANDING_FLIP_MS;
    var wrap = document.createElement('div');
    wrap.className = 'opp-reveal-card';
    wrap.style.position = 'fixed';
    wrap.style.left = (r.left + r.width / 2) + 'px';
    wrap.style.top = (r.top + r.height / 2) + 'px';
    wrap.style.width = r.width + 'px';
    wrap.style.height = r.height + 'px';
    wrap.style.zIndex = '998';
    wrap.style.setProperty('--flip-ms', ms + 'ms');
    var inner = document.createElement('div'); inner.className = 'opp-reveal-inner';
    var front = document.createElement('div'); front.className = 'card-back opp-reveal-face opp-reveal-front';
    var back = el.cloneNode(true);
    back.className = el.className + ' opp-reveal-face opp-reveal-back';
    back.classList.remove('selectable');
    back.style.visibility = 'visible';
    inner.appendChild(front); inner.appendChild(back); wrap.appendChild(inner);
    wrap.classList.add('card-in-flight');
    inner.style.willChange = 'transform';
    document.body.appendChild(wrap);
    var job = _track(function () {
      el.style.visibility = 'visible';
      if (wrap.parentNode) wrap.parentNode.removeChild(wrap);
    });
    requestAnimationFrame(function () { wrap.classList.add('flipping'); });
    setTimeout(job.end, ms + 30);
  }

  /* An opponent's card turns face up where it was held — the same flip in
     every mode (bot, online, 2v2). zone: the positioned element the flip sits
     in; ar: the held card's rect (the flip starts at that size and grows);
     pos: optional {x, y} centre inside the zone (default: the held card's
     centre). onFlip runs as the turn starts; returning false cancels it (the
     caller moved on). Returns the flip element; the caller removes it. */
  // The reveal card's full width, per window size (measuring it each time
  // forced a layout right after it was added).
  var _revealW = {};
  function revealCard(zone, ar, cardStr, pos, onFlip, zoneRect) {
    var zr = zoneRect || zone.getBoundingClientRect();
    var reveal = document.createElement('div');
    reveal.className = 'opp-reveal-card';
    // In the top layer, like every card on the move: placed by the zone, but
    // never painted under the table (a 2v2 side seat's card overlaps the felt).
    reveal.style.position = 'fixed';
    reveal.style.zIndex = '998';
    reveal.style.left = (zr.left + (pos ? pos.x : ar.left - zr.left + ar.width / 2)) + 'px';
    reveal.style.top = (zr.top + (pos ? pos.y : ar.top - zr.top + ar.height / 2)) + 'px';
    reveal.style.setProperty('--flip-ms', BOT_REVEAL_FLIP_MS + 'ms');
    var inner = document.createElement('div');
    inner.className = 'opp-reveal-inner';
    var front = document.createElement('div');
    front.className = 'card-back opp-reveal-face opp-reveal-front';
    var face = document.createElement('div');
    face.className = 'card opp-reveal-face opp-reveal-back' + (isRed(cardStr) ? ' red-suit' : '');
    face.textContent = cardStr;
    enhance(face);
    inner.appendChild(front);
    inner.appendChild(face);
    reveal.appendChild(inner);
    document.body.appendChild(reveal);
    var wk = window.innerWidth + 'x' + window.innerHeight;
    var fullW = _revealW[wk] || (_revealW[wk] = reveal.offsetWidth) || ar.width;
    var startScale = (fullW > 0 && ar.width > 0) ? Math.min(1, ar.width / fullW) : 1;
    inner.style.setProperty('--start-scale', startScale.toFixed(3));
    requestAnimationFrame(function () {
      requestAnimationFrame(function () {
        if (!reveal.parentNode) return;
        if (onFlip && onFlip() === false) return;
        reveal.classList.add('flipping');
      });
    });
    return reveal;
  }

  /* A face-up copy of a card at a screen rect, in the top layer (the played
     card on its way from a reveal to the table or a pile). */
  function floatingCard(cardStr, r) {
    var temp = document.createElement('div');
    temp.className = 'card' + (isRed(cardStr) ? ' red-suit' : '');
    temp.textContent = cardStr;
    enhance(temp);
    temp.style.cssText = 'position:fixed;left:' + r.left + 'px;top:' + r.top + 'px;width:' + r.width +
      'px;height:' + r.height + 'px;margin:0;z-index:998;pointer-events:none;';
    document.body.appendChild(temp);
    return temp;
  }

  function _cssPx(name, fallback) {
    var v = parseFloat(getComputedStyle(document.documentElement).getPropertyValue(name));
    return v > 0 ? v : fallback;
  }

  /* A fixed-position copy of a card, sized to its untransformed footprint and
     centred where the original is on screen. */
  function _ghost(el, r) {
    var w = el.offsetWidth, h = el.offsetHeight;
    var isBack = el.classList.contains('card-back');
    if (!w || !h) {                       // already detached from the DOM
      w = _cssPx(isBack ? '--card-back-w' : '--card-w', r.width);
      h = _cssPx(isBack ? '--card-back-h' : '--card-h', r.height);
    }
    var rot = parseFloat(el.style.getPropertyValue('--rx') || el.style.getPropertyValue('--fr')) || 0;
    var c = el.cloneNode(true);
    c.classList.remove('capture-flash', 'chkobba-glow', 'fly-from-human', 'fly-from-bot',
                       'bot-capture-card', 'selectable', 'selected', 'highlighted',
                       'valid-capture', 'is-played');
    var cx = r.left + r.width / 2, cy = r.top + r.height / 2;
    c.style.cssText += ';position:fixed;left:' + (cx - w / 2) + 'px;top:' + (cy - h / 2) + 'px;width:' +
      w + 'px;height:' + h + 'px;margin:0;pointer-events:none;visibility:visible;opacity:1;' +
      'animation:none;transition:none;transform-origin:50% 50%;transform:rotate(' + rot + 'deg)';
    return { el: c, cx: cx, cy: cy, w: w, rot: rot, card: cardStrOnEl(el) };
  }

  function _tf(dx, dy, rot, scale) {
    return 'translate(' + dx.toFixed(1) + 'px,' + dy.toFixed(1) + 'px) rotate(' + rot.toFixed(1) +
           'deg) scale(' + scale.toFixed(3) + ')';
  }

  /* items: captured table cards followed by the played card (always last).
     Phase 1 the played card lands on the captured ones, phase 2 they all lift
     and glow so the player can read the move, phase 3 they gather and leave. */
  function _tfY(dx, dy, rot, scale, ry) {
    return 'perspective(800px) ' + _tf(dx, dy, rot, scale) + ' rotateY(' + ry.toFixed(1) + 'deg)';
  }

  /* 7aya: the 7 of dinari lifts, turns over once (back, then face up), a
     gold shine crosses it and "7aya!" appears above it. It runs inside the
     capture's own timing, so it adds no wait. */
  function _hayaFrames(it, travelEnd, holdEnd, gather, exit, duration, small) {
    var lift = -Math.max(26, it.w * 0.38);
    var back = document.createElement('div');
    back.className = 'haya-back';
    var shine = document.createElement('div');
    shine.className = 'haya-shine';
    shine.style.setProperty('--shine-delay', Math.round(duration * holdEnd * 0.8) + 'ms');
    it.el.style.transformStyle = 'preserve-3d';
    it.el.appendChild(back);
    it.el.appendChild(shine);
    it.el.style.zIndex = '1020';
    var flipStart = travelEnd * 0.55, flipEnd = holdEnd * 0.82;
    setTimeout(function () { _hayaCue(it.cx, it.cy + lift - it.w * 1.2, small); }, Math.round(duration * flipStart));
    return [
      { offset: 0, transform: _tfY(0, 0, it.rot, 1, 0), easing: 'cubic-bezier(.3,.1,.35,1)' },
      { offset: flipStart, transform: _tfY(0, lift, 0, 1.25, 0), easing: 'ease-in-out' },
      { offset: flipEnd, transform: _tfY(0, lift, 0, 1.25, 360), easing: 'ease-out' },
      { offset: holdEnd, transform: _tfY(0, lift + 4, 0, 1.2, 360), easing: 'cubic-bezier(.5,0,.35,1)' },
      { offset: holdEnd + (1 - holdEnd) * 0.38, transform: _tfY(gather.x, gather.y, gather.r, 0.98, 360),
        opacity: 1, easing: 'cubic-bezier(.35,.15,.3,1)' },
      { offset: 0.94, opacity: 1 },
      { offset: 1, transform: _tfY(exit.x, exit.y, exit.r, exit.s, 360), opacity: 0.35 }
    ];
  }

  /* small: the other team's 7aya in 2v2 (a smaller word, no buzz). */
  function _hayaCue(cx, cy, small) {
    _banner(window.ChkI18n.t('fx.haya'), small ? 'fx-haya fx-small' : 'fx-haya', cx, Math.max(40, cy), animMs(950));
    _sfx('haya');
    if (!small) haptic([15, 30, 15]);
  }

  function _captureFly(items, targetSelector, duration, small, pre) {
    var played = items[items.length - 1], taken = items.slice(0, -1);
    var k = duration / CAPTURE_FLY_BASE_MS;
    var travelEnd = Math.min(0.4, CAPTURE_TRAVEL_MS * k / duration);
    var holdEnd = travelEnd + CAPTURE_HOLD_MS * k / duration;
    var lx = 0, ly = 0;
    taken.forEach(function (t) { lx += t.cx / taken.length; ly += t.cy / taken.length; });
    // Offset from what it takes, so both stay readable.
    lx += played.w * (taken.length === 1 ? 0.34 : 0.05);
    ly += played.w * (taken.length === 1 ? 0.30 : 0.12);

    // The pile and the sizes, measured by the caller before it wrote anything.
    var tr = pre && pre.tr;
    if (!tr) {
      var target = document.querySelector(targetSelector);
      tr = target && target.getBoundingClientRect();
    }
    if (!tr) { items.forEach(function (it) { it.el.remove(); }); return; }
    var px = tr.left + tr.width / 2, py = tr.top + tr.height / 2;
    var endScale = pre && pre.endScale ? pre.endScale : _cssPx('--card-back-w', 60) / _cssPx('--card-w', 90);

    var timing = { duration: duration, fill: 'both' };
    var gather0 = holdEnd + (1 - holdEnd) * 0.38;
    items.forEach(function (it, i) {
      var isPlayed = (it === played);
      _flying(it.el);
      it.el.style.zIndex = String(isPlayed ? 1010 : 1000 + i);
      var dx = px - it.cx, dy = py - it.cy;
      var landX = isPlayed ? lx - it.cx : 0, landY = isPlayed ? ly - it.cy : 0;
      var landRot = isPlayed ? 7 : it.rot;
      // The gold "read the move" glow: its own layer, only its opacity moves.
      var isHaya = it.card === HAYA_CARD;
      _layer(it.el, isHaya ? 'fly-glow fly-glow-haya' : 'fly-glow').animate([
        { opacity: 0 }, { opacity: 0, offset: travelEnd * 0.8 }, { opacity: 1, offset: travelEnd },
        { opacity: 1, offset: holdEnd }, { opacity: 0, offset: gather0 }, { opacity: 0 }], timing);
      var frames = [{ offset: 0, transform: _tf(0, 0, it.rot, 1), easing: 'cubic-bezier(.3,.1,.35,1)' }];
      if (isPlayed) {
        frames.push({ offset: travelEnd * 0.55,
                      transform: _tf(landX * 0.6, landY * 0.6 - 22, landRot * 0.5, 1.14),
                      easing: 'cubic-bezier(.3,.45,.4,1)' });
        _layer(it.el, 'fly-lift').animate([{ opacity: 0 }, { opacity: 1, offset: travelEnd * 0.55 },
                                           { opacity: 0, offset: travelEnd }, { opacity: 0 }], timing);
      }
      frames.push({ offset: travelEnd, transform: _tf(landX, landY, landRot, 1.0), easing: 'ease-out' });
      frames.push({ offset: travelEnd + (holdEnd - travelEnd) * 0.45,
                    transform: _tf(landX, landY - 7, landRot, 1.07), easing: 'ease-in-out' });
      frames.push({ offset: holdEnd, transform: _tf(landX, landY - 5, landRot, 1.06),
                    easing: 'cubic-bezier(.5,0,.35,1)' });
      // Gather into a loose stack on the way out.
      var gx = lx - it.cx + (i - items.length / 2) * 4, gy = ly - it.cy + (i - items.length / 2) * 3;
      if (isHaya) {
        it.el.animate(_hayaFrames(it, travelEnd, holdEnd,
          { x: gx + (px - lx) * 0.12, y: gy + (py - ly) * 0.12 - 12, r: 4 + i * 3 },
          { x: dx + (i - items.length / 2) * 1.5, y: dy, r: 12 + i * 2, s: endScale }, duration, small), timing);
        return;
      }
      frames.push({ offset: gather0,
                    transform: _tf(gx + (px - lx) * 0.12, gy + (py - ly) * 0.12 - 12, 4 + i * 3, 0.98),
                    opacity: 1, easing: 'cubic-bezier(.35,.15,.3,1)' });
      frames.push({ offset: 0.94, opacity: 1 });
      frames.push({ offset: 1, transform: _tf(dx + (i - items.length / 2) * 1.5, dy, 12 + i * 2, endScale),
                    opacity: 0.35 });
      it.el.animate(frames, timing);
    });
    haptic(12);
    var job = _track(function () { items.forEach(function (it) { it.el.remove(); }); });
    setTimeout(function () { if (!job.ended) _sfx('tak', 0.18); }, Math.round(duration * travelEnd));
    setTimeout(function () { if (!job.ended) _sfx('capture', 0.35); }, Math.round(duration * 0.86));
    _landAllOn(items.map(function (it) { return it.el; }), duration + 40, job.end);
  }

  // Animate captured cards from the table to a capture pile (human or bot).
  /* How long into a capture fly of `duration` ms the cards leave for the pile
     (after landing and the hold). The move has been read by then: pages give
     the table and the hand back at this point instead of when the cards land,
     so an opponent's capture never holds input longer than it needs to. */
  function captureReadMs(duration) {
    var k = duration / CAPTURE_FLY_BASE_MS;
    return Math.round(Math.min(0.4 * duration, CAPTURE_TRAVEL_MS * k) + CAPTURE_HOLD_MS * k);
  }

  /* opts.small: a 7aya among the cards gets the small cue (2v2, the other team). */
  // Where a card leaves from: where it is seen now if it is still on the page
  // (a rect saved before a re-layout may be far off), else the saved rect.
  function _startRect(el, saved) {
    var r = null;
    // Still on its way to the table (taken right after it was played): it
    // leaves from where its copy is in the air, and that copy goes, so the
    // card is never shown twice and never jumps to the table first.
    var fi = _flyingIn;
    if (fi && fi.ghost.parentNode && fi.card && fi.card === cardStrOnEl(el)) {
      var gr = fi.ghost.getBoundingClientRect(), gw = fi.ghost.offsetWidth, gh = fi.ghost.offsetHeight;
      fi.done();
      if (gr.width && gw) {
        var cx = gr.left + gr.width / 2, cy = gr.top + gr.height / 2;
        return { left: cx - gw / 2, top: cy - gh / 2, width: gw, height: gh, right: cx + gw / 2, bottom: cy + gh / 2 };
      }
    }
    try {
      if (el.isConnected && getComputedStyle(el).visibility !== 'hidden') r = rectObj(el.getBoundingClientRect());
    } catch (e) { r = null; }
    if (!r || r.width < 2 || r.height < 2) r = saved || null;
    if (!r || r.width < 2 || r.height < 2) {
      try { r = rectObj(el.getBoundingClientRect()); } catch (e) { return null; }
    }
    return r.width < 2 || r.height < 2 ? null : r;
  }
  function flyToPile(elements, targetSelector, duration, rects, opts) {
    var small = !!(opts && opts.small);
    var n = elements && elements.length ? elements.length : 0;
    if (duration == null || duration === undefined) duration = pileFlyDurationMs(CAPTURE_FLY_BASE_MS, n);
    if (!elements || !elements.length) return;
    // Where each card leaves from, all measured before any is hidden (one
    // layout, not one per card).
    var starts = elements.map(function (el, i) { return _startRect(el, rects && rects[i]); });

    // Under reduced motion the cards just go; 7aya still gets its label and sound.
    if (REDUCED_MOTION) elements.forEach(function (el, i) {
      if (cardStrOnEl(el) !== HAYA_CARD) return;
      var r = (rects && rects[i]) || rectObj(el.getBoundingClientRect());
      _hayaCue(r.left + r.width / 2, r.top - 10, small);
    });

    // Two or more cards means a capture: played card last, taken cards before it.
    if (n >= 2 && !REDUCED_MOTION && document.body.animate) {
      var items = [], owners = [];
      elements.forEach(function (el, i) {        // copies first (reads only)
        if (!starts[i]) return;
        items.push(_ghost(el, starts[i])); owners.push(el);
      });
      var pileEl = document.querySelector(targetSelector);
      var pre = { tr: pileEl ? rectObj(pileEl.getBoundingClientRect()) : null,
                  endScale: _cssPx('--card-back-w', 60) / _cssPx('--card-w', 90) };
      items.forEach(function (g, i) {            // then shown, and the cards hidden
        document.body.appendChild(g.el);
        var el = owners[i];
        if (el.parentNode) { el.style.visibility = 'hidden'; el.style.opacity = '0'; }
      });
      if (items.length >= 2) { _captureFly(items, targetSelector, duration, small, pre.tr ? pre : null); return; }
      items.forEach(function (it) { it.el.remove(); });
    }

    elements.forEach(function (el, i) {
      var r = starts[i];
      if (!r) return;

      var clone = el.cloneNode(true);
      clone.style.position = 'fixed';
      clone.style.left = r.left + 'px';
      clone.style.top = r.top + 'px';
      clone.style.width = r.width + 'px';
      clone.style.height = r.height + 'px';
      clone.style.margin = '0';
      clone.style.zIndex = '999';
      clone.style.pointerEvents = 'none';
      // Strip classes whose CSS animations (e.g. botAppear on .bot-capture-card)
      // would override the inline fly transform and pin the clone in place.
      clone.classList.remove('capture-flash', 'chkobba-glow', 'fly-from-human', 'fly-from-bot', 'bot-capture-card');
      clone.style.animation = 'none';
      clone.style.visibility = 'visible';
      clone.style.opacity = '1';
      _flying(clone);
      document.body.appendChild(clone);
      var cjob = _track(function () { if (clone.parentNode) clone.parentNode.removeChild(clone); });

      if (el.parentNode) {
        el.style.visibility = 'hidden';
        el.style.opacity = '0';
      }

      // Cascade: each card takes off slightly after the previous but they all
      // land together, so callers' completion timers stay valid.
      var stag = n > 1 ? Math.min(45, Math.round(duration * 0.25 / (n - 1))) * i : 0;

      requestAnimationFrame(function () {
        requestAnimationFrame(function () {
          if (cjob.ended) return;
          var target = document.querySelector(targetSelector);
          if (!target) { cjob.end(); return; }
          var tr = target.getBoundingClientRect();
          var tx = tr.left + tr.width / 2;
          var ty = tr.top + tr.height / 2;
          var dx = tx - (r.left + r.width / 2);
          var dy = ty - (r.top + r.height / 2);
          // Arc to the pile, spinning toward its landing angle, fading only in
          // the last ~30% so the player can read WHICH cards were won.
          _arcFly(clone, dx, dy, {
            dur: Math.max(240, duration - stag),
            delay: stag,
            endRot: 15,
            endScale: 0.6,
            fade: 0.25,
            shadowFrom: '0 6px 16px rgba(0,0,0,.5)',
            shadowEnd: '0 2px 5px rgba(0,0,0,.45)'
          });
        });
      });

      _landAllOn([clone], duration + 50, cjob.end);
    });
  }

  function animateRoundEndSweep(sweep, onDone) {
    if (!sweep || !sweep.cards || !sweep.cards.length) { if (onDone) onDone(); return; }
    var target = sweep.to_human_side ? '#player-cap' : '#bot-cap';
    var els = Array.from(document.querySelectorAll('#table-cards .table-card:not(.table-slot-empty)'));
    if (!els.length) { if (onDone) onDone(); return; }
    var dur = K.ROUND_SWEEP_MS;
    var stag = K.ROUND_SWEEP_STAGGER_MS;
    els.forEach(function (el, i) {
      setTimeout(function () { flyToPile([el], target, dur); }, i * stag);
    });
    setTimeout(function () { if (onDone) onDone(); }, Math.max(0, (els.length - 1) * stag) + dur + 200);
  }

  /* The deck count goes down one card at a time as the cards leave it. The
     pages set it to what is left after the deal; a deal of n cards shows n
     more first and takes one off as each card starts its flight. */
  var _deck = { end: null, shown: null };          // a countdown in progress
  function _deckCountdown(n) {
    var el = document.querySelector('.deck-count');
    var end = _deck.shown != null ? _deck.end : (el ? parseInt(el.textContent, 10) : NaN);
    if (!el || !(end >= 0) || !(n > 0)) return function () {};
    _deck.end = end;
    _deck.shown = (_deck.shown != null ? _deck.shown : end) + n;
    el.textContent = String(_deck.shown);
    return function () {
      if (_deck.shown == null) return;
      _deck.shown = Math.max(_deck.end, _deck.shown - 1);
      el.textContent = String(_deck.shown);
      if (_deck.shown <= _deck.end) _deck.shown = null;
    };
  }
  /* Pages write the deck count through here: during a deal's countdown only
     its end value changes, so the number never jumps up and down. */
  function setDeckCount(n) {
    var el = document.querySelector('.deck-count');
    if (!el) return;
    if (_deck.shown != null && _deck.shown > n) { _deck.end = n; return; }
    _deck.shown = null;
    el.textContent = String(n);
  }

  function flyFromDeckToEl(el, delayMs, opts) {
    opts = opts || {};
    var dur = opts.dur != null ? opts.dur : DEAL_FLY_MS;
    var rot = opts.rot != null ? opts.rot : 0;
    var clone = null, landed = false, left = false;
    function leave() { if (!left) { left = true; if (opts.tick) opts.tick(); } }   // off the deck count
    // Live from the call: the card stays hidden until its copy lands, and an
    // early end (tab hidden, resize) must still show it.
    var job = _track(function () {
      if (clone && clone.parentNode) clone.parentNode.removeChild(clone);
      if (el && !landed) el.style.visibility = 'visible';
      leave();
    });
    setTimeout(function () {
      if (job.ended) return;
      if (!el || !el.parentNode) { job.end(); return; }
      var o = getDeckFlyOrigin();
      var deckX = o.x, deckY = o.y;
      var r = el.getBoundingClientRect();
      leave();
      el.style.visibility = 'hidden';
      clone = document.createElement('div');
      clone.className = 'card card-back';
      clone.style.cssText = 'position:fixed;left:' + (deckX - r.width / 2) + 'px;top:' + (deckY - r.height / 2) + 'px;width:' + r.width + 'px;height:' + r.height + 'px;margin:0;z-index:1000;pointer-events:none;';
      document.body.appendChild(clone);
      var tx = (r.left + r.width / 2) - deckX;
      var ty = (r.top + r.height / 2) - deckY;
      function land() {
        if (job.ended) return;
        landed = true;
        job.end();
        // Face-up destinations turn over as they land; backs just appear.
        if (!el.classList.contains('card-back')) _landingFlip(el);
        else _reveal(el);
      }
      requestAnimationFrame(function () {
        requestAnimationFrame(function () {
          if (job.ended) return;
          _landOn(_arcFly(clone, tx, ty, { dur: dur, endRot: rot, arc: 0.6 }), dur + 700, land);
        });
      });
      setTimeout(function () { if (!clone || !clone.getAnimations || !clone.getAnimations().length) land(); }, dur + 900);
    }, delayMs || 0);
  }

  /* The order a 1v1 deal follows (the real dealing order, one card at a time):
     - opening deal, cutter KEEPS the cut card: it is already in the cutter's
       hand; 2 more to the cutter, 3 to the opponent, 4 to the table;
     - opening deal, cut card ON THE TABLE: it lies face up; 3 more to the
       table, 3 to the cutter, 3 to the opponent;
     - new hands mid-round: 3 to the player who plays first, then 3 to the other.
     st.opening_deal = {cutter_is_me, keep, cut_card} comes from the server.
     Returns {seq: [{el, isBot, isPending}], shown: el already in place}. */
  function _dealOrder(st, includeTableCards, humanCards, botCards, botPending, tableCards) {
    var me = humanCards.map(function (el) { return { el: el, isBot: false }; });
    var opp = botCards.map(function (el) { return { el: el, isBot: true }; });
    // The opponent's card already on its way to the table is dealt last, then hidden.
    if (botPending) opp.push({ el: botPending, isBot: true, isPending: true });
    var table = tableCards.map(function (el) { return { el: el, isBot: false }; });
    var od = includeTableCards && st ? st.opening_deal : null;
    if (!includeTableCards) {
      var meFirst = !!(st && st.human_is_current && !st.has_pending_bot);
      return { seq: meFirst ? me.concat(opp) : opp.concat(me), shown: null };
    }
    if (!od) return { seq: table.concat(me, opp), shown: null };   // older server: no cut info
    var cutter = od.cutter_is_me ? me : opp, other = od.cutter_is_me ? opp : me;
    var shown = null;
    if (od.keep) {
      // The cut card stays in the cutter's hand: shown from the start.
      var at = 0;
      if (od.cutter_is_me) {
        for (var i = 0; i < cutter.length; i++) {
          if (cutter[i].el.dataset && cutter[i].el.dataset.cardStr === od.cut_card) { at = i; break; }
        }
      }
      shown = cutter.length ? cutter.splice(at, 1)[0].el : null;
      return { seq: cutter.concat(other, table), shown: shown };
    }
    var ti = 0;
    for (var j = 0; j < table.length; j++) {
      if (table[j].el.dataset && table[j].el.dataset.cardStr === od.cut_card) { ti = j; break; }
    }
    shown = table.length ? table.splice(ti, 1)[0].el : null;
    return { seq: table.concat(cutter, other), shown: shown };
  }

  // The flick of one card leaving the deck (audio.js "deal_card").
  function _dealSound() {
    try { if (window.ChkAudio) window.ChkAudio.play('deal_card'); } catch (e) {}
  }

  // Deal animation: one card at a time (DEAL_STEP_MS apart) in dealing order.
  function animateDeal(st, onDone, includeTableCards) {
    requestAnimationFrame(function () {
      requestAnimationFrame(function () { whenIdle(function () {          // after the last move has landed
        var o = getDeckFlyOrigin();
        var deckX = o.x, deckY = o.y;

        var botCards = Array.from(document.querySelectorAll('#bot-cards .card:not(.bot-capture-card)'));
        var humanCards = Array.from(document.querySelectorAll('#hand-cards .card'));
        var botPendingCard = document.querySelector('#bot-cards .bot-capture-card');
        var tableCards = includeTableCards
          ? Array.from(document.querySelectorAll('#table-cards .table-card:not(.table-slot-empty)')) : [];

        var order = _dealOrder(st, includeTableCards, humanCards, botCards, botPendingCard, tableCards);
        var seq = order.seq;
        if (!seq.length) {
          document.querySelectorAll('#table-cards .table-card:not(.table-slot-empty), #hand-cards .hand-card, #bot-cards .card:not(.bot-capture-card)').forEach(function (c) { c.style.visibility = ''; });
          if (onDone) onDone();
          return;
        }
        if (botPendingCard) botPendingCard.style.visibility = 'hidden';

        seq.forEach(function (item) { item.el.style.visibility = 'hidden'; });
        var tick = _deckCountdown(seq.length);
        var step = DEAL_STEP_MS;
        // The cut card is seen alone for one beat before the deal starts.
        var lead = 0;
        if (order.shown) {
          var cf = _cutFrom; _cutFrom = null;
          if (cf && Date.now() - cf.t < 5000 && cf.card === cardStrOnEl(order.shown) &&
              _flyIn(order.shown, cf.r, { matchSize: true })) {
            lead = Math.max(step, PLAY_MS);
          } else {
            order.shown.style.visibility = 'visible';
            lead = step;
          }
        }

        seq.forEach(function (item, idx) {
          var clone = null, landed = false, left = false;
          function leave() { if (!left) { left = true; tick(); } }        // off the deck count
          var job = _track(function () {
            if (clone && clone.parentNode) clone.parentNode.removeChild(clone);
            if (!landed && !item.isPending) item.el.style.visibility = 'visible';
            leave();
          });
          setTimeout(function () {
            if (job.ended) return;
            leave();
            _dealSound();
            var r = item.el.getBoundingClientRect();
            clone = document.createElement('div');
            clone.className = 'card card-back';
            clone.style.position = 'fixed';
            clone.style.left = (deckX - r.width / 2) + 'px';
            clone.style.top = (deckY - r.height / 2) + 'px';
            clone.style.width = r.width + 'px';
            clone.style.height = r.height + 'px';
            clone.style.margin = '0';
            clone.style.zIndex = '999';
            clone.style.pointerEvents = 'none';
            clone.style.opacity = '1';
            document.body.appendChild(clone);

            var tx = (r.left + r.width / 2) - deckX;
            var ty = (r.top + r.height / 2) - deckY;
            var rot = item.isBot ? -8 : 8;

            function land() {
              if (job.ended) return;
              landed = true;
              job.end();
              if (item.isPending) { item.el.style.visibility = 'hidden'; return; }
              // Face-up destinations (your hand, table) turn over as they land.
              if (!item.el.classList.contains('card-back')) _landingFlip(item.el);
              else _reveal(item.el);
            }
            requestAnimationFrame(function () {
              requestAnimationFrame(function () {
                if (job.ended) return;
                _landOn(_arcFly(clone, tx, ty, { dur: DEAL_FLY_MS, endRot: rot, arc: 0.6 }), DEAL_FLY_MS + 700, land);
              });
            });
            setTimeout(function () { if (!clone.getAnimations || !clone.getAnimations().length) land(); }, DEAL_FLY_MS + 900);
          }, lead + idx * step);
        });
        // + landing-flip allowance so onDone fires after the last card settles
        var lastEnd = lead + (seq.length - 1) * step + DEAL_FLY_MS + K.LANDING_FLIP_MS + 40;
        // Done when the last card has landed and its flip is over: the planned time, but never before
        // the real flights have ended (they start a frame or two after they are asked for).
        setTimeout(function () { whenIdle(function () { if (onDone) onDone(); }, 1200); }, lastEnd);
      }); });
    });
  }

  /* Deal to a list of cards from the deck.
     items: [{el, rot, round}] (rot: -8 toward opponents, 8 toward you). Cards
     with the same round leave together; without one, each card is its own
     beat. Returns ms until the last card is down. */
  function dealItems(items, opts) {
    items = (items || []).filter(function (it) { return it.el && !it.el.classList.contains('zone-empty'); });
    items.forEach(function (it) { it.el.style.visibility = 'hidden'; });
    var last = 0, beats = {}, tick = opts && opts.noCount ? function () {} : _deckCountdown(items.length);
    items.forEach(function (it, i) {
      var r = it.round != null ? it.round : i;
      last = Math.max(last, r);
      flyFromDeckToEl(it.el, r * DEAL_STEP_MS, { rot: it.rot, tick: tick });
      if (!beats[r]) { beats[r] = true; setTimeout(_dealSound, r * DEAL_STEP_MS); }   // one flick per beat
    });
    return items.length ? last * DEAL_STEP_MS + DEAL_FLY_MS + K.LANDING_FLIP_MS + 100 : 0;
  }

  /* Mid-round draw into the cards at *indices*; returns ms until all are down. */
  function drawCards(selector, indices) {
    if (!indices || !indices.length) return 0;
    var cards = document.querySelectorAll(selector);
    return dealItems(indices.map(function (idx) {
      var el = cards[idx];
      return { el: el, rot: el && el.classList.contains('card-back') ? -8 : 8 };
    }));
  }

  /* Rows of cards (my hand, the opponent's backs, the 2v2 seats): whenever a
     card leaves, arrives, grows (a revealed card) or the row is pushed by
     something next to it, the cards glide to their new places instead of
     jumping. A rebuilt row has new elements: face cards are matched by card,
     backs by their place in the row. The glide is added on top of the row's
     own `translate` (the turn lift in css/turn.css): composite 'add'. */
  var ROWS = [
    { sel: '#hand-cards', card: '.hand-card', match: 'str' },
    { sel: '#bot-cards', card: '.card', match: 'index' },
    { sel: '#seat-cards-1', card: '.card', match: 'index' },
    { sel: '#seat-cards-2', card: '.card', match: 'index' },
    { sel: '#seat-cards-3', card: '.card', match: 'index' }
  ];
  function _glide(el, dx, dy) {
    try {
      el.animate([{ translate: dx.toFixed(1) + 'px ' + dy.toFixed(1) + 'px' }, { translate: '0px 0px' }],
                 { duration: SHIFT_MS, easing: EASE, composite: 'add' });
    } catch (e) { /* no composite support: no glide rather than a snap */ }
  }
  // All rows that changed are measured first, then all of them glide: one
  // layout for the lot. Each glide dirties the style, so a row measured after
  // another row's glide forced a second style and layout pass (2v2: 4 rows).
  var _rowsDirty = [], _rowsQueued = false;
  function _rowChanged(w) {
    if (_rowsDirty.indexOf(w) < 0) _rowsDirty.push(w);
    if (_rowsQueued) return;
    _rowsQueued = true;
    Promise.resolve().then(function () {       // still before the paint
      _rowsQueued = false;
      var ws = _rowsDirty; _rowsDirty = [];
      var seen = ws.map(function (x) { return x.measure(); });
      ws.forEach(function (x, i) { x.apply(seen[i]); });
    });
  }
  // Does this attribute change possibly move something? (old value vs new, minus what never moves anything)
  var _NO_LAYOUT_STYLE = /^(will-change|opacity|visibility|z-index|transition|animation|pointer-events|filter|box-shadow|cursor|--[\w-]+)$/;
  var _NO_LAYOUT_CLASS = /^(selectable|selected|highlighted|valid-capture|capture-flash|chkobba-glow|card-in-flight|turn-ring-host|bot-capture-card|glow|pulse|disabled)$/;
  function _styleMap(s) {
    var o = {};
    String(s || '').split(';').forEach(function (kv) {
      var i = kv.indexOf(':');
      if (i > 0) { var k = kv.slice(0, i).trim().toLowerCase(); if (!_NO_LAYOUT_STYLE.test(k)) o[k] = kv.slice(i + 1).trim(); }
    });
    return o;
  }
  function _layoutChange(m) {
    var now = m.target.getAttribute(m.attributeName) || '';
    if (m.attributeName === 'class') {
      var a = String(m.oldValue || '').split(/\s+/), b = now.split(/\s+/), d = [];
      a.forEach(function (c) { if (c && b.indexOf(c) < 0) d.push(c); });
      b.forEach(function (c) { if (c && a.indexOf(c) < 0) d.push(c); });
      return d.some(function (c) { return !_NO_LAYOUT_CLASS.test(c); });
    }
    var x = _styleMap(m.oldValue), y = _styleMap(now), k;
    for (k in y) if (x[k] !== y[k]) return true;
    for (k in x) if (!(k in y)) return true;
    return false;
  }
  function _watchRow(row) {
    var box = document.querySelector(row.sel);
    if (!box || !window.MutationObserver || REDUCED_MOTION || !box.animate) return;
    var zone = box.closest('.opp-zone, .player-zone, .team-seat, [id^="seat-"]') || box.parentElement;
    // Each card: where it is seen (centre, lift and glides included) and where
    // the layout puts it relative to the page (no transforms).
    function measure() {
      var out = [];
      box.querySelectorAll(row.card).forEach(function (c, i) {
        var r = c.getBoundingClientRect();
        if (!r.width) return;
        var ox = 0, oy = 0;
        for (var n = c; n; n = n.offsetParent) { ox += n.offsetLeft; oy += n.offsetTop; }
        out.push({ el: c, key: row.match === 'str' ? c.getAttribute('data-card-str') : String(i),
                   x: r.left + r.width / 2, y: r.top + r.height / 2,
                   ox: ox + c.offsetWidth / 2, oy: oy + c.offsetHeight / 2,
                   hidden: !last.length && getComputedStyle(c).visibility === 'hidden' });
      });
      return out;
    }
    // First measured after the first frame, when the page is laid out anyway
    // (measuring at load forced the page's first layout early: 150 ms at 4x CPU).
    var last = [], timer = null;
    requestAnimationFrame(function () { setTimeout(function () { if (!last.length) last = measure(); }, 0); });
    var self = { measure: measure, apply: apply };
    function check() { _rowChanged(self); }
    function apply(now) {
      // An empty row filled with cards nobody is dealing (a page path that
      // skipped the deal): they still come from the deck, never just appear.
      // Not while the page is loading: a reload shows the cards in place.
      if (!last.length && now.length && window.performance && performance.now() > 2500) {
        var shown = now.filter(function (p) { return !p.hidden; });
        if (shown.length === now.length) {
          dealItems(shown.filter(function (p) {
            return !p.el.classList.contains('bot-capture-card');   // a played card, not a dealt one
          }).map(function (p) {
            return { el: p.el, rot: p.el.classList.contains('card-back') ? -8 : 8 };
          }), { noCount: true });
          last = now;
          return;
        }
      }
      var byEl = new Map(), byKey = {};
      last.forEach(function (p) { byEl.set(p.el, p); if (p.key) byKey[p.key] = p; });
      now.forEach(function (p) {
        var was = byEl.get(p.el), dx, dy;
        if (was) {                               // the same card, moved by the layout
          dx = was.ox - p.ox; dy = was.oy - p.oy;
        } else {                                 // a rebuilt row: from where its match was seen
          was = p.key && byKey[p.key];
          if (!was || byEl.has(was.el) && was.el.isConnected) return;
          dx = was.x - p.x; dy = was.y - p.y;
        }
        if (Math.abs(dx) > 2 || Math.abs(dy) > 2) _glide(p.el, dx, dy);
      });
      last = now;
      clearTimeout(timer);                       // where they rest after the glide
      timer = setTimeout(function () { last = measure(); }, SHIFT_MS + 40);
    }
    // Checked as soon as anything changes, before it is painted: the cards
    // never show in their new places first. Only a change that can move a card counts: cards added or
    // removed, or a style/class change that touches layout. will-change, opacity, visibility,
    // selection classes and the like never do, so they cost no measuring at all.
    var quiet = '.turn-ring, .turn-num, .turn-dots, .card-in-flight, .opp-reveal-card';
    new MutationObserver(function (ms) {
      for (var i = 0; i < ms.length; i++) {
        var m = ms[i], t = m.target;
        if (t !== document.body && t.closest && t.closest(quiet)) continue;
        if (m.type === 'attributes' && !_layoutChange(m)) continue;
        check(); return;
      }
    }).observe(zone, { childList: true, subtree: true, attributes: true, attributeFilter: ['class', 'style'], attributeOldValue: true });
    new MutationObserver(check).observe(document.body, { attributes: true, attributeFilter: ['class'] });
  }
  function _watchRows() { ROWS.forEach(_watchRow); }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', _watchRows);
  else _watchRows();

  /* ── Chkobba celebration: gold particles + banner + felt flash + sound ── */
  var _GOLD = ['#d4af37', '#f0d060', '#ffe94d', '#c9972a', '#ffd700'];
  function _spawnParticles(cx, cy) {
    for (var i = 0; i < 32; i++) (function () {
      var p = document.createElement('div');
      p.className = 'chk-particle';
      var size = 3 + Math.random() * 7, angle = Math.random() * Math.PI * 2;
      var speed = 55 + Math.random() * 130;
      var vx = Math.cos(angle) * speed, vy = Math.sin(angle) * speed - 55;
      var col = _GOLD[Math.floor(Math.random() * _GOLD.length)];
      var dur = 400 + Math.random() * 400;
      // Placed once, then moved by transform only (a sampled throw arc).
      p.style.cssText = 'width:' + size + 'px;height:' + size + 'px;background:' + col +
        ';left:' + cx + 'px;top:' + cy + 'px;will-change:transform,opacity;';
      document.body.appendChild(p);
      var frames = [];
      for (var k = 0; k <= 6; k++) {
        var s = (dur / 1000) * k / 6;
        frames.push({ transform: 'translate(' + (vx * s).toFixed(1) + 'px,' + (vy * s + 160 * s * s).toFixed(1) + 'px)',
                      opacity: 1 - k / 6 });
      }
      var a = p.animate(frames, { duration: dur, easing: 'linear', fill: 'both' });
      a.onfinish = function () { if (p.parentNode) p.parentNode.removeChild(p); };
    })();
  }
  /* Big label over the table: pops in, glows, fades. Never takes clicks. */
  function _banner(text, cls, cx, cy, ms) {
    var el = document.createElement('div');
    el.className = 'fx-banner ' + cls;
    el.textContent = text;
    el.setAttribute('role', 'status');
    el.style.left = cx + 'px'; el.style.top = cy + 'px';
    document.body.appendChild(el);
    setTimeout(function () { if (el.parentNode) el.parentNode.removeChild(el); }, ms + 40);
    if (REDUCED_MOTION || !el.animate) return el;
    var c = 'translate(-50%,-50%) ';
    el.animate([
      { transform: c + 'scale(.35)', opacity: 0 },
      { offset: 0.16, transform: c + 'scale(1.16)', opacity: 1 },
      { offset: 0.3, transform: c + 'scale(1)' },
      { offset: 0.78, transform: c + 'scale(1.04)', opacity: 1 },
      { transform: c + 'scale(1.1)', opacity: 0 }
    ], { duration: ms, easing: 'ease-out', fill: 'both' });
    return el;
  }

  function _shake(el) {
    if (!el || REDUCED_MOTION || !el.animate) return;
    var k = [[0, 0], [-6, 2], [5, -2], [-4, 1], [3, -1], [-1, 0], [0, 0]];
    try {
      el.animate(k.map(function (p) { return { transform: 'translate(' + p[0] + 'px,' + p[1] + 'px)' }; }),
                 { duration: K.SHAKE_MS, easing: 'ease-out', composite: 'add' });
    } catch (e) {}
  }

  /* The felt's gold glow: a copy of its outline in the top layer whose opacity
     rises and falls (the felt's own box-shadow would repaint the whole table). */
  function _feltFlash(felt) {
    if (!felt) return;
    var r = felt.getBoundingClientRect();
    var g = document.createElement('div');
    g.className = 'felt-flash';
    g.setAttribute('aria-hidden', 'true');
    g.style.cssText = 'left:' + r.left + 'px;top:' + r.top + 'px;width:' + r.width + 'px;height:' + r.height +
      'px;border-radius:' + getComputedStyle(felt).borderRadius + ';';
    document.body.appendChild(g);
    var ms = CHKOBBA_TOTAL_MS - 200;
    if (g.animate && !REDUCED_MOTION) {
      g.animate([{ opacity: 0 }, { opacity: 1, offset: 0.15 }, { opacity: 1, offset: 0.7 }, { opacity: 0 }],
                { duration: ms, fill: 'both' });
    } else if (g.animate) {       // reduced motion: a short fade, so a Chkobba is still marked
      g.animate([{ opacity: 0 }, { opacity: .8 }, { opacity: 0 }], { duration: 400, fill: 'both' });
      ms = 400;
    }
    setTimeout(function () { if (g.parentNode) g.parentNode.removeChild(g); }, ms);
  }

  /* opts.small (2v2, the other team's Chkobba): only a smaller word and a
     softer sound; no flash, shake or sparks, and a shorter hold. */
  function chkobbaAnimation(centerEl, onComplete, opts) {
    var r = (centerEl && typeof centerEl.getBoundingClientRect === 'function')
      ? centerEl.getBoundingClientRect() : (centerEl || { left: 0, top: 0, width: window.innerWidth, height: 300 });
    var cx = r.left + r.width / 2, cy = r.top + r.height / 2;
    if (opts && opts.small) {
      _banner(window.ChkI18n.t('fx.chkobba'), 'fx-chkobba fx-small', cx, cy, Math.round(CHKOBBA_TOTAL_MS * 0.7));
      _sfx('chkobba');
      if (onComplete) setTimeout(onComplete, REDUCED_MOTION ? 120 : Math.round(CHKOBBA_MS * 0.6));
      return;
    }
    var felt = document.querySelector('.felt');
    _feltFlash(felt);
    _shake(felt);
    if (!REDUCED_MOTION) _spawnParticles(cx, cy);
    _banner(window.ChkI18n.t('fx.chkobba'), 'fx-chkobba', cx, cy, CHKOBBA_TOTAL_MS);
    _sfx('chkobba');
    haptic([25, 40, 25]);
    if (onComplete) setTimeout(onComplete, REDUCED_MOTION ? 120 : CHKOBBA_MS);
  }

  /* Match-win celebration: waves of gold bursts across the top of the screen.
     Call when the local player's team wins the match. */
  function matchWinCelebration() {
    if (REDUCED_MOTION) return;
    var w = window.innerWidth;
    var points = [w * 0.2, w * 0.5, w * 0.8];
    [0, 450, 900].forEach(function (delay, wave) {
      setTimeout(function () {
        points.forEach(function (x, i) {
          setTimeout(function () { _spawnParticles(x, 90 + wave * 30); }, i * 120);
        });
        _sfx('tak', 0.45);
      }, delay);
    });
    haptic([30, 60, 30, 60, 60]);
  }

  /* ── GPU warm-up ────────────────────────────────────────────────────────
     The first card turned in 3D, the first blurred glow and the first big
     label each cost the GPU a one-time setup (hundreds of ms on some PCs),
     which used to land in the middle of the first reveal, deal or Chkobba.
     Drawn once here, nearly invisible, while nothing moves. */
  function _warmUp() {
    if (REDUCED_MOTION || !document.body || !document.querySelector('.felt')) return;
    var box = document.createElement('div');
    box.setAttribute('aria-hidden', 'true');
    box.style.cssText = 'position:fixed;left:0;top:0;width:1px;height:1px;opacity:.01;pointer-events:none;z-index:-1;';
    var turned = document.createElement('div');
    turned.className = 'opp-reveal-card flipping';
    turned.style.cssText = 'position:fixed;left:60px;top:80px;';
    turned.innerHTML = '<div class="opp-reveal-inner"><div class="card-back opp-reveal-face opp-reveal-front"></div>' +
      '<div class="card opp-reveal-face opp-reveal-back">7♦</div></div>';
    box.appendChild(turned);
    var fly = document.createElement('div');
    fly.className = 'card red-suit';
    fly.textContent = 'K♥';
    enhance(fly);
    fly.style.cssText = 'position:fixed;left:140px;top:40px;transform:perspective(900px) translateZ(30px) rotateX(8deg) rotate(4deg) scale(1.05);';
    _layer(fly, 'fly-lift').style.opacity = '1';
    _layer(fly, 'fly-glow fly-glow-haya').style.opacity = '1';
    box.appendChild(fly);
    var haya = document.createElement('div');
    haya.className = 'card red-suit';
    haya.textContent = '7♦';
    haya.style.cssText = 'position:fixed;left:240px;top:40px;transform-style:preserve-3d;transform:perspective(800px) rotateY(150deg);';
    var hb = document.createElement('div'); hb.className = 'haya-back'; haya.appendChild(hb);
    box.appendChild(haya);
    ['fx-banner fx-chkobba', 'fx-banner fx-chkobba fx-small', 'fx-banner fx-haya'].forEach(function (cls, i) {
      var label = document.createElement('div');
      label.className = cls;
      label.textContent = i === 2 ? '7aya' : 'Chkobba';
      label.style.cssText = 'left:50%;top:' + (30 + i * 20) + '%;';
      box.appendChild(label);
    });
    document.body.appendChild(box);
    return new Promise(function (done) {
      requestAnimationFrame(function () {
        requestAnimationFrame(function () { if (box.parentNode) box.parentNode.removeChild(box); done(); });
      });
    });
  }

  /* ── Ready for the first deal ───────────────────────────────────────────
     prepare(maxMs): decodes the card pictures, card back and table texture,
     waits for the fonts and the sounds, and runs the GPU warm-up, so the
     opening deal does not stall on first use. Started as soon as the page is
     parsed; the 2v2 table waits for it before dealing. Resolves after maxMs
     (default 1200) at the latest, whatever is still loading. */
  var _prepared = null, _prepDone = false;
  function _decode(src) {
    var img = new Image(); img.src = src;
    return img.decode ? img.decode().catch(function () {}) : Promise.resolve();
  }
  function _prepareAll() {
    var urls = window.CHK_ASSET_URLS || {};
    var pics = _courtCache.map(function (img) { return img.decode ? img.decode().catch(function () {}) : null; });
    pics.push(_decode(urls['card-back.svg'] || '/static/card-back.svg'));
    // The table texture this screen uses (style.css picks a smaller one on phones).
    var wood = /url\(\s*['"]?([^'")]+)/.exec(getComputedStyle(document.documentElement).getPropertyValue('--wood-texture'));
    if (wood) pics.push(_decode(wood[1]));
    var fonts = document.fonts && document.fonts.ready ? document.fonts.ready.catch(function () {}) : null;
    var sounds = window.ChkAudio && window.ChkAudio.ready ? Promise.resolve(window.ChkAudio.ready()).catch(function () {}) : null;
    // The background music is loaded and placed now; it starts after the deal.
    var music = window.ChkMusic && window.ChkMusic.prepare ? window.ChkMusic.prepare(1000).catch(function () {}) : null;
    var warm = null;
    // Never in the middle of a flight (a page that dealt without waiting).
    if (!_live.length) { try { warm = _warmUp(); } catch (e) {} }
    return Promise.all(pics.concat([fonts, sounds, music, warm]));
  }
  function prepare(maxMs) {
    if (!_prepared) {
      _prepared = new Promise(function (done) {
        var fin = function () { _prepDone = true; done(true); };
        var start = function () { _prepareAll().then(fin, fin); };
        if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
        else start();
      });
    }
    var cap = maxMs == null ? 1200 : maxMs;
    return Promise.race([_prepared, new Promise(function (done) { setTimeout(function () { done(false); }, cap); })]);
  }
  // fn() now if the page is ready, else once prepare() settles (capped).
  function whenPrepared(fn, maxMs) {
    if (_prepDone) return fn();
    prepare(maxMs).then(function () { fn(); });
  }
  prepare();

  /* ── End every flight when its positions can no longer be right ─────────
     A real resize (not a mobile URL bar sliding), a rotation, or the tab
     going to the background: the copies go, the real cards show where the
     layout puts them now, and the page redraws from its state
     ('chk-anim-flush'). Coming back to the tab does the same, so nothing is
     left half-moved. */
  var _vw = window.innerWidth, _vh = window.innerHeight;
  window.addEventListener('resize', function () {
    var w = window.innerWidth, h = window.innerHeight;
    var real = Math.abs(w - _vw) > 1 || Math.abs(h - _vh) > 120;
    _vw = w; _vh = h;
    if (real && _live.length) finishAll('resize');
  });
  window.addEventListener('orientationchange', function () { finishAll('rotate'); });
  document.addEventListener('visibilitychange', function () {
    finishAll(document.hidden ? 'hidden' : 'visible');
    if (!document.hidden) redecodeFaces();
  });
  window.addEventListener('pageshow', function () { redecodeFaces(); });

  /* ── The picture cards after the page was in the background ─────────────
     Safari throws away decoded pictures of a page that was hidden and decodes
     them again, lazily, the next time they are painted: a J, Q or K turned
     white for a moment (or stayed white). On return every face, the held
     copies and the ones on the table, is decoded again before it is needed;
     one that did not load at all is fetched again. */
  function _again(img) {
    if (!img) return;
    if (img.complete && !img.naturalWidth && img.src) { var s = img.src; img.removeAttribute('src'); img.src = s; return; }
    if (img.decode) img.decode().catch(function () {});
  }
  function redecodeFaces() {
    _courtCache.forEach(_again);
    var shown = document.querySelectorAll('img.c-art');
    for (var i = 0; i < shown.length; i++) _again(shown[i]);
  }

  /* ── Debug check: the cards on screen match the game state ─────────────
     A page registers what its state says (watchState(fn); fn returns null
     while the page is busy). When nothing moves, the visible hand, table and
     opponent cards are compared with it; a difference seen twice in a row is
     logged (console.warn '[chk-check] …') and kept in ChkAnim.mismatches.
     It is also repaired: 'chk-anim-flush' (reason 'mismatch') makes the page
     redraw from its state and ask the server for it again (at most every 5 s).
     A race the pipelines miss (an opponent's move arriving in the middle of
     this page's deal, e.g. on a slow network) then costs a second, not a
     hand the player cannot tap. */
  var _expect = null, _strike = 0, _lastBad = '', _healedAt = 0;
  var mismatches = [];
  function _runningFinite() {
    if (!document.getAnimations) return 0;
    var n = 0, as = document.getAnimations();
    for (var i = 0; i < as.length; i++) {
      var a = as[i];
      if (a.playState !== 'running') continue;
      var t = a.effect && a.effect.getTiming ? a.effect.getTiming() : null;
      if (t && t.iterations === Infinity) continue;
      n++;
    }
    return n;
  }
  function _visibleCards(sel) {
    var out = [];
    document.querySelectorAll(sel).forEach(function (el) {
      if (!el.getClientRects().length) return;
      var cs = getComputedStyle(el);
      if (cs.visibility !== 'visible' || parseFloat(cs.opacity) < 0.2) return;
      out.push(cardStrOnEl(el));
    });
    return out;
  }
  function checkDom() {
    if (!_expect) return null;
    var want;
    try { want = _expect(); } catch (e) { return null; }
    if (!want) return null;
    var bad = [];
    function same(name, have, exp) {
      var a = have.slice().sort().join(','), b = exp.slice().sort().join(',');
      if (a !== b) bad.push(name + ': screen [' + a + '] state [' + b + ']');
    }
    if (want.hand) same('hand', _visibleCards(want.handSel || '#hand-cards .hand-card'), want.hand);
    if (want.table) same('table', _visibleCards('#table-cards .table-card:not(.table-slot-empty)'), want.table);
    if (want.opp != null) {
      var n = _visibleCards(want.oppSel || '#bot-cards .card').length;
      if (n !== want.opp) bad.push('opponent cards: screen ' + n + ' state ' + want.opp);
    }
    return bad;
  }
  function watchState(fn) { _expect = fn; }
  setInterval(function () {
    if (!_expect || document.hidden || _live.length || _runningFinite()) { _strike = 0; return; }
    var bad = checkDom();
    if (!bad || !bad.length) { _strike = 0; _lastBad = ''; return; }
    var key = bad.join(' | ');
    _strike = (key === _lastBad) ? _strike + 1 : 1;
    _lastBad = key;
    if (_strike === 2) {
      mismatches.push({ t: Date.now(), what: bad });
      try { console.warn('[chk-check] screen differs from the game state: ' + key); } catch (e) {}
      if (Date.now() - _healedAt > 5000) {
        _healedAt = Date.now();
        if (window.ChkAnim) window.ChkAnim.healed = (window.ChkAnim.healed || 0) + 1;
        try { window.dispatchEvent(new CustomEvent('chk-anim-flush', { detail: { reason: 'mismatch' } })); } catch (e) {}
      }
    }
  }, 600);

  /* ── Keyboard support: Enter/Space activates a focused selectable card ── */
  document.addEventListener('keydown', function (e) {
    if (e.key !== 'Enter' && e.key !== ' ') return;
    var t = e.target;
    if (t && t.classList && t.classList.contains('card') && t.classList.contains('selectable')) {
      e.preventDefault();
      t.click();
    }
  });

  /* Tactile tick the instant a playable card is touched (before any network). */
  document.addEventListener('pointerdown', function (e) {
    var t = e.target && e.target.closest ? e.target.closest('.card.selectable') : null;
    if (t) haptic(8);
  }, { passive: true });

  /* ── Export ──────────────────────────────────────────────────────────── */
  window.ChkAnim = {
    // tempo + timing
    EASE: EASE, ANIM_SPEED: ANIM_SPEED, DEAL_ANIM_MULT: DEAL_ANIM_MULT,
    dealMs: dealMs, animMs: animMs,
    PLAY_MS: PLAY_MS, DEAL_FLY_MS: DEAL_FLY_MS, DEAL_STEP_MS: DEAL_STEP_MS,
    CAPTURE_FLY_BASE_MS: CAPTURE_FLY_BASE_MS, captureReadMs: captureReadMs,
    CAPTURE_FLY_PER_EXTRA_MS: CAPTURE_FLY_PER_EXTRA_MS,
    CAPTURE_FLY_MIN_MS: CAPTURE_FLY_MIN_MS,
    CAPTURE_SYNC_PAD_MS: CAPTURE_SYNC_PAD_MS,
    OPP_CAPTURE_REVEAL_MS: OPP_CAPTURE_REVEAL_MS,
    BOT_REVEAL_FLIP_MS: BOT_REVEAL_FLIP_MS,
    BOT_REVEAL_SETTLE_MS: BOT_REVEAL_SETTLE_MS,
    BOT_REVEAL_WATCHDOG_MS: BOT_REVEAL_WATCHDOG_MS,
    BOT_POST_REVEAL_CAPTURE_MS: BOT_POST_REVEAL_CAPTURE_MS,
    BOT_CHKOBBA_PRE_ANIM_MS: BOT_CHKOBBA_PRE_ANIM_MS,
    CHKOBBA_MS: CHKOBBA_MS, CHKOBBA_TOTAL_MS: CHKOBBA_TOTAL_MS, HAYA_CARD: HAYA_CARD,
    TABLE_COLUMN_PRIORITIES: TABLE_COLUMN_PRIORITIES,
    TABLE_INITIAL_COLUMNS: TABLE_INITIAL_COLUMNS,
    // helpers
    isRed: isRed, rectObj: rectObj, cardStrOnEl: cardStrOnEl, hashStr: hashStr,
    snapshotFlyRects: snapshotFlyRects, enhance: enhance, cardAriaLabel: cardAriaLabel,
    // slot math
    columnFillPriority: columnFillPriority, ensureSlotObjects: ensureSlotObjects,
    firstEmptySlotByPriority: firstEmptySlotByPriority, columnVisualOrder: columnVisualOrder,
    // builders
    buildHand: buildHand, fanHand: fanHand,
    buildTable: buildTable, slotHtml: slotHtml, flyClass: flyClass,
    buildBotHand: buildBotHand, buildCapPile: buildCapPile,
    buildRoundEndTableFromSweepCards: buildRoundEndTableFromSweepCards,
    // snapshots + FLIP
    takeSnap: takeSnap, scatterAndFlip: scatterAndFlip, fitTable: fitTable, noteCutCard: noteCutCard,
    setDeckCount: setDeckCount,
    // opponent card reveal (every mode)
    revealCard: revealCard, floatingCard: floatingCard,
    // live flights + state check
    finishAll: finishAll, flightsActive: flightsActive, whenIdle: whenIdle, redecodeFaces: redecodeFaces, prepare: prepare, whenPrepared: whenPrepared,
    watchState: watchState, checkDom: checkDom, mismatches: mismatches,
    REDUCED_MOTION: REDUCED_MOTION,
    // celebration + feedback
    chkobbaAnimation: chkobbaAnimation,
    matchWinCelebration: matchWinCelebration,
    haptic: haptic,
    // flights
    getDeckFlyOrigin: getDeckFlyOrigin, pileFlyDurationMs: pileFlyDurationMs,
    flyToPile: flyToPile, animateRoundEndSweep: animateRoundEndSweep,
    flyFromDeckToEl: flyFromDeckToEl, animateDeal: animateDeal, drawCards: drawCards,
    dealItems: dealItems
  };
})();
