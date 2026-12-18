"""Web, socket and 2v2 tests.

Run with the project venv:  venv/Scripts/python -m unittest tests.test_web -v
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent.parent))

_TMP = tempfile.mkdtemp(prefix="chkobba-test-")
os.environ["CHKOBBA_DB_PATH"] = str(Path(_TMP) / "test.db")
os.environ["SECRET_KEY"] = "test-secret"
os.environ.pop("REDIS_URL", None)

try:
    import ui.app as web
    import ui.sockets as sockets
except ImportError as exc:  # Flask is only installed in the venv
    raise unittest.SkipTest(f"web dependencies missing: {exc}")

from engine.game_state import create_initial_state, create_team_initial_state
from engine.pimc_bot import get_pimc_move

app = web.app
app.config["TESTING"] = True


class Player:
    """One browser: HTTP client, guest id and CSRF token."""

    def __init__(self):
        self.http = app.test_client()
        self.http.get("/lobby")
        with self.http.session_transaction() as s:
            s.setdefault("_csrf_token", "tok")
            self.csrf, self.guest_id = s["_csrf_token"], s["guest_id"]

    def post(self, url, **body):
        return self.http.post(url, json={"_csrf_token": self.csrf, **body})

    def socket(self):
        return web.socketio.test_client(app, flask_test_client=self.http)

    def current_guest(self):
        with self.http.session_transaction() as s:
            return s["guest_id"]


def events(sock):
    return [e["name"] for e in sock.get_received()]


class WebTestCase(unittest.TestCase):
    def setUp(self):
        # Background tasks (bot turns, animations, timers) are driven by hand.
        patcher = mock.patch.object(web.socketio, "start_background_task")
        self.tasks = patcher.start()
        self.addCleanup(patcher.stop)

    def room_1v1(self, starting_seat=0, cut=True):
        a, b = Player(), Player()
        room_id = a.post("/api/rooms/invite").get_json()["room_id"]
        self.assertEqual(b.post(f"/api/rooms/{room_id}/join").status_code, 200)
        manager = web.GameManager.create_mp(room_id, 11, app.game_store, starting_seat)
        if cut:
            manager.commit_opening_cut_choice(True, starting_seat)
        return a, b, room_id, manager

    def load(self, room_id):
        return web.GameManager.load(room_id, app.game_store)

    def play_out_round(self, manager):
        while not manager.state.is_round_over:
            manager._execute_human_move(
                manager.state.legal_moves()[0], seat=manager.state.current_player
            )


class SecurityTests(WebTestCase):
    def test_public_guest_id_cannot_restore_a_profile(self):
        victim, attacker = Player(), Player()
        for body in ({"guest_id": victim.guest_id}, {"token": victim.guest_id}):
            self.assertEqual(attacker.post("/api/identity/migrate", **body).status_code, 403)
        self.assertEqual(attacker.current_guest(), attacker.guest_id)

    def test_unsigned_cookie_is_ignored(self):
        victim = Player()
        client = app.test_client()
        client.set_cookie("chk_guest_id", victim.guest_id)
        client.set_cookie("chk_guest_token", victim.guest_id)
        client.set_cookie("chk_id", victim.guest_id)
        client.get("/lobby")
        with client.session_transaction() as s:
            self.assertNotEqual(s["guest_id"], victim.guest_id)

    def test_outsider_cannot_touch_a_room(self):
        a, _b, room_id, manager = self.room_1v1()
        outsider = Player()
        sock = outsider.socket()
        before = manager._build_game_data()["state"]
        card = web.card_to_data(manager.state.players[0].hand[0])
        for name, payload in (
            ("game_join", {}),
            ("room_chat", {"message": "hi"}),
            ("play_card", {"card": card}),
            ("request_resync", {}),
            ("request_next_round", {}),
            ("rematch_offer", {}),
            ("rematch_response", {"accepted": False}),
        ):
            sock.emit(name, {"room_id": room_id, **payload})
            self.assertNotIn("state_snapshot", events(sock), name)
        self.assertTrue(app.game_store.exists(room_id))
        self.assertEqual(self.load(room_id)._build_game_data()["state"], before)
        self.assertFalse(app.game_store.get(room_id).get("chat"))
        self.assertEqual(outsider.post(f"/api/rooms/{room_id}/cancel").status_code, 403)

    def test_cancel_requires_csrf(self):
        a = Player()
        room_id = a.post("/api/rooms/invite").get_json()["room_id"]
        self.assertEqual(a.http.post(f"/api/rooms/{room_id}/cancel", json={}).status_code, 403)
        self.assertEqual(a.post(f"/api/rooms/{room_id}/cancel").status_code, 200)

    def test_names(self):
        p = Player()
        self.assertEqual(p.post("/api/profile/name", name="<img src=x>").status_code, 400)
        self.assertEqual(p.post("/api/profile/name", name="shit").status_code, 400)
        for name in ("Hassan", "Yassine"):
            self.assertEqual(p.post("/api/profile/name", name=name).status_code, 200, name)

    def test_bad_numbers_do_not_crash(self):
        self.assertEqual(Player().post("/api/rooms/invite", target_score="x").status_code, 200)


class MultiplayerTests(WebTestCase):
    def finish_match(self, seat0=12, seat1=3):
        a, b, room_id, manager = self.room_1v1()
        manager.match_scores = [seat0, seat1]
        self.play_out_round(manager)
        self.assertEqual(manager.phase, web.GamePhase.MATCH_OVER)
        return a, b, room_id, manager

    def test_each_seat_sees_its_own_result(self):
        a, b, room_id, manager = self.finish_match(30, 0)
        v0, v1 = manager.view_data(0), manager.view_data(1)
        self.assertEqual(v0["match_scores"], v1["match_scores"][::-1])
        self.assertEqual(v0["final_points"], v1["final_points"][::-1])
        self.assertEqual((v0["match_winner"], v1["match_winner"]), (0, 1))
        self.assertEqual([r["you"] for r in v0["round_breakdown"]], [r["bot"] for r in v1["round_breakdown"]])
        self.assertEqual(v0["last_human_action"], v1["last_bot_action"])
        self.assertIn('id="res-hero" data-outcome="win"', a.http.get(f"/play/{room_id}").get_data(as_text=True))
        self.assertIn('id="res-hero" data-outcome="lose"', b.http.get(f"/play/{room_id}").get_data(as_text=True))

    def test_both_seats_get_the_final_sweep(self):
        for _ in range(10):
            *_rest, manager = self.room_1v1()
            self.play_out_round(manager)
            if manager.state.round_end_sweep:
                break
        v0, v1 = manager.view_data(0), manager.view_data(1)
        self.assertIsNotNone(v0["round_end_sweep"])
        self.assertNotEqual(v0["round_end_sweep"]["to_human_side"], v1["round_end_sweep"]["to_human_side"])

    def test_page_reload_after_round_keeps_board_and_next_round_works(self):
        a, _b, room_id, manager = self.room_1v1()
        self.play_out_round(manager)
        html = a.http.get(f"/play/{room_id}").get_data(as_text=True)
        self.assertIn("notebook-overlay", html)
        self.assertEqual(a.http.get(f"/play/{room_id}?next_round=1").status_code, 200)
        self.assertEqual(self.load(room_id).phase, web.GamePhase.ROUND_OVER, "waits for the other player")
        self.assertEqual(_b.http.get(f"/play/{room_id}?next_round=1").status_code, 200)
        self.assertEqual(self.load(room_id).phase, web.GamePhase.CUT_DECISION)

    def test_next_round_waits_for_both_players(self):
        a, b, room_id, manager = self.room_1v1()
        self.play_out_round(manager)
        sa, sb = a.socket(), b.socket()
        for sock in (sa, sb):
            sock.emit("game_join", {"room_id": room_id})
            sock.get_received()
        sa.emit("request_next_round", {"room_id": room_id})
        self.assertEqual(self.load(room_id).phase, web.GamePhase.ROUND_OVER)
        ready = [e["args"][0] for e in sb.get_received() if e["name"] == "round_ready"]
        self.assertEqual(ready, [{"ready": [0]}])
        view_b = self.load(room_id).view_data(viewer_seat=1)["round_wait"]
        self.assertEqual(view_b, {"me": False, "opp": True, "secs": web.NEXT_ROUND_WAIT_SECONDS})
        sa.emit("request_next_round", {"room_id": room_id})      # a second press changes nothing
        self.assertEqual(self.load(room_id).phase, web.GamePhase.ROUND_OVER)
        sb.emit("request_next_round", {"room_id": room_id})
        self.assertEqual(self.load(room_id).phase, web.GamePhase.CUT_DECISION)
        self.assertNotIn("round_wait", app.game_store.get(room_id))

    def test_next_round_starts_when_nobody_answers(self):
        _a, _b, room_id, manager = self.room_1v1()
        self.play_out_round(manager)
        blob = app.game_store.get(room_id)
        self.assertGreater(blob["round_wait"]["deadline"], web.time() + 10)
        blob["round_wait"]["deadline"] = web.time() - 1
        app.game_store.set(room_id, blob)
        with mock.patch.object(web.socketio, "sleep"):
            sockets._watch_round_wait(room_id, app.game_store)
        self.assertEqual(self.load(room_id).phase, web.GamePhase.CUT_DECISION)

    def test_seat_taken_by_a_bot_counts_as_ready(self):
        a, _b, room_id, manager = self.room_1v1()
        self.play_out_round(manager)
        manager = self.load(room_id)
        manager.bot_replacement_seat = 1
        manager.save()
        sa = a.socket()
        sa.emit("game_join", {"room_id": room_id})
        sa.emit("request_next_round", {"room_id": room_id})
        self.assertNotEqual(self.load(room_id).phase, web.GamePhase.ROUND_OVER)

    def test_openers_alternate_from_round_one(self):
        for first in (0, 1):
            *_rest, manager = self.room_1v1(starting_seat=first)
            openers = [first]
            for n in (1, 2):
                manager.round_history = [(1, 0)] * n
                manager.next_round()
                openers.append(manager.state.current_player)
            self.assertEqual(openers, [first, 1 - first, first])

    def test_tie_at_target_plays_another_round(self):
        *_rest, manager = self.room_1v1()
        manager.match_scores = [20, 20]
        with mock.patch.object(type(manager.state), "round_points", return_value=[1, 1]):
            manager._finish_round()
        self.assertEqual(manager.phase, web.GamePhase.ROUND_OVER)

    def test_rematch_reaches_both_players(self):
        a, b, room_id, _manager = self.finish_match(30, 0)
        sa, sb = a.socket(), b.socket()
        for sock in (sa, sb):
            sock.emit("game_join", {"room_id": room_id})
            self.assertNotIn("state_snapshot", events(sock))
        sa.emit("rematch_offer", {"room_id": room_id})
        offer = [e for e in sb.get_received() if e["name"] == "rematch_offered"]
        new_id = offer[0]["args"][0]["new_room_id"]
        sa.get_received()
        sa.emit("rematch_response", {"room_id": new_id, "accepted": True})
        self.assertNotIn("rematch_accepted", events(sb), "offerer cannot accept for the opponent")
        sa.get_received()
        sb.emit("rematch_response", {"room_id": new_id, "accepted": True})
        self.assertIn("rematch_accepted", events(sa))
        self.assertIn("rematch_accepted", events(sb))
        seats = {p["guest_id"]: p["seat"] for p in app.game_store.get(new_id)["players"]}
        self.assertEqual(seats, {a.guest_id: 1, b.guest_id: 0})

    def test_two_rematch_offers_accept_each_other(self):
        a, b, room_id, _manager = self.finish_match(30, 0)
        sa, sb = a.socket(), b.socket()
        for sock in (sa, sb):
            sock.emit("game_join", {"room_id": room_id})
        sa.emit("rematch_offer", {"room_id": room_id})
        sb.emit("rematch_offer", {"room_id": room_id})
        self.assertIn("rematch_accepted", events(sa))


class ReplacementTests(WebTestCase):
    def replaced_game(self, seat=0):
        a, b, room_id, manager = self.room_1v1()
        manager.replace_with_bot(seat)
        gone, stays = (a, b) if seat == 0 else (b, a)
        return gone, stays, room_id, self.load(room_id)

    def test_remaining_player_keeps_their_own_seat(self):
        for seat in (0, 1):
            _gone, stays, room_id, manager = self.replaced_game(seat)
            mine = [web.card_to_str(c) for c in manager.state.players[1 - seat].hand]
            self.assertEqual(manager.view_data()["human_hand"], mine)
            sock = stays.socket()
            sock.emit("game_join", {"room_id": room_id})
            snapshot = [e for e in sock.get_received() if e["name"] == "state_snapshot"][0]["args"][0]
            self.assertEqual((snapshot["my_seat"], snapshot["human_hand"]), (1 - seat, mine))
            self.assertEqual(stays.http.get(f"/play/{room_id}").status_code, 200)

    def test_replaced_player_and_strangers_are_shut_out(self):
        gone, _stays, room_id, _manager = self.replaced_game()
        sock = gone.socket()
        sock.emit("game_join", {"room_id": room_id})
        self.assertEqual(events(sock), ["you_were_replaced"])
        self.assertIn("You were replaced", gone.http.get(f"/play/{room_id}").get_data(as_text=True))
        stranger = Player().socket()
        stranger.emit("game_join", {"room_id": room_id})
        self.assertNotIn("state_snapshot", events(stranger))

    def test_whole_match_finishes_and_is_recorded_for_the_remaining_player(self):
        _gone, stays, room_id, manager = self.replaced_game()
        for _ in range(2000):
            if manager.phase == web.GamePhase.MATCH_OVER:
                break
            if manager.phase == web.GamePhase.ROUND_OVER:
                manager.next_round()
            elif manager.phase == web.GamePhase.CUT_DECISION:
                manager.commit_opening_cut_choice(True, manager.state.current_player)
            elif manager.state.current_player == manager.bot_id:
                manager.phase = web.GamePhase.BOT_MOVING
                with mock.patch.object(web, "_choose_bot_move", lambda s, d: s.legal_moves()[0]):
                    self.assertTrue(manager.compute_bot_move())
                manager.commit_bot_move()
            else:
                manager._execute_human_move(manager.state.legal_moves()[0], seat=manager.human_id)
        self.assertEqual(manager.phase, web.GamePhase.MATCH_OVER)
        from models.db import get_user_matches
        record = get_user_matches(stays.guest_id)[0]
        self.assertEqual({p["seat"]: p["guest_id"] for p in record["players"]}, {0: "bot", 1: stays.guest_id})
        self.assertEqual(record["scores"], manager.match_scores)


class StatsTests(WebTestCase):
    """Player stats are written by the server when a game ends, once."""

    def stats(self, player):
        from services.stats import summary
        return summary(player.guest_id)

    def finish_1v1(self, seat0=12, seat1=3):
        a, b, room_id, manager = self.room_1v1()
        manager.match_scores = [seat0, seat1]
        self.play_out_round(manager)
        self.assertEqual(manager.phase, web.GamePhase.MATCH_OVER)
        return a, b, room_id, manager

    def test_online_match_counts_for_both_players_in_the_online_category(self):
        a, b, _room, manager = self.finish_1v1()
        winner, loser = (a, b) if manager.match_winner == 0 else (b, a)
        w, lo = self.stats(winner), self.stats(loser)
        self.assertEqual((w["online"]["wins"], w["online"]["games"], w["online"]["current_streak"]), (1, 1, 1))
        self.assertEqual((lo["online"]["losses"], lo["online"]["win_rate"]), (1, 0))
        self.assertEqual((w["bot"]["games"], lo["bot"]["games"]), (0, 0))
        game = w["recent"][0]
        self.assertEqual((game["mode"], game["result"]), ("1v1", "W"))
        self.assertIsNotNone(game["duration_s"])
        self.assertNotIn(game["opponents"], ("", "?"))

    def test_the_same_match_is_never_counted_twice(self):
        a, _b, _room, manager = self.finish_1v1()
        manager._record_stats_match_over()
        manager._record_stats_match_over()
        self.assertEqual(self.stats(a)["online"]["games"], 1)

    def test_online_player_who_leaves_loses_and_the_other_wins(self):
        a, b, room_id, manager = self.room_1v1()
        blob = app.game_store.get(room_id)
        blob["status"] = "active"
        blob["disconnect"] = {"guest_id": a.guest_id, "seat": 0}
        app.game_store.set(room_id, blob)
        sockets._disconnect_tasks[room_id] = a.guest_id
        with mock.patch.object(sockets.socketio, "sleep"):
            sockets._reconnect_timeout(room_id, 0, a.guest_id, app.game_store)
        gone, stays = self.stats(a), self.stats(b)
        self.assertEqual((gone["online"]["losses"], gone["recent"][0]["abandoned"]), (1, True))
        self.assertEqual((stays["online"]["wins"], stays["recent"][0]["forfeit"]), (1, True))
        # The rest of the game is against the bot and is not counted again.
        manager = self.load(room_id)
        self.assertEqual(manager.bot_replacement_seat, 0)
        manager.match_scores = [3, 12]
        manager.match_winner = 1
        manager._record_stats_match_over()
        self.assertEqual(self.stats(b)["games"], 1)

    def _solo_after_a_round(self, p):
        """A solo game whose first round is over (the score is no longer 0-0)."""
        p.http.post("/start", data={"_csrf_token": p.csrf, "target_score": 11})
        with p.http.session_transaction() as s:
            room_id = s["solo_room_id"]
        manager = self.load(room_id)
        manager.match_scores[manager.bot_id] = 3
        manager.save()

    def test_leaving_a_solo_game_is_a_loss_against_bots(self):
        p = Player()
        self._solo_after_a_round(p)
        p.post("/api/solo/leave")
        st = self.stats(p)
        self.assertEqual((st["bot"]["losses"], st["online"]["games"]), (1, 0))
        self.assertTrue(st["recent"][0]["abandoned"])
        self.assertFalse(st["recent"][0]["uncounted"])
        self.assertEqual(st["recent"][0]["mode"], "solo")

    def test_leaving_before_the_first_round_ends_is_abandoned_not_lost(self):
        p = Player()
        p.http.post("/start", data={"_csrf_token": p.csrf, "target_score": 11})
        p.post("/api/solo/leave")
        st = self.stats(p)
        self.assertEqual((st["games"], st["bot"]["losses"], st["current_streak"]), (0, 0, 0))
        self.assertEqual(st["recent"], [])                     # not listed: nothing was played
        from services import stats as _stats
        self.assertTrue(_stats.history(p.guest_id, include_hidden=True)[0]["uncounted"])   # the row is kept

    def test_starting_over_abandons_the_game_in_progress(self):
        p = Player()
        self._solo_after_a_round(p)
        p.http.post("/start", data={"_csrf_token": p.csrf, "target_score": 21})
        self.assertEqual(self.stats(p)["bot"]["losses"], 1)

    def test_leaving_the_home_page_without_a_game_records_nothing(self):
        p = Player()
        p.post("/api/solo/leave")
        self.assertEqual(self.stats(p)["games"], 0)

    def test_finished_solo_match_is_recorded(self):
        p = Player()
        p.http.post("/start", data={"_csrf_token": p.csrf, "target_score": 11})
        with p.http.session_transaction() as s:
            room_id = s["solo_room_id"]
        manager = self.load(room_id)
        manager.match_winner = manager.human_id
        manager.match_scores[manager.human_id] = 11
        manager._record_stats_match_over()
        st = self.stats(p)
        self.assertEqual((st["bot"]["wins"], st["recent"][0]["mode"]), (1, "solo"))

    def test_quitting_2v2_is_a_loss_and_finishing_is_recorded(self):
        p = Player()
        p.http.post("/team/start", data={"_csrf_token": p.csrf, "target_score": 11})
        with p.http.session_transaction() as s:
            game = web.TeamGame.load(s["team_room_id"])
        game.match_scores = [1, 2]                              # a round was played
        game.save()
        p.http.post("/team/restart", data={"_csrf_token": p.csrf})
        self.assertEqual(self.stats(p)["bot"]["losses"], 1)
        p.http.post("/team/start", data={"_csrf_token": p.csrf, "target_score": 11})
        with p.http.session_transaction() as s:
            game = web.TeamGame.load(s["team_room_id"])
        game.match_scores = [11, 2]
        game.match_winner = 0
        game.record_stats("W")
        game.record_stats("W")
        st = self.stats(p)
        self.assertEqual((st["bot"]["wins"], st["bot"]["games"], st["recent"][0]["mode"]), (1, 2, "2v2"))

    def test_profile_page_and_history_redirect(self):
        a, _b, _room, _manager = self.finish_1v1()
        page = a.http.get("/profile").get_data(as_text=True)
        self.assertIn("Last games", page)
        self.assertIn("Online 1v1", page)
        self.assertIn('id="history-all" href="/history"', page)
        full = a.http.get("/history").get_data(as_text=True)
        self.assertIn("Match history", full)
        self.assertIn("Online 1v1", full)
        self.assertIn("No games here yet", a.http.get("/history?filter=bot").get_data(as_text=True))
        r = a.http.get("/profile?filter=bot")                       # an older link
        self.assertEqual((r.status_code, r.headers["Location"]), (302, "/history?filter=bot"))
        self.assertEqual(a.http.get("/").status_code, 200)


class TurnClockTests(WebTestCase):
    def setUp(self):
        super().setUp()
        sockets._turn_watchers.clear()

    def expire(self, room_id):
        """Let the running turn's time run out, as the watcher task would see it."""
        blob = app.game_store.get(room_id)
        blob["turn"]["deadline"] = 0
        app.game_store.set(room_id, blob)
        with app.app_context():
            sockets._expire_turn(room_id, app.game_store, blob["turn"]["key"])

    def turn(self, room_id):
        return app.game_store.get(room_id).get("turn")

    def test_saving_again_gives_no_extra_time(self):
        _a, _b, room_id, manager = self.room_1v1()
        first = self.turn(room_id)
        manager.save()
        self.assertEqual(self.turn(room_id), first)
        self.assertTrue(manager.view_data(viewer_seat=0)["turn"]["mine"])
        self.assertFalse(manager.view_data(viewer_seat=1)["turn"]["mine"])

    def test_idle_player_gets_cut_and_card_played_for_them(self):
        _a, _b, room_id, _manager = self.room_1v1(cut=False)
        self.expire(room_id)
        manager = self.load(room_id)
        self.assertEqual(manager.phase, web.GamePhase.PLAYING_HUMAN)
        held = len(manager.state.players[0].hand)
        self.expire(room_id)
        manager = self.load(room_id)
        self.assertEqual(len(manager.state.players[0].hand), held - 1)
        self.assertEqual(self.turn(room_id)["seat"], 1)

    def test_move_made_in_time_is_left_alone(self):
        _a, _b, room_id, _manager = self.room_1v1()
        with app.app_context():
            sockets._expire_turn(room_id, app.game_store, self.turn(room_id)["key"])
        self.assertEqual(len(self.load(room_id).state.move_history), 0)

    def test_clock_stops_while_a_player_is_away(self):
        _a, _b, room_id, manager = self.room_1v1()
        blob = app.game_store.get(room_id)
        blob["disconnect"] = {"seat": 1, "guest_id": "x", "deadline": ""}
        app.game_store.set(room_id, blob)
        manager.save()
        self.assertIsNone(self.turn(room_id))

    def test_timeout_plays_the_lowest_value_card(self):
        _a, _b, room_id, manager = self.room_1v1()
        hand = manager.state.players[0].hand
        lowest = min(c.value for c in hand)
        self.expire(room_id)
        played = self.load(room_id).state.move_history[-1].played_card
        self.assertEqual(played.value, lowest)

    def test_timeout_move_still_captures_when_it_must(self):
        from engine.game_state import Card, Suit, Rank
        state = create_initial_state()
        state.current_player = 0
        state.players[0].hand = [Card(Suit.DENARI, Rank.KING), Card(Suit.SWORDS, Rank.ACE)]
        state.table_cards = [Card(Suit.CUPS, Rank.ACE)]
        move = web.timeout_move(state)
        self.assertEqual(move.played_card.rank, Rank.ACE)
        self.assertEqual(len(move.captured_cards), 1)

    def test_clock_is_twelve_seconds(self):
        self.assertEqual(web.TURN_SECONDS, 12)
        _a, _b, _room_id, manager = self.room_1v1()
        self.assertEqual(manager.view_data(viewer_seat=0)["turn"]["total"], 12)

    def test_solo_has_no_clock(self):
        player = Player()
        room_id = player.post("/api/rooms/create-bot").get_json()["room_id"]
        manager = web.GameManager.create(room_id, 11, app.game_store)
        self.assertNotIn("turn", app.game_store.get(room_id))
        self.assertIsNone(manager.view_data()["turn"])


