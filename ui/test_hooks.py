"""Test-only routes, for browser tests that need a given deal (a Chkobba, the 7aya).

Registered only when CHKOBBA_TEST_HOOKS=1 and the app is not running in
production (RENDER=true); otherwise this module adds nothing.

POST /__test/rig  {"room_id": "...", "hands": {"0": ["7♦", "3♣"], "1": [...]},
                   "table": ["7♣"]}
    Moves the named cards into those hands and onto the table by swapping
    them with the cards there now, so the 40 cards stay the same set and every
    rule keeps working. Cards already captured cannot be moved. The table
    becomes exactly the listed cards (the others go back to the deck); the
    deck keeps its size, so deals stay even (surplus cards go to the last
    seat's captured pile, a shortfall comes back from a pile). The
    page then reloads (or emits request_resync) to see the new deal.
"""
from __future__ import annotations

import os

from flask import jsonify, request

from engine.game_state import Card, Rank, Suit

_SUITS = {"♦": Suit.DENARI, "♥": Suit.CUPS, "♠": Suit.SWORDS, "♣": Suit.CLUBS}
_RANKS = {"A": 1, "2": 2, "3": 3, "4": 4, "5": 5, "6": 6, "7": 7, "Q": 8, "J": 9, "K": 10}


def enabled(is_production: bool) -> bool:
    return os.environ.get("CHKOBBA_TEST_HOOKS") == "1" and not is_production


def check_production() -> None:
    """The hooks can rig the deal: in production (RENDER set) asking for them is
    a configuration mistake, so the server refuses to start instead of ignoring it."""
    if os.environ.get("RENDER") and os.environ.get("CHKOBBA_TEST_HOOKS", "").strip() not in ("", "0"):
        raise SystemExit(
            "CHKOBBA_TEST_HOOKS is set in production. These test-only routes can rig the deal; "
            "remove CHKOBBA_TEST_HOOKS from the Render environment and deploy again.")


def parse(s: str) -> Card:
    return Card(_SUITS[s[-1]], Rank(_RANKS[s[:-1]]))


def rig_state(state, hands: dict[int, list[Card]], table: list[Card] | None) -> None:
    """Swap cards between hands, table and deck (see the module docstring)."""
    def zones():
        out = [("deck", state.deck)]
        out += [(f"hand{p}", pl.hand) for p, pl in enumerate(state.players)]
        out.append(("table", state.table_cards))
        return out

    def locate(card):
        for name, z in zones():
            if card in z:
                return z
        raise ValueError(f"{card} is not in a hand, the table or the deck")

    for seat, cards in hands.items():
        hand = state.players[seat].hand
        for i, card in enumerate(cards):
            if i < len(hand) and hand[i] == card:
                continue
            src = locate(card)
            j = src.index(card)
            if i < len(hand):
                src[j], hand[i] = hand[i], src[j]
            else:
                src.pop(j); hand.append(card)
    deck_size = len(state.deck)
    if table is not None:
        for card in table:
            if card not in state.table_cards:
                src = locate(card)
                if src is state.table_cards:
                    continue
                src.remove(card); state.table_cards.append(card)
        for card in [c for c in state.table_cards if c not in table]:
            state.table_cards.remove(card); state.deck.append(card)
    # Deals give 3 cards each from the deck: a deck of another size would
    # leave uneven hands at the end of the round. Park the surplus in a
    # captured pile (or take cards back from one) to keep the size.
    piles = [pl.captured_cards for pl in state.players]
    while len(state.deck) > deck_size:
        piles[-1].append(state.deck.pop())
    while len(state.deck) < deck_size and any(piles):
        state.deck.append(next(p for p in piles if p).pop())


