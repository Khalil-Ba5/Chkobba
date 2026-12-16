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
      // Retry quickly after a drop (default backoff grows to 5 s).
      this.socket  = io({ transports: ['websocket', 'polling'],
                          reconnectionDelay: 500, reconnectionDelayMax: 2000 });
      if (window.ChkConnStats) window.ChkConnStats.attach(this.socket);   // admin "Connection health"
      this._wireUp();
    },

    _wireUp: function () {
      var self = this;
      var hasConnected = false;

      this.socket.on('connect', function () {
        // Reset delta dedup on reconnect so post-rejoin events are not dropped.
        if (hasConnected) self.lastSeq = 0;
        hasConnected = true;

        self._setStatus('connected');
        if (self._moved) return;            // another tab has the game; wait for "Play here"
        self.socket.emit('game_join', { room_id: self.roomId });
      });

      // Lost: socket.io keeps trying (orange); offline or out of tries (red).
      this.socket.on('disconnect', function () {
        self._setStatus(navigator.onLine === false ? 'disconnected' : 'reconnecting');
      });
      this.socket.io.on('reconnect_failed', function () { self._setStatus('disconnected'); });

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
        var eng = window._gameEngine;
        if (!eng) return;
        // An older snapshot arriving after newer events would roll the table back.
        if (data && data.seq && data.seq < self.lastSeq) return;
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
      });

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
        self.socket.on(evt, function (data) {
          data = data || {};
          if (data.seq && data.seq <= self.lastSeq) return; // dedupe
          if (data.seq) {
            // Every room update carries the next number: a jump means one was
            // missed, so fetch the whole state (the event itself still runs).
            if (self.lastSeq && data.seq > self.lastSeq + 1) self._gap(self.lastSeq, data.seq);
            self.lastSeq = data.seq;
          }
          if (self.handlers[evt]) self.handlers[evt](data);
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
        if (!silent && Date.now() - lastPacket > 6500) { silent = true; self._setStatus('reconnecting'); }
      }, 1000);

      // Back online or back in front: reconnect now rather than at the next retry.
      function wake() {
        if (self.socket && !self.socket.connected && !self._moved) self.socket.connect();
      }
      window.addEventListener('online', wake);
      window.addEventListener('offline', function () { self._setStatus('disconnected'); });
      document.addEventListener('visibilitychange', function () {
        if (document.visibilityState === 'visible') wake();
      });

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

    // Emit a play_card event to the server
    playCard: function (card, captures) {
      if (!this.socket || !this.socket.connected) return;
      this.socket.emit('play_card', {
        room_id:  this.roomId,
        card:     card,
        captures: captures || [],
        turn_key: this.turnKey || undefined,  // 1v1: the turn this move was made in
        action_id: this.actionId()
      });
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
