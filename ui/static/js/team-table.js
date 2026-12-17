/* The 2v2 table (window.ChkTeamTable): rendering, card movement and input,
   shared by the bot table (team.html, over HTTP) and the online table
   (team_online.html, over sockets).

   Seats are relative to this page: 0 = you (bottom), 1 = left, 2 = partner
   (top), 3 = right. Teams: 0 & 2 (us) against 1 & 3 (them). Every card that
   moves goes through the shared animation module (chkobba-anim.js), from or
   to the seat that played it.

   ChkTeamTable.create({
     view,                       the first view (server-rendered)
     nameOf(rel)    -> string    a seat's name (default: view.names)
     play(handIdx, tableIdxs)    send the move; call table.run(events, view)
                                 with the answer (or table.fail(view))
     onRender(view)              after each full render (seat heads, clock)
     onMatchOver(view)           the match-over panel opened
   }) -> { run, setView, freshRound, fail, view, busy, render } */
(function () {
  'use strict';

  function create(opts) {
    var A = window.ChkAnim;
    var P = window.ChkPanels;
    var V = opts.view;
    var busy = false, sending = false;
    var selIdx = null, selSet = [];
    var PILE = { us: '#team-cap-us', them: '#team-cap-them' };
    var queue = Promise.resolve();
    var _gen = 0, _target = null;   // _target: the view the running animations lead to

    function nameOf(rel) {
      if (rel === 0) return t('common.you');
      if (opts.nameOf) return opts.nameOf(rel, V) || t('common.player');
      return (V.names && V.names[rel]) || t('common.bot');
    }
    // A seat's name with a 🤖 when a bot plays it (results). Without
    // opts.isBot every other seat is a bot (the 2v2 against bots).
    function shownName(rel) {
      var bot = rel !== 0 && (opts.isBot ? opts.isBot(rel, V) : true);
      return nameOf(rel) + (bot ? ' 🤖' : '');
    }
    function sfx(kind) { window.ChkAudio.play(window.ChkAudio.legacy(kind)); }
    function el(id) { return document.getElementById(id); }

    /* ── Rendering (stable column slots + FLIP, same as solo) ─────────── */
    /* What each part last drew: render() after a move only touches the parts
       whose content changed (a full redraw of the table, hand, seats and piles
       after every move cost 270-580 ms frames at 4x CPU). */
    var drawn = { table: null, hand: null, seats: {}, piles: null, deck: null };
    function renderTable(slots, sel, flyCard, snap) {
      var tc = el('table-cards');
      drawn.table = JSON.stringify(slots || []);
      // Where the cards are now, so the ones that stay slide to their new
      // places (a capture, a card added) instead of jumping.
      if (!snap) snap = A.takeSnap(null);
      tc.innerHTML = A.buildTable(slots || [], sel, flyCard || null, flyCard ? 'bot' : null);
      tc.querySelectorAll('.table-card:not(.table-slot-empty)').forEach(A.enhance);
      if (!sel) tc.querySelectorAll('.table-card').forEach(function (c) { c.classList.remove('selectable'); });
      A.scatterAndFlip(tc, snap || null);
    }

    function _lmwCard(cardStr) {
      if (!cardStr || cardStr.length < 2) return '';
      var suit = cardStr.slice(-1), rank = cardStr.slice(0, -1);
      return '<div class="lmw-card' + (A.isRed(cardStr) ? ' red' : '') + '">' +
             '<span class="lmw-r">' + rank + '</span><span class="lmw-s">' + suit + '</span></div>';
    }
    var _lmwPrevKey = '', _lmwTimer = null;
    function renderLastMove(action) {
      var box = el('last-move-window');
      if (!box) return;
      if (!action || !action.played || V.round_over || V.match_over) {
        if (_lmwTimer) { clearTimeout(_lmwTimer); _lmwTimer = null; }
        box.style.display = 'none'; return;
      }
      var key = JSON.stringify(action);
      if (key === _lmwPrevKey) return;
      _lmwPrevKey = key;
      var cap = (action.captured && action.captured.length)
        ? '<div class="lmw-sep">' + t('lastmove.captured') + '</div><div class="lmw-cards lmw-cap">' + action.captured.map(_lmwCard).join('') + '</div>'
        : '';
      box.className = 'last-move-window ' + ((action.seat % 2 === 0) ? 'lmw-you' : 'lmw-bot');
      box.classList.remove('lmw-hide');
      box.innerHTML = '<div class="lmw-head"><span class="lmw-who"></span></div><div class="lmw-cards">' + _lmwCard(action.played) + '</div>' + cap;
      box.querySelector('.lmw-head').textContent = t(action.seat === 0 ? 'lastmove.you_played' : 'lastmove.played',
                                                     { name: nameOf(action.seat) });
      // Its entrance plays again, restarted through its animation (forcing a
      // layout to restart it cost up to 90 ms per move).
      box.style.display = '';
      if (box.getAnimations) box.getAnimations().forEach(function (an) { an.cancel(); an.play(); });
      if (_lmwTimer) { clearTimeout(_lmwTimer); _lmwTimer = null; }
      if (window.matchMedia && window.matchMedia('(max-width: 600px)').matches) {
        _lmwTimer = setTimeout(function () {
          _lmwTimer = null;
          box.classList.add('lmw-hide');
          setTimeout(function () {
            if (box.classList.contains('lmw-hide')) { box.style.display = 'none'; box.classList.remove('lmw-hide'); }
          }, 320);
        }, 2500);
      }
    }
    function renderSeat(n, count) {
      drawn.seats[n] = count;
      var h = '';
      for (var i = 0; i < count; i++) h += '<div class="card card-back"></div>';
      el('seat-cards-' + n).innerHTML = h || '<span class="zone-empty">—</span>';
    }
    function renderPiles() {
      var chk = V.team_chkobbas || [0, 0];
      drawn.piles = JSON.stringify([V.team_captured, chk]);
      var us = el('team-cap-us'), them = el('team-cap-them');
      us.innerHTML = A.buildCapPile(V.team_captured[0]) + (chk[0] ? '<span class="cap-chk">' + chk[0] + '✦</span>' : '');
      them.innerHTML = A.buildCapPile(V.team_captured[1]) + (chk[1] ? '<span class="cap-chk">' + chk[1] + '✦</span>' : '');
      us.classList.toggle('has-cards', V.team_captured[0] > 0);
      them.classList.toggle('has-cards', V.team_captured[1] > 0);
      if (P) P.stats({ scores: V.match_scores, target: V.target, cards: V.team_captured, chkobbas: chk });
    }
    function renderDeck() {
      var n = V.deck || 0;
      drawn.deck = n;
      A.setDeckCount(n);
      var layers = n >= 20 ? 5 : n >= 12 ? 4 : n >= 6 ? 3 : n >= 2 ? 2 : n >= 1 ? 1 : 0;
      var h = ''; for (var i = 0; i < layers; i++) h += '<div class="card card-back pile-card"></div>';
      el('deck-stack').innerHTML = h;
    }
    function canAct() { return V.your_turn && !busy && !sending; }
    function renderHand() {
      var hc = el('hand-cards');
      drawn.hand = JSON.stringify(V.hand || []);
      hc.innerHTML = A.buildHand(V.hand, canAct());
      hc.querySelectorAll('.hand-card').forEach(A.enhance);
    }
    /* The same cards, only whether I can play them changed: set in place. */
    function setHandPlayable(on) {
      el('hand-cards').querySelectorAll('.hand-card').forEach(function (c) {
        c.classList.toggle('selectable', on);
        if (on) {
          c.setAttribute('tabindex', '0'); c.setAttribute('role', 'button');
          c.setAttribute('aria-label', A.cardAriaLabel ? A.cardAriaLabel(c.dataset.cardStr) : c.dataset.cardStr);
        } else { c.removeAttribute('tabindex'); c.removeAttribute('role'); c.removeAttribute('aria-label'); }
      });
    }
    function setTablePlayable(on) {
      el('table-cards').querySelectorAll('.table-card:not(.table-slot-empty)').forEach(function (c) {
        c.classList.toggle('selectable', on);
      });
    }
    function setHint(s) { el('team-hint').textContent = s || ''; }
    function announce(s) { var a = el('turn-announce'); if (a) a.textContent = s || ''; }
    /* Whose turn (js/turn-ui.js): my hand lifts or dims, the active seat is
       framed (gold; blue for my partner) with "…" by the name, "Your turn!". */
    function seatSpot(n) { return n === 0 ? document.querySelector('#seat-0 .zone-identity-player') : el('seat-' + n); }
    function setActiveSeat(seat) {
      [0, 1, 2, 3].forEach(function (n) {
        var s = el('seat-' + n);
        if (s) s.classList.toggle('seat-active', n === seat);
      });
      if (!window.ChkTurn) return;
      var live = seat != null && seat >= 0 && !V.round_over && !V.match_over;
      var who = !live ? null : seat === 0 ? 'me' : seat === 2 ? 'partner' : 'opp';
      var spot = live ? seatSpot(seat) : null;
      window.ChkTurn.set({ who: who, spot: spot, seats: [0, 1, 2, 3].map(seatSpot),
                           dotsAfter: spot && seat !== 0 ? spot.querySelector('.team-name') : null });
    }
    function render() {
      if (opts.onRender) opts.onRender(V);      // seat heads first: the turn badges go in them
      var hand = JSON.stringify(V.hand || []), table = JSON.stringify(V.table_slots || []);
      if (hand !== drawn.hand) renderHand(); else setHandPlayable(canAct());
      if (table !== drawn.table) renderTable(V.table_slots, canAct(), null, null);
      else setTablePlayable(canAct());
      [1, 2, 3].forEach(function (n) {
        var c = V.counts[String(n)] || 0;
        if (drawn.seats[n] !== c) renderSeat(n, c);
      });
      if (JSON.stringify([V.team_captured, V.team_chkobbas || [0, 0]]) !== drawn.piles) renderPiles();
      else if (P) P.stats({ scores: V.match_scores, target: V.target, cards: V.team_captured, chkobbas: V.team_chkobbas || [0, 0] });
      if ((V.deck || 0) !== drawn.deck) renderDeck();
      renderLastMove(V.last_action);
      el('score-us').textContent = V.match_scores[0];
      el('score-them').textContent = V.match_scores[1];
      setActiveSeat(V.current_seat);
      if (opts.afterRender) opts.afterRender(V);
      if (V.match_over) showMatchOver();
      else if (V.round_over) showRoundOver();
      else {
        el('team-round-over').style.display = 'none';
        el('team-match-over').style.display = 'none';
        if (V.your_turn) { setHint(''); announce(t('game.your_turn_sr')); }
        else setHint('');                      // the "…" by their name says it
      }
    }

    /* ── A seat's card is turned over before it moves ─────────────────── */
    /* A seat's back and the seat, measured before the move writes anything. */
    function seatGeo(seatNo) {
      var zone = el('seat-' + seatNo);
      var anchor = zone.querySelector('.card-back') || zone;
      return { zone: zone, ar: anchor.getBoundingClientRect(), zr: zone.getBoundingClientRect() };
    }
    function revealAt(seatNo, cardStr, geo) {
      return new Promise(function (resolve) {
        geo = geo || seatGeo(seatNo);
        var zone = geo.zone, ar = geo.ar, zr = geo.zr;
        if (zone.style.position !== 'relative') zone.style.position = 'relative';
        var pos;
        if (seatNo === 1) pos = { x: zr.width + 34, y: ar.top - zr.top + ar.height / 2 };
        else if (seatNo === 3) pos = { x: -34, y: ar.top - zr.top + ar.height / 2 };
        else pos = { x: ar.left - zr.left + ar.width / 2, y: ar.top - zr.top + ar.height / 2 + 14 };
        var reveal = A.revealCard(zone, ar, cardStr, pos, function () { sfx('play', .4); }, zr);
        setTimeout(function () { resolve(reveal); }, A.BOT_REVEAL_FLIP_MS);
      });
    }

    /* ── One move → its animation (a promise) ──────────────────────────── */
    function animateEvent(ev) {
      return new Promise(function (resolve) {
        var seat = ev.seat;
        var ours = seat % 2 === 0;
        // Everything this move measures, before it writes anything (one layout).
        var geo = seat !== 0 ? seatGeo(seat) : null;
        var src0 = null, rect0 = null, snapMine = null;
        if (seat === 0) {
          el('hand-cards').querySelectorAll('.hand-card').forEach(function (c) { if (!src0 && A.cardStrOnEl(c) === ev.played) src0 = c; });
          if (ev.captured && ev.captured.length) rect0 = (src0 || el('hand-cards')).getBoundingClientRect();
          else snapMine = A.takeSnap(src0, true);
        }
        renderLastMove(ev.last_action);
        setHint('');
        setActiveSeat(seat, true);
        if (opts.onMoveStart) opts.onMoveStart(ev);
        var isCapture = ev.captured && ev.captured.length;
        var pileSel = ours ? PILE.us : PILE.them;
        // A new round or view that arrives while this move still plays takes
        // over (M9): from then on no timer of this move may draw, or it would
        // put the old table back over the new round's deal.
        var g0 = _gen;
        function stale(drop) {
          if (g0 === _gen) return false;
          if (drop && drop.parentNode) drop.parentNode.removeChild(drop);
          resolve();
          return true;
        }

        function afterMove() {
          if (stale()) return;
          V.hand = ev.your_hand; V.counts = ev.counts;
          if (ev.dealt) {
            animateDealTeam().then(resolve);
          } else {
            // Only what changed: the played card's seat was already redrawn.
            [1, 2, 3].forEach(function (n) {
              var c = V.counts[String(n)] || 0;
              if (drawn.seats[n] !== c) renderSeat(n, c);
            });
            if (JSON.stringify(V.hand || []) !== drawn.hand) renderHand();
            resolve();
          }
        }

        function doCapture(sourceEl, sourceRect) {
          var tc = el('table-cards');
          var capEls = [];
          ev.captured.forEach(function (cs) {
            tc.querySelectorAll('.table-card:not(.table-slot-empty)').forEach(function (c) {
              if (A.cardStrOnEl(c) === cs && capEls.indexOf(c) < 0) capEls.push(c);
            });
          });
          var temp = A.floatingCard(ev.played, sourceRect);
          if (sourceEl && sourceEl.parentNode) sourceEl.parentNode.removeChild(sourceEl);

          function fly() {
            if (stale(temp)) return;
            var flyEls = capEls.concat([temp]);
            var rects = A.snapshotFlyRects(flyEls);
            var flyMs = A.pileFlyDurationMs(A.CAPTURE_FLY_BASE_MS, flyEls.length);
            // Our team's 7aya gets the full show; theirs a small one.
            A.flyToPile(flyEls, pileSel, flyMs, rects, { small: !ours });
            setTimeout(function () {
              if (temp.parentNode) temp.parentNode.removeChild(temp);
              if (stale()) return;
              renderTable(ev.table_slots, false, null, null);
              V.team_captured[seat % 2] += ev.captured.length + 1;
              if (ev.chkobba && V.team_chkobbas) V.team_chkobbas[seat % 2]++;
              renderPiles();
              afterMove();
            }, A.captureReadMs(flyMs) + A.CAPTURE_SYNC_PAD_MS);
          }

          if (ev.chkobba) {
            capEls.forEach(function (c) { c.classList.add('chkobba-glow'); });
            var felt = document.querySelector('.felt-cards') || document.querySelector('.felt');
            // Our team's Chkobba (mine or my partner's): the full celebration.
            // The other team's: a small one.
            setTimeout(function () { A.chkobbaAnimation(felt || document.body, fly, { small: !ours }); },
                       A.BOT_CHKOBBA_PRE_ANIM_MS - A.BOT_POST_REVEAL_CAPTURE_MS);
          } else {
            capEls.forEach(function (c) { c.classList.add('capture-flash'); });
            fly();
          }
        }

        function doTrail(sourceEl) {
          if (stale(sourceEl)) return;
          var snap = A.takeSnap(sourceEl, true);
          if (sourceEl && sourceEl.parentNode) sourceEl.parentNode.removeChild(sourceEl);
          renderTable(ev.table_slots, false, ev.played, snap);
          setTimeout(afterMove, A.PLAY_MS + 60);
        }

        if (seat === 0) {
          V.hand = V.hand.filter(function (c) { return c !== ev.played; });
          sfx('play', .4);
          if (isCapture) {
            renderHand();
            doCapture(src0, rect0);
          } else {
            renderHand();
            renderTable(ev.table_slots, false, ev.played, snapMine);
            setTimeout(afterMove, A.PLAY_MS + 60);
          }
        } else {
          revealAt(seat, ev.played, geo).then(function (revealEl) {
            if (stale(revealEl)) return;
            V.counts[String(seat)] = Math.max(0, (V.counts[String(seat)] || 0) - 1);
            renderSeat(seat, V.counts[String(seat)]);
            setTimeout(function () {
              if (stale(revealEl)) return;
              var r = revealEl.getBoundingClientRect();
              if (isCapture) doCapture(revealEl, r);
              else doTrail(revealEl);
            }, A.BOT_POST_REVEAL_CAPTURE_MS);
          });
        }
      });
    }

    /* Moves are shown one after another, in the order they came. */
    function run(events, view) {
      var g = _gen;
      busy = true; sending = false;
      _target = view;
      clearSelection();
      queue = queue.then(function () {
        return (events || []).reduce(function (p, ev) {
          return p.then(function () { if (g === _gen) return animateEvent(ev); }).then(function () {
            if (g !== _gen) return;
            if (P) P.move(nameOf(ev.seat), ev, ev.seat === 0);   // listed once the card has landed
          });
        }, Promise.resolve());
      }).then(function () {
        if (g !== _gen) return;
        if (_target === view) { _target = null; busy = false; }   // nothing newer on its way
        V = view; render();
      });
      return queue;
    }
    /* A view with no moves in it (a seat changed, someone is ready…): shown
       after the moves already on their way. */
    function setView(view) {
      var g = _gen;
      queue = queue.then(function () {
        if (g !== _gen) return;
        V = view; _target = null; busy = false; render();
      });
      return queue;
    }
    function fail(view) { sending = false; if (view) setView(view); else render(); }

    /* ── Deals ─────────────────────────────────────────────────────────── */
    function _collectDealEls(includeTable) {
      var items = [];
      if (includeTable) {
        document.querySelectorAll('#table-cards .table-card:not(.table-slot-empty)').forEach(function (e, r) {
          items.push({ el: e, rot: 0, round: r });
        });
      }
      [1, 2, 3].forEach(function (n) {
        document.querySelectorAll('#seat-cards-' + n + ' .card-back').forEach(function (e, r) {
          items.push({ el: e, rot: -8, round: r });
        });
      });
      document.querySelectorAll('#hand-cards .hand-card').forEach(function (e, r) {
        items.push({ el: e, rot: 8, round: r });
      });
      return items;
    }
    function animateDealTeam() {
      return new Promise(function (resolve) {
        renderHand(); [1, 2, 3].forEach(function (n) { renderSeat(n, V.counts[String(n)] || 0); });
        V.deck = Math.max(0, (V.deck || 0) - 12);
        renderDeck();
        setTimeout(resolve, A.dealItems(_collectDealEls(false)));
      });
    }
    function animateDealFresh() {
      return new Promise(function (resolve) { setTimeout(resolve, A.dealItems(_collectDealEls(true))); });
    }
    /* A new round: the first view, the deal, then any moves already made. */
    function freshRound(viewPre, events, view) {
      var g = ++_gen;
      busy = true; sending = false;
      _target = view;
      queue = Promise.resolve().then(function () {
        el('team-round-over').style.display = 'none';
        el('team-match-over').style.display = 'none';
        V = viewPre; render();
        return animateDealFresh();
      }).then(function () {
        if (g !== _gen) return;
        busy = false;
        if ((events || []).length) return run(events, view);
        V = view; _target = null; render();
      });
      return queue;
    }

    /* ── Round and match panels (the notebook scorecard) ───────────────── */
    function _nbScore(v) { return v > 0 ? '+' + v : '—'; }
    function fillRound(rowsId, usId, themId) {
      el(rowsId).innerHTML = (V.round_breakdown || []).map(function (r) {
        return '<div class="nb-row"><span class="nb-label">' + ChkI18n.tx(r.label) + '</span>' +
               '<span class="nb-score' + (r.us ? '' : ' zero') + '">' + _nbScore(r.us) + '</span>' +
               '<span class="nb-score nb-score-right' + (r.them ? '' : ' zero') + '">' + _nbScore(r.them) + '</span></div>';
      }).join('') || '';
      var rp = V.round_points || [0, 0];
      el(usId).textContent = rp[0];
      el(themId).textContent = rp[1];
    }
    function showRoundOver() {
      fillRound('team-breakdown', 'tro-us', 'tro-them');
      el('tro-match').textContent = t('roundover.match_total', { a: V.match_scores[0], b: V.match_scores[1] });
      el('team-round-over').style.display = 'flex';
      if (opts.onRoundOver) opts.onRoundOver(V);
    }
    var _celebrated = false;
    function showMatchOver() {
      el('team-round-over').style.display = 'none';
      var win = V.match_winner === 0;
      el('team-match-over').classList.toggle('lose', !win);
      fillRound('tmo-breakdown', 'tmo-us', 'tmo-them');
      el('team-match-over').style.display = 'flex';
      // The results screen (partials/results_hero.html, js/game-juice.js).
      if (window.ChkResults) window.ChkResults.fill({
        outcome: win ? 'win' : 'lose', my: V.match_scores[0], opp: V.match_scores[1],
        oppLabel: shownName(1) + ' · ' + shownName(3), feats: V.my_match_feats || null });
      if (win && !_celebrated) { _celebrated = true; A.matchWinCelebration(); }
      if (opts.onMatchOver) opts.onMatchOver(V);
      if (window.ChkSaveCard) window.ChkSaveCard.show(el('tmo-save'));   // a guest's save card, if it's time
      document.dispatchEvent(new CustomEvent('chk-match-over'));   // the post-game name popup
    }

    /* ── Input: the same taps as solo ──────────────────────────────────── */
    function clearSelection() {
      selIdx = null; selSet = [];
      window.ChkCapture.hide();
      document.querySelectorAll('#table-cards .table-card').forEach(function (c) {
        c.classList.remove('valid-capture', 'highlighted', 'selected');
      });
      document.querySelectorAll('#hand-cards .hand-card').forEach(function (c) { c.classList.remove('selected'); });
    }
    function _capOpts(idx) {
      var o = (V.capture_map && V.capture_map[String(idx)]) || [];
      return o.filter(function (x) { return x.is_capture; });
    }
    function _sortJoin(a) { return a.slice().sort(function (x, y) { return x - y; }).join(','); }
    function submit(handIdx, tableIdxs) {
      if (!canAct()) return;
      if (opts.canSend && !opts.canSend()) {        // not connected: refused out loud
        clearSelection();
        if (opts.blocked) opts.blocked();
        return;
      }
      sending = true; clearSelection();
      renderHand();
      setHint('');
      opts.play(handIdx, tableIdxs || []);
    }

    el('hand-cards').addEventListener('click', function (e) {
      var c = e.target.closest('.hand-card');
      if (!c || !canAct()) return;
      var idx = parseInt(c.dataset.handIndex, 10);
      if (selIdx === idx) { clearSelection(); setHint(''); return; }
      var caps = _capOpts(idx);
      if (caps.length === 0) { submit(idx, []); return; }
      if (caps.length === 1) { submit(idx, caps[0].table_indices); return; }
      clearSelection();
      selIdx = idx; c.classList.add('selected');
      var involved = {};
      caps.forEach(function (o) { o.table_indices.forEach(function (ti) { involved[ti] = true; }); });
      document.querySelectorAll('#table-cards .table-card:not(.table-slot-empty)').forEach(function (tc) {
        if (involved[parseInt(tc.dataset.tableIndex, 10)]) tc.classList.add('highlighted', 'valid-capture');
      });
      window.ChkCapture.show(caps, function (o) { if (canAct()) submit(idx, o.table_indices); });
      setHint(t('capture.choose_hint'));
    });
    el('table-cards').addEventListener('click', function (e) {
      var c = e.target.closest('.table-card');
      if (!c || !canAct() || selIdx === null || !c.classList.contains('valid-capture')) return;
      var ti = parseInt(c.dataset.tableIndex, 10);
      var pos = selSet.indexOf(ti);
      if (pos >= 0) { selSet.splice(pos, 1); c.classList.remove('selected'); }
      else { selSet.push(ti); c.classList.add('selected'); }
      window.ChkCapture.narrow(selSet);
      var want = _sortJoin(selSet), caps = _capOpts(selIdx);
      for (var i = 0; i < caps.length; i++) {
        if (_sortJoin(caps[i].table_indices) === want) { submit(selIdx, caps[i].table_indices); return; }
      }
    });

    /* Back from a hidden tab, a resize mid-animation, or the screen found
       different from the state while still (chkobba-anim.js check): drop the
       running animations and show the state they were leading to. */
    window.addEventListener('chk-anim-flush', function (e) {
      var why = e.detail && e.detail.reason;
      if (why !== 'visible' && why !== 'resize' && why !== 'rotate' && why !== 'mismatch') return;
      if (!busy && !_target) { render(); return; }
      _gen++;
      queue = Promise.resolve();
      document.querySelectorAll('body > .opp-reveal-card').forEach(function (n) { n.remove(); });
      if (_target) { V = _target; _target = null; }
      busy = false; render();
    });
    A.watchState(function () {
      if (busy || V.round_over || V.match_over) return null;
      return {
        hand: (V.hand || []).slice(),
        table: (V.table_slots || []).filter(function (s) { return s && s.card; }).map(function (s) { return s.card; })
      };
    });

    /* ── Boot: a fresh round animates its opening deal ────────────────── */
    if (V.moves_played === 0 && !V.round_over && !V.match_over) {
      busy = true;
      render();
      // Pictures, sounds and effects ready first (ChkAnim.prepare, capped), so
      // the first deal does not stall; the cards stay hidden until it starts.
      var waiting = _collectDealEls(true);
      waiting.forEach(function (it) { it.el.style.visibility = 'hidden'; });
      var bootGen = _gen;
      queue = (A.prepare ? A.prepare() : Promise.resolve()).then(function () {
        waiting.forEach(function (it) { it.el.style.visibility = ''; });
        if (bootGen !== _gen) return;              // a newer view took over meanwhile
        return animateDealFresh().then(function () { busy = false; render(); });
      });
    } else {
      render();
    }

    return {
      run: run, setView: setView, freshRound: freshRound, fail: fail, render: render,
      view: function () { return V; }, busy: function () { return busy || sending; },
      setHint: setHint, nameOf: nameOf
    };
  }

  window.ChkTeamTable = { create: create };
})();