def register(app, game_manager_cls, store_getter) -> None:
    @app.post("/__test/rig")
    def _test_rig():
        data = request.get_json(silent=True) or {}
        room_id = str(data.get("room_id") or "")
        store = store_getter()
        with store.room_lock(room_id):
            manager = game_manager_cls.load(room_id, store)
            if manager.state is None:
                return jsonify({"ok": False, "error": "no state"}), 400
            hands = {int(k): [parse(c) for c in v] for k, v in (data.get("hands") or {}).items()}
            table = [parse(c) for c in data["table"]] if "table" in data else None
            try:
                rig_state(manager.state, hands, table)
            except (ValueError, KeyError) as exc:
                return jsonify({"ok": False, "error": str(exc)}), 400
            if "current_player" in data:
                manager.state.current_player = int(data["current_player"])
            manager.table_slots = []
            manager._populate_table_slots_from_cards(list(manager.state.table_cards))
            manager.save()
        return jsonify({"ok": True})

    @app.post("/__test/end_match")
    def _test_end_match():
        """Screenshots of the results screen: end this solo room's match now
        ({room_id, my, opp, chk}), recorded as a real match end would be."""
        data = request.get_json(silent=True) or {}
        room_id = str(data.get("room_id") or "")
        store = store_getter()
        with store.room_lock(room_id):
            manager = game_manager_cls.load(room_id, store)
            if manager.state is None:
                return jsonify({"ok": False, "error": "no state"}), 400
            phase_cls = type(manager.phase)
            me, bot = manager.human_id, 1 - manager.human_id
            scores = [0, 0]
            scores[me], scores[bot] = int(data.get("my", 11)), int(data.get("opp", 7))
            manager.match_scores = scores
            manager.match_winner = me if scores[me] > scores[bot] else bot
            feats = [{"chk": 0, "haya": 0, "berm": 0}, {"chk": 0, "haya": 0, "berm": 0}]
            feats[me]["chk"] = int(data.get("chk", 0))
            manager.match_feats = feats
            manager.phase = phase_cls.MATCH_OVER
            manager._record_stats_match_over()
            manager.save()
        return jsonify({"ok": True})

    @app.post("/__test/account")
    def _test_account():
        """Screenshots of saved accounts without Google or Facebook: link a
        provider id to this guest ({"link": "google", "email": ...}) and/or
        offer its photo ({"offer_photo": "google"}), as after a real sign-in."""
        import secrets
        import time
        from flask import session
        from services import accounts
        gid = session.get("guest_id")
        if not gid:
            return jsonify({"ok": False, "error": "no guest"}), 400
        b = request.get_json(silent=True) or {}
        if b.get("link") in ("google", "facebook"):
            accounts.link(gid, b["link"], "test-" + secrets.token_hex(6), b.get("email"))
        if isinstance(b.get("prompts_shown"), list):          # home card moments already shown
            from services import account_prompts as AP
            AP._set(gid, {AP._K_SHOWN: ",".join(str(m) for m in b["prompts_shown"])})
        if b.get("offer_photo") in ("google", "facebook"):
            session["pending_photo"] = {"guest": gid, "provider": b["offer_photo"],
                                        "url": "https://lh3.googleusercontent.com/a/test", "exp": time.time() + 600}
        return jsonify({"ok": True})

    @app.post("/__test/finish_game")
    def _test_finish_game():
        """Record a finished game for this browser's guest, as the end of a
        match would (for the post-game name popup), without playing one.
        Optional JSON (screenshots of a returning player): mode, category,
        opponents, bots, my, opp, result, forfeit, left, chk, haya, ranked,
        opp_ids (the weekly leaderboard), days_ago (the game ended that many days ago),
        bot_level, friends, karta, dinari (the daily missions)."""
        import secrets
        from flask import request, session
        from services.stats import record_game
        gid = session.get("guest_id")
        if not gid:
            return jsonify({"ok": False, "error": "no guest"}), 400
        b = request.get_json(silent=True) or {}
        opps = b.get("opponents") or ["Sahbi"]
        key = "test:" + secrets.token_hex(4)
        record_game(gid, match_key=key, mode=b.get("mode", "solo"),
                    category=b.get("category", "bot"), opponents=opps,
                    opponent_bots=b.get("bots", [True] * len(opps)),
                    my_score=b.get("my", 11), opp_score=b.get("opp", 7), result=b.get("result", "W"),
                    forfeit_win=bool(b.get("forfeit")), abandoned=bool(b.get("left")),
                    feats={"chk": int(b.get("chk", 0)), "haya": int(b.get("haya", 0)),
                           "karta": int(b.get("karta", 0)), "dinari": int(b.get("dinari", 0))},
                    ranked=bool(b.get("ranked")), opp_ids=b.get("opp_ids"),
                    bot_level=b.get("bot_level"), friends=bool(b.get("friends")))
        if b.get("days_ago"):
            from datetime import timedelta
            from models.db import get_connection
            from services import weeks
            conn = get_connection()
            try:
                conn.execute("UPDATE player_matches SET ended_at = ? WHERE match_key = ? AND guest_id = ?",
                             (weeks.iso(weeks.now() - timedelta(days=float(b["days_ago"]))), key, gid))
                conn.commit()
            finally:
                conn.close()
        return jsonify({"ok": True})

    @app.post("/__test/daily_days")
    def _test_daily_days():
        """Screenshots: this guest claimed the daily reward on each of the
        *days* days before today (a streak in progress)."""
        from datetime import timedelta
        from flask import request, session
        from models.db import get_connection
        from services import daily, weeks
        gid = session.get("guest_id")
        n = int((request.get_json(silent=True) or {}).get("days", 0))
        today = weeks.local_day()
        conn = get_connection()
        try:
            for i in range(n, 0, -1):
                conn.execute("INSERT INTO daily_claims (guest_id, day, xp, claimed_at) VALUES (?, ?, ?, ?) "
                             "ON CONFLICT DO NOTHING", (gid, (today - timedelta(days=i)).isoformat(),
                                                        daily.XP[(n - i) % daily.CYCLE], weeks.iso(weeks.now())))
            conn.commit()
        finally:
            conn.close()
        return jsonify({"ok": True})

    @app.post("/__test/missions_week")
    def _test_missions_week():
        """Screenshots: *n* missions of this week (before today) already reached, for the weekly
        chest; "today": the ids of today's three missions."""
        from datetime import timedelta
        from flask import request, session
        from models.db import get_connection
        from services import missions, weeks
        gid = session.get("guest_id")
        body = request.get_json(silent=True) or {}
        n = int(body.get("n", 0))
        today, d = weeks.local_day(), weeks.monday(weeks.local_day())
        conn = get_connection()
        try:
            for slot, mid in enumerate(body.get("today") or []):            # today's three, chosen
                conn.execute("INSERT INTO daily_missions (guest_id, day, slot, mission) VALUES (?, ?, ?, ?) "
                             "ON CONFLICT (guest_id, day, slot) DO UPDATE SET mission = excluded.mission",
                             (gid, today.isoformat(), slot, mid))
            while n > 0 and d < today:
                for slot, mid in enumerate(missions.draw(gid, d)):
                    if n > 0:
                        conn.execute("INSERT INTO daily_missions (guest_id, day, slot, mission, done_at, seen_at, claimed_at, xp, closed) "
                                     "VALUES (?, ?, ?, ?, 'x', 'x', 'x', ?, 1) ON CONFLICT DO NOTHING",
                                     (gid, d.isoformat(), slot, mid, missions.POOL[mid][3]))
                        n -= 1
                d += timedelta(days=1)
            conn.commit()
        finally:
            conn.close()
        return jsonify({"ok": True})

    @app.post("/__test/drain")
    def _test_drain():
        """Chaos tests: what SIGTERM does (tell the pages, save, close, exit).
        {"exit": false} keeps the process alive (and still refusing moves)."""
        from flask import request
        from services import lifecycle
        from ui.app import socketio
        body = request.get_json(silent=True) or {}
        do_exit = bool(body.get("exit", True))
        socketio.start_background_task(lifecycle.drain, socketio, store_getter(),
                                       exit_process=do_exit, reason="test")
        return jsonify({"ok": True})
