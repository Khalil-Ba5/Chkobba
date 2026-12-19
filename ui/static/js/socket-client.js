/**
 * socket-client.js — Chkobba SocketIO client wrapper (Phase 3)
 *
 * Exposes:
 *   window.Game          — singleton; call Game.init(roomId, mySeat) on DOMContentLoaded
 *   window.cardStrToData — converts a card display string ("7♦") to server data {suit, rank}
 *
 * The client wires into the existing AJAX engine via window._gameEngine which
 * the game IIFE exposes at the bottom of index.html.
 */
(function () {
  'use strict';

  // ------------------------------------------------------------------
  // Card string ↔ data conversion
  // Card strings are "rank-label + suit-symbol", e.g. "7♦", "K♠", "A♥"
  // ------------------------------------------------------------------
  var SUIT_TO_NAME = { '♦': 'DENARI', '♥': 'CUPS', '♠': 'SWORDS', '♣': 'CLUBS' };
  // Rank labels from engine/utils.py: A 2 3 4 5 6 7 J Q K
  // JACK=9→"J", KNIGHT=8→"Q", KING=10→"K"
  var RANK_TO_VAL  = { 'A': 1, '2': 2, '3': 3, '4': 4, '5': 5,
                       '6': 6, '7': 7, 'J': 9, 'Q': 8, 'K': 10 };

  function cardStrToData(str) {
    if (!str || str.length < 2) return null;
    var sym  = str.slice(-1);
    var rnk  = str.slice(0, -1);
    var suit = SUIT_TO_NAME[sym];
    var rank = RANK_TO_VAL[rnk];
    if (!suit || rank === undefined) return null;
    return { suit: suit, rank: rank };
  }

  window.cardStrToData = cardStrToData;

  // ------------------------------------------------------------------
  // Game singleton
  // ------------------------------------------------------------------
  var GONE = { not_in_room: 1, room_not_found: 1, no_active_game: 1, start_new_game: 1 };

  var Game = {
    socket:   null,
    roomId:   null,
    mySeat:   null,
    lastSeq:  0,
    handlers: {},

    init: function (roomId, mySeat) {
      this.roomId  = roomId;
      this.mySeat  = mySeat;
      // Backoff with jitter, polling fallback, wake-ups: js/conn-life.js.
      this.socket  = io(window.ChkConn ? window.ChkConn.options()
                        : { transports: ['websocket', 'polling'], reconnectionDelay: 500, reconnectionDelayMax: 5000 });
      if (window.ChkConnStats) window.ChkConnStats.attach(this.socket);   // admin "Connection health"
      // Every move is shown by the table's one queue (js/table-queue.js), in order, one at a time.
      var me = this;
      this.stream = window.ChkTable ? window.ChkTable.stream({
        mySeat: function (d) { return typeof d.seat === 'number' && d.seat === me.mySeat; },
        isAck: function () { var e = window._gameEngine; return !!(e && e._lastPredicted); },   // my move is on the table, waiting to be confirmed
        onGap: function (had, got) { me._gap(had, got); }
      }) : null;
      this._wireUp();
    },

    _wireUp: function () {
      var self = this;
      var hasConnected = false;

      // Every (re)connect: join again, which sends the whole state (never
      // trust what the page had), then send a move that never got its answer.
      function rejoin() {
        // Reset delta dedup on reconnect so post-rejoin events are not dropped.
        if (hasConnected) { self.lastSeq = 0; if (self.stream) self.stream.reset(); }
        if (hasConnected && self._pending) self._pending.resend = true;
        hasConnected = true;
        if (self._moved) return;            // another tab has the game; wait for "Play here"
        self.socket.emit('game_join', { room_id: self.roomId });
      }
      if (window.ChkConn) {
        window.ChkConn.attach(this.socket, { rejoin: rejoin, paused: function () { return self._moved || self._gone; } });
      } else {
        this.socket.on('connect', function () { self._setStatus('connected'); rejoin(); });
        this.socket.on('disconnect', function () { self._setStatus('reconnecting'); });
      }
      this.socket.io.on('reconnect_failed', function () { self._setStatus('disconnected'); });
      // A deploy: the previous server still holds the game for a moment.
      // "Reconnexion…" (taps refused, a waiting move kept), then join again.
      this.socket.on('room_handoff', function (d) {
        if (window.ChkConn) window.ChkConn.setState('reconnecting');
        if (self._pending) self._pending.resend = true;
        clearTimeout(self._handoffT);
        self._handoffT = setTimeout(function () {
          if (self.socket.connected && !self._moved) { self.lastSeq = 0; if (self.stream) self.stream.reset(); self.socket.emit('game_join', { room_id: self.roomId }); }
        }, (d && d.retry_ms) || 500);
      });
      // Another instance saved a newer copy of the room (a deploy): join again.
      this.socket.on('resync_needed', function () {
        self.lastSeq = 0; if (self.stream) self.stream.reset();
        if (!self._moved) self.socket.emit('game_join', { room_id: self.roomId });
      });

      // The same player opened this game in another tab, which now has it.
      this.socket.on('session_moved', function () {
        self._moved = true;
        self._showMoved();
      });

      // socket.io v4 fires 'reconnect' on the Manager, not the Socket.
      // Use 'connect' (fires after every successful connection, including reconnects).
      // The join above re-registers the room each time.

      // ------------------------------------------------------------------
      // state_snapshot — authoritative full state from server
      // ------------------------------------------------------------------
      this.socket.on('state_snapshot', function (data) {
        if (self.stream) self.stream.push('state_snapshot', data, function (job) { self._snapshot(data, job); });
        else self._snapshot(data, {});
      });
      this._snapshot = function (data, job) {
        var eng = window._gameEngine;
        if (!eng) return;
        if (window.ChkConn && window.ChkConn.state !== 'connected' && self.socket.connected)
          window.ChkConn.setState('connected');            // joined: the game is ours again
        self._maybeResend(data);
        // An older snapshot arriving after newer events would roll the table back.
        if (data && data.seq && data.seq < self.lastSeq) return;
        // Back from the background with many moves waiting: show the state at once (js/table-queue.js).
        if (job && job.jump && window.ChkAnim && window.ChkAnim.finishAll) window.ChkAnim.finishAll('jump');
        try {

        // Save the previous state BEFORE overwriting it, so applyState can
        // diff old vs new table slots for the capture-fly animation.
        var prevState = eng.getState ? eng.getState() : null;

        eng.setState(data);
        self.lastSeq = data.seq || 0;

        // During deal / bot flip / capture fly the animation pipeline owns card-zone DOM.
        if (eng.shouldDeferSnapshotDom ? eng.shouldDeferSnapshotDom() :
            ((eng.isDealing && eng.isDealing()) ||
             (eng.isBotAnimating && eng.isBotAnimating()) ||
             (eng.isBotRevealPipelineActive && eng.isBotRevealPipelineActive()))) {
          eng.applyState(data, null, prevState);
          return;
        }

        var pred = eng._lastPredicted;
        if (pred) {
          eng._lastPredicted = null;
          if (eng.statesMatch && eng.statesMatch(pred, data)) {
            if (data.commentary_toast && window.showCommentaryToast)
              window.showCommentaryToast(data.commentary_toast);
            if (data.bot_computing && !data.has_pending_bot) {
              if (eng.applyState) eng.applyState(data, null, prevState);
              return;
            }
            if (data.has_pending_bot) {
              if (eng.onServerConfirm) {
                eng.onServerConfirm(data);
              } else {
                eng.applyState(data, null, prevState);
              }
              return;
            }
            if (data.round_over || data.match_over) {
              eng.applyState(data, null, prevState);
            }
            return;
          }
          if (eng.reconcile) { eng.reconcile(data); return; }
        }

        // No prediction pending — apply state directly, passing the previous
        // state so the capture animation can compare old vs new table cards.
        eng.applyState(data, null, prevState);
        } finally {
          if (eng.clearPlayBusy) eng.clearPlayBusy();
        }
      };

      // ------------------------------------------------------------------
      // Delta events — used for animation hints; seq-deduped
      // ------------------------------------------------------------------
      var deltaEvents = [
        'card_played', 'cards_captured', 'score_updated', 'turn_changed',
        'hand_dealt', 'hand_dealt_private', 'round_over', 'match_over',
        'bot_thinking', 'turn_timeout', 'turn_timer', 'quick_chat', 'round_ready',
        // Multiplayer room events
        'game_start', 'room_player_joined', 'match_starting',
        'waiting_state', 'room_closed', 'chat_message',
        // Disconnection handling
        'player_disconnected', 'player_reconnected',
        'player_replaced_with_bot', 'you_were_replaced',
        // Rematch flow
        'rematch_offered', 'rematch_offered_sent',
        'rematch_accepted', 'rematch_declined',
        // Matchmaking
        'matchmaking_status',
        'player_profile_updated',
        'friend_request_received',
        'friend_request_resolved',
        'play_invite_received',
        'play_invite_resolved',
      ];
      deltaEvents.forEach(function (evt) {
        function run(data) {
          if (data.seq && data.seq <= self.lastSeq) return; // dedupe
          if (data.seq) {
            // Every room update carries the next number: a jump means one was
            // missed, so fetch the whole state (the event itself still runs).
            if (self.lastSeq && data.seq > self.lastSeq + 1) self._gap(self.lastSeq, data.seq);
            self.lastSeq = data.seq;
          }
          if (self.handlers[evt]) self.handlers[evt](data);
        }
        self.socket.on(evt, function (data) {
          data = data || {};
          if (self.stream) self.stream.push(evt, data, function () { run(data); });
          else run(data);
        });
      });

      // Heartbeat: the server pings every 5 s. More than 6.5 s with no packet
      // at all means the link is down: show the banner now, before the socket
      // itself gives up (~10 s) and starts reconnecting.
      var lastPacket = Date.now(), silent = false;
      function beat() {
        lastPacket = Date.now();
        if (silent) { silent = false; if (self.socket.connected) self._setStatus('connected'); }
      }
      this.socket.io.on('open', function () {
        beat();
        self.socket.io.engine.on('packet', beat);
      });
      setInterval(function () {
        if (!self.socket.connected || self._gone || document.hidden) { lastPacket = Date.now(); return; }
        if (!silent && Date.now() - lastPacket > 6500) {
          silent = true;
          self._setStatus('reconnecting');
          if (window.ChkConn && window.ChkConn.wake) window.ChkConn.wake('silent');   // probe; drop if dead
        }
      }, 1000);

      this.socket.on('error', function (data) {
        var code = (data || {}).code;
        console.warn('[socket] server error:', code);
        // The room is gone (the server restarted without a shared store, or the
        // game was cleaned up): say so instead of leaving a frozen table.
        if (GONE[code] && self.roomId) self._showGone();
        if (code === 'rate_limited') self._note(window.ChkI18n ? ChkI18n.err(code) : '');
      });
    },

    // A short line at the top of the page ("You're going a bit fast…").
    _note: function (text) {
      if (!text) return;
      var el = document.getElementById('chk-socket-note');
      if (!el) {
        el = document.createElement('div');
        el.id = 'chk-socket-note';
        el.setAttribute('role', 'status');
        el.style.cssText = 'position:fixed;top:12px;left:50%;transform:translateX(-50%);z-index:9999;'
          + 'max-width:90vw;padding:10px 16px;border-radius:10px;background:rgba(20,20,20,.92);color:#fff;'
          + 'font:600 15px/1.35 system-ui,sans-serif;text-align:center;box-shadow:0 4px 14px rgba(0,0,0,.35)';
        document.body.appendChild(el);
      }
      el.textContent = text;
      el.hidden = false;
      clearTimeout(this._noteT);
      this._noteT = setTimeout(function () { el.hidden = true; }, 3500);
    },

    gaps: 0,
    _gapAt: 0,
    _gap: function (had, got) {
      this.gaps++;
      console.warn('[socket] missed update(s) ' + (had + 1) + '-' + (got - 1) + ', resyncing');
      var now = Date.now();
      if (now - this._gapAt < 1500) return;      // one resync covers a burst
      this._gapAt = now;
      if (this.socket && this.socket.connected)
        this.socket.emit('request_resync', { room_id: this.roomId });
    },

    // A random id per action: the server ignores one it has already handled.
    actionId: function () {
      var a = new Uint32Array(3);
      (window.crypto || window.msCrypto).getRandomValues(a);
      return Array.prototype.map.call(a, function (n) { return n.toString(36); }).join('');
    },

    // Register a handler for a specific delta event
    on: function (name, fn) { this.handlers[name] = fn; return this; },

    // A tapped card.  Returns false (and says so) when it cannot be sent:
    // the page then leaves the card in the hand.  The server answers every
    // move (see ui/sockets.on_play_card); until then the page waits, and
    // another tap is refused.  A move that got no answer before the socket
    // dropped is sent again after the reconnect, with the same action id
    // (the server never applies it twice).
    _pending: null,
    playCard: function (card, captures, cardStr) {
      if (!this.socket || !this.socket.connected || (window.ChkConn && window.ChkConn.blocked())) {
        if (window.ChkConn) window.ChkConn.tapBlocked();
        return false;
      }
      var payload = {
        room_id:  this.roomId,
        card:     card,
        captures: captures || [],
        turn_key: this.turnKey || undefined,  // 1v1: the turn this move was made in
        action_id: this.actionId()
      };
      this._pending = { payload: payload, cardStr: cardStr || null, at: Date.now() };
      this._sendPending();
      return true;
    },

    _sendPending: function () {
      var self = this, p = this._pending;
      if (!p || !this.socket || !this.socket.connected) return;
      p.resend = false;
      if (window.ChkPerf) window.ChkPerf.sent();
      var slow = setTimeout(function () {
        if (self._pending === p && self._note) self._note(t('connection.move_waiting'));
      }, 1500);
      this.socket.timeout(10000).emit('play_card', p.payload, function (err, res) {
        clearTimeout(slow);
        if (window.ChkPerf) window.ChkPerf.answered();
        if (self._pending !== p) return;
        if (err) {
          // No answer: if the socket dropped, the reconnect sends it again;
          // if it is still up, ask for the real state.
          if (self.socket.connected) {
            self._pending = null;
            self.socket.emit('request_resync', { room_id: self.roomId });
          }
          return;
        }
        res = res || {};
        var eng = window._gameEngine;
        if (res.retry) { p.resend = true; return; }      // the server is restarting: after the reconnect
        self._pending = null;
        // Refused: the card flies back first (it needs where it waited),
        // then the waiting look is cleared.
        if (!res.ok && eng && eng.onMoveRefused) eng.onMoveRefused(p.cardStr, res.code);
        if (eng && eng.onMoveSettled) eng.onMoveSettled();
        if (res.ok) return;
        if (res.code !== 'rate_limited' && res.code !== 'not_in_room')
          self._note(t('connection.move_back'));
      });
    },

    // After a reconnect the full state arrives first: send the waiting move
    // again only if it is still possible (the card still in hand, our turn).
    _maybeResend: function (data) {
      var p = this._pending;
      if (!p || !p.resend || !data) return;
      var inHand = !p.cardStr || (data.human_hand || []).indexOf(p.cardStr) >= 0;
      if (!inHand) { this._pending = null; return; }       // it was played before the drop
      if (!data.human_is_current) { this._pending = null; return; }
      if (data.turn && data.turn.key) p.payload.turn_key = data.turn.key;
      var self = this;
      setTimeout(function () { self._sendPending(); }, 0);
    },

    turnKey: null,

    _showMoved: function () {
      var self = this;
      var el = document.getElementById('session-moved');
      if (!el) {
        el = document.createElement('div');
        el.id = 'session-moved';
        el.className = 'session-moved';
        el.setAttribute('role', 'alertdialog');
        el.setAttribute('aria-labelledby', 'session-moved-title');
        el.innerHTML = '<div class="session-moved-card">' +
          '<h2 id="session-moved-title"></h2><p></p>' +
          '<button type="button" class="btn-primary"></button></div>';
        el.querySelector('h2').textContent = t('session.moved_title');
        el.querySelector('p').textContent = t('session.moved_body');
        el.querySelector('button').textContent = t('session.play_here');
        el.querySelector('button').addEventListener('click', function () {
          self._moved = false;
          el.classList.remove('show');
          self.lastSeq = 0;
          if (self.socket && self.socket.connected)
            self.socket.emit('game_join', { room_id: self.roomId });
        });
        document.body.appendChild(el);
      }
      el.classList.add('show');
      var b = el.querySelector('button');
      if (b) b.focus();
    },

    _showGone: function () {
      if (document.getElementById('session-gone')) return;
      var st = window._gameEngine && window._gameEngine.getState && window._gameEngine.getState();
      if (st && st.match_over) return;            // a finished match stays on screen
      var rep = document.getElementById('replaced-overlay');
      if (rep && !rep.classList.contains('hidden')) return;   // already explained
      this._gone = true;
      if (this.socket) this.socket.io.reconnection(false);
      var bar = document.getElementById('conn-banner');
      if (bar) bar.classList.remove('show');
      var el = document.createElement('div');
      el.id = 'session-gone';
      el.className = 'session-moved show';
      el.setAttribute('role', 'alertdialog');
      el.setAttribute('aria-labelledby', 'session-gone-title');
      el.innerHTML = '<div class="session-moved-card">' +
        '<h2 id="session-gone-title"></h2><p></p>' +
        '<a class="btn-primary" href="/lobby"></a></div>';
      el.querySelector('h2').textContent = t('session.gone_title');
      el.querySelector('p').textContent = t('session.gone_body');
      el.querySelector('a').textContent = t('session.to_lobby');
      document.body.appendChild(el);
      el.querySelector('a').focus();
    },

    _setStatus: function (status) {
      if (window.ChkConn) {
        // js/conn-life.js draws the dot and the banner (tea loader + status).
        if (status !== 'connected' || this.socket && this.socket.connected) {
          window.ChkConn.state = status === 'disconnected' ? 'offline' : status;
          window.ChkConn.render(window.ChkConn.state);
        }
        return;
      }
      // A banner for the player's own connection (the opponent's has its own).
      var bar = document.getElementById('conn-banner');
      if (!bar && status !== 'connected') {
        bar = document.createElement('div');
        bar.id = 'conn-banner';
        bar.className = 'conn-banner';
        bar.setAttribute('role', 'status');
        bar.textContent = t('connection.lost');
        var tea = document.getElementById('tea-tpl');
        if (tea && tea.content) bar.insertBefore(tea.content.cloneNode(true), bar.firstChild);   // decoration
        document.body.appendChild(bar);
      }
      if (bar) bar.classList.toggle('show', status !== 'connected');

      var text = t('connection.' + (status === 'connected' || status === 'reconnecting' ? status : 'disconnected'));
      var dot = document.querySelector('.conn-dot');
      if (dot) {
        dot.className = 'conn-dot ' + status;            // green, orange or red (style.css)
        dot.setAttribute('aria-label', text);
        dot.title = text;
      }
      var label = document.getElementById('conn-status-text');
      if (label) label.textContent = text;
    }
  };

  window.Game = Game;
})();