class QuickChatTests(WebTestCase):
    def setUp(self):
        super().setUp()
        sockets._quick_chat_sent.clear()

    def table(self):
        a, b, room_id, _manager = self.room_1v1()
        socks = [a.socket(), b.socket()]
        for sock in socks:
            sock.emit("game_join", {"room_id": room_id})
            sock.get_received()
        return room_id, socks

    def reactions(self, sock):
        return [e["args"][0] for e in sock.get_received() if e["name"] == "quick_chat"]

    def test_preset_reaches_both_players(self):
        room_id, (first, second) = self.table()
        first.emit("quick_chat", {"room_id": room_id, "id": "mabrouk"})
        expected = [{"seat": 0, "id": "mabrouk"}]
        self.assertEqual(self.reactions(first), expected)
        self.assertEqual(self.reactions(second), expected)

    def test_free_text_and_spam_are_dropped(self):
        room_id, (first, second) = self.table()
        first.emit("quick_chat", {"room_id": room_id, "id": "<b>anything</b>"})
        self.assertEqual(self.reactions(second), [])
        first.emit("quick_chat", {"room_id": room_id, "id": "clap"})
        first.emit("quick_chat", {"room_id": room_id, "id": "clap"})
        self.assertEqual(len(self.reactions(second)), 1)

    def test_outsider_cannot_send(self):
        room_id, (_first, second) = self.table()
        Player().socket().emit("quick_chat", {"room_id": room_id, "id": "clap"})
        self.assertEqual(self.reactions(second), [])


class OnlineRobustnessTests(WebTestCase):
    """Part 6 audit: repeated, late and malformed actions; two tabs."""

    def setUp(self):
        super().setUp()
        sockets._turn_watchers.clear()

    def table(self):
        a, b, room_id, _manager = self.room_1v1()
        socks = [a.socket(), b.socket()]
        for sock in socks:
            sock.emit("game_join", {"room_id": room_id})
            sock.get_received()
        return a, b, room_id, socks

    def move_payload(self, room_id, with_key=True):
        manager = self.load(room_id)
        move = manager.state.legal_moves()[0]
        data = {
            "room_id": room_id,
            "card": web.card_to_data(move.played_card),
            "captures": [web.card_to_data(c) for c in move.captured_cards],
        }
        if with_key:
            data["turn_key"] = app.game_store.get(room_id)["turn"]["key"]
        return data

    def moves(self, room_id):
        return len(self.load(room_id).state.move_history)

    def test_turn_view_carries_the_turn_key(self):
        _a, _b, room_id, manager = self.room_1v1()
        self.assertEqual(manager.view_data(viewer_seat=0)["turn"]["key"],
                         app.game_store.get(room_id)["turn"]["key"])

    def test_turn_view_carries_the_absolute_deadline(self):
        _a, _b, room_id, manager = self.room_1v1()
        deadline = app.game_store.get(room_id)["turn"]["deadline"]
        for seat in (0, 1):
            self.assertEqual(manager.view_data(viewer_seat=seat)["turn"]["deadline_ms"], int(round(deadline * 1000)))

    def test_repeated_play_is_applied_once_with_a_plain_error(self):
        _a, _b, room_id, (sa, _sb) = self.table()
        play = self.move_payload(room_id, with_key=False)
        sa.emit("play_card", play)
        sa.get_received()
        sa.emit("play_card", play)
        received = sa.get_received()
        self.assertEqual(self.moves(room_id), 1)
        errors = [e["args"][0]["code"] for e in received if e["name"] == "error"]
        self.assertIn("state_snapshot", [e["name"] for e in received])
        self.assertEqual(set(errors), {"move_not_possible"}, errors)   # a code, never internals

    def test_late_move_from_an_earlier_turn_is_ignored(self):
        _a, _b, room_id, (sa, sb) = self.table()
        first = self.move_payload(room_id)
        sa.emit("play_card", first)
        sb.emit("play_card", self.move_payload(room_id))
        self.assertEqual(self.moves(room_id), 2)
        # Seat 0 is up again; a delayed copy of its last move, tagged with the
        # old turn, must not be played as this turn's move.
        late = self.move_payload(room_id, with_key=False)
        late["turn_key"] = first["turn_key"]
        sa.get_received()
        sa.emit("play_card", late)
        self.assertEqual(self.moves(room_id), 2)
        self.assertIn("state_snapshot", events(sa))
        sa.emit("play_card", self.move_payload(room_id))
        self.assertEqual(self.moves(room_id), 3)

    def test_resent_action_is_ignored_without_an_error(self):
        _a, _b, room_id, (sa, _sb) = self.table()
        play = self.move_payload(room_id)
        play["action_id"] = "abc123"
        sa.emit("play_card", play)
        sa.get_received()
        sa.emit("play_card", play)          # the same action again (a network retry)
        self.assertEqual(self.moves(room_id), 1)
        self.assertEqual(events(sa), [])

    def test_both_seats_get_one_seq_per_update(self):
        _a, _b, room_id, (sa, sb) = self.table()
        manager = self.load(room_id)
        sockets._emit_private_snapshots(
            room_id, {s: manager.view_data(viewer_seat=s) for s in (0, 1)})
        seqs = [[e["args"][0]["seq"] for e in sock.get_received() if e["name"] == "state_snapshot"]
                for sock in (sa, sb)]
        self.assertEqual(len(seqs[0]), 1)
        self.assertEqual(seqs[0], seqs[1])

    def test_pages_learn_who_cut_and_what_they_chose(self):
        for keep in (True, False):
            _a, _b, room_id, manager = self.room_1v1(starting_seat=1, cut=False)
            manager.commit_opening_cut_choice(keep, 1)
            manager = self.load(room_id)
            cutter, other = manager.view_data(viewer_seat=1), manager.view_data(viewer_seat=0)
            self.assertEqual((cutter["opening_deal"]["cutter_is_me"], other["opening_deal"]["cutter_is_me"]), (True, False))
            self.assertEqual(cutter["opening_deal"]["keep"], keep)
            card = cutter["opening_deal"]["cut_card"]
            where = cutter["human_hand"] if keep else [s["card"] for s in cutter["table_slots"] if s and s.get("card")]
            self.assertIn(card, where)

    def test_turn_clock_waits_for_a_celebration(self):
        from engine.game_state import Card, Move, Rank, Suit
        _a, _b, _room_id, manager = self.room_1v1()
        st = manager.state
        # Right after the opening deal the clock waits for the deal to finish.
        self.assertEqual(manager._celebration_pause(), web.OPENING_DEAL_PAUSE_SECONDS)
        seven = Card(Suit.DENARI, Rank.SEVEN)
        st.move_history.append(Move(Card(Suit.CUPS, Rank.SEVEN), (seven,)))
        if not st.table_cards:
            st.table_cards.append(Card(Suit.CLUBS, Rank.ACE))
        # Fresh hands after a move: a mid-round deal, plus the 7aya.
        self.assertEqual(manager._celebration_pause(), web.HAND_DEAL_PAUSE_SECONDS + web.HAYA_PAUSE_SECONDS)
        st.players[0].hand.pop()                      # mid-hand: no deal
        self.assertEqual(manager._celebration_pause(), web.HAYA_PAUSE_SECONDS)
        st.table_cards.clear()
        self.assertEqual(manager._celebration_pause(), web.CHKOBBA_PAUSE_SECONDS)
        turn = manager._turn_record(None)
        left = turn["deadline"] - web.time()
        self.assertGreater(left, web.TURN_SECONDS + web.TURN_GRACE_SECONDS + 1.5)

    def test_malformed_payloads_change_nothing(self):
        _a, _b, room_id, (sa, _sb) = self.table()
        before = self.load(room_id)._build_game_data()["state"]
        card = self.move_payload(room_id)["card"]
        for payload in ("x", None, 5, ["a"], {"room_id": ["x"]}, {"room_id": {"a": 1}},
                        {"room_id": room_id, "card": "zz"},
                        {"room_id": room_id, "card": card, "captures": "abc"},
                        {"room_id": room_id, "card": card, "captures": {"a": 1}},
                        {"room_id": room_id, "card": card, "captures": [{"suit": "?", "rank": 99}]}):
            for name in ("play_card", "cut_choice", "game_join", "request_resync", "room_chat", "quick_chat"):
                sa.emit(name, payload)
        self.assertEqual(self.load(room_id)._build_game_data()["state"], before)

    def test_newer_tab_takes_over_and_older_tab_cannot_play(self):
        a, _b, room_id, (old_tab, other) = self.table()
        new_tab = a.socket()
        new_tab.emit("game_join", {"room_id": room_id})
        self.assertIn("session_moved", events(old_tab))
        old_tab.emit("play_card", self.move_payload(room_id))
        self.assertEqual(self.moves(room_id), 0)
        self.assertIn("session_moved", events(old_tab))
        # Closing the old tab does not pause the game for the opponent.
        other.get_received()
        old_tab.disconnect()
        self.assertNotIn("player_disconnected", events(other))
        self.assertIsNone(app.game_store.get(room_id).get("disconnect"))
        new_tab.emit("play_card", self.move_payload(room_id))
        self.assertEqual(self.moves(room_id), 1)

    def test_older_tab_can_take_the_game_back(self):
        a, _b, room_id, (old_tab, _other) = self.table()
        new_tab = a.socket()
        new_tab.emit("game_join", {"room_id": room_id})
        old_tab.emit("game_join", {"room_id": room_id})      # "Play here"
        self.assertIn("session_moved", events(new_tab))
        old_tab.emit("play_card", self.move_payload(room_id))
        self.assertEqual(self.moves(room_id), 1)

    def test_closing_the_only_tab_starts_the_reconnect_window(self):
        _a, _b, room_id, (sa, sb) = self.table()
        sa.disconnect()
        self.assertIn("player_disconnected", events(sb))
        self.assertEqual(app.game_store.get(room_id)["disconnect"]["seat"], 0)
        self.assertIsNone(app.game_store.get(room_id).get("turn"))


class BotPipelineTests(WebTestCase):
    def test_bot_turn_requested_while_the_last_one_finishes_is_not_lost(self):
        """A quick player can move while the bot's previous move is still being
        animated; that request used to be dropped and the game froze."""
        calls = []

        def impl(room_id, store):
            calls.append(room_id)
            if len(calls) == 1:                      # the human plays mid-run
                sockets.solo_bot_pipeline(room_id, store)

        with mock.patch.object(sockets, "_solo_bot_pipeline_impl", side_effect=impl):
            sockets.solo_bot_pipeline("room-x", app.game_store)
        self.assertEqual(calls, ["room-x", "room-x"])
        self.assertNotIn("room-x", sockets._active_bot_pipelines)

    def test_one_run_when_nothing_else_asks(self):
        with mock.patch.object(sockets, "_solo_bot_pipeline_impl") as impl:
            sockets.solo_bot_pipeline("room-y", app.game_store)
        self.assertEqual(impl.call_count, 1)


class SoloAndTeamTests(WebTestCase):
    def test_solo_http_round(self):
        p = Player()
        form = {"_csrf_token": p.csrf, "target_score": 11}
        self.assertEqual(p.http.post("/start", data=form).status_code, 302)
        with p.http.session_transaction() as s:
            room_id = s["solo_room_id"]
        p.http.post("/api/cut_choice", data={"_csrf_token": p.csrf, "keep": "true"})
        manager = self.load(room_id)
        hand, table = web._move_to_indices(manager.state, manager.state.legal_moves()[0], 0)
        r = p.http.post("/api/play", data={
            "_csrf_token": p.csrf, "hand_index": hand, "table_indices": ",".join(map(str, table)),
        })
        self.assertTrue(r.get_json()["bot_computing"])
        manager = self.load(room_id)
        manager.compute_bot_move()
        manager.save()
        r = p.http.post("/api/bot_move", data={"_csrf_token": p.csrf})
        self.assertTrue(r.get_json()["human_is_current"])
        self.assertEqual(p.http.get("/").status_code, 200)

    def test_team_round(self):
        p = Player()
        p.http.post("/team/start", data={"_csrf_token": p.csrf, "target_score": 11, "bot_difficulty": "easy"})
        with p.http.session_transaction() as s:
            room_id = s["team_room_id"]
        for _ in range(20):
            game = web.TeamGame.load(room_id)
            if game.round_over:
                break
            hand, table = web._move_to_indices(game.state, game.state.legal_moves()[0], 0)
            r = p.http.post("/api/team/play", data={
                "_csrf_token": p.csrf, "hand_index": hand, "table_indices": str(table),
            })
            self.assertEqual(r.status_code, 200, r.get_json())
        self.assertTrue(web.TeamGame.load(room_id).round_over)

    def test_home_has_three_play_cards_and_their_forms(self):
        p = Player()
        html = p.http.get("/").get_data(as_text=True)
        for card in ('data-card="online"', 'data-card="friends"', 'data-card="practice"'):
            self.assertIn(card, html)
        self.assertLess(html.index('data-card="online"'), html.index('data-card="friends"'))
        self.assertNotIn("mode-grid", html)
        self.assertNotIn("play-options", html)               # no global Options link
        self.assertNotIn("Practise", html)
        # 2v2 is live on all three cards: no "Soon" badge, nothing disabled.
        self.assertEqual(html.count('data-size="2v2" aria-pressed="false">'), 4)   # + the one under Play (phones)
        self.assertNotIn("soon-badge", html)
        self.assertEqual(html.count('class="play-card-icon-btn play-gear"'), 2)   # friends, practice
        self.assertIn("A real opponent, live.", html)
        self.assertNotIn("0W 0L", html)                      # top bar: avatar and level only
        # Practice posts these forms; both carry the CSRF token and the fields the routes read.
        self.assertIn('id="solo-form"', html)
        self.assertIn('id="team-form"', html)
        self.assertEqual(html.count('name="_csrf_token" value="%s"' % p.csrf), 2)
        r = p.http.post("/start", data={"_csrf_token": p.csrf, "target_score": "21",
                                        "opening_mode": "human", "bot_difficulty": "hard"})
        self.assertEqual(r.status_code, 302)
        r = p.http.post("/team/start", data={"_csrf_token": p.csrf, "target_score": "21",
                                             "bot_difficulty": "hard"})
        self.assertEqual(r.status_code, 302)

    def test_bots_are_labelled_in_practice_games(self):
        p = Player()
        p.http.post("/start", data={"_csrf_token": p.csrf, "target_score": 11})
        self.assertIn('class="bot-tag"', p.http.get("/").get_data(as_text=True))
        p.http.post("/team/start", data={"_csrf_token": p.csrf, "target_score": 11})
        self.assertEqual(p.http.get("/team").get_data(as_text=True).count('class="bot-tag"'), 3)

    def test_search_bot_plays_legal_rounds(self):
        for state in (create_initial_state(3), create_team_initial_state(3)):
            while not state.is_round_over:
                state.apply_move(get_pimc_move(state, difficulty="easy", seed=1))
            captured = sum(len(pl.captured_cards) for pl in state.players)
            self.assertEqual(captured + len(state.table_cards), 40)


if __name__ == "__main__":
    unittest.main()
