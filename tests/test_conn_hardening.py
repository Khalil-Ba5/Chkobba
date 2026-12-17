"""Connection hardening, part 3 (REPORT.md "Connection hardening"):

- room versions: a stale copy (another instance's, during a deploy) never
  overwrites newer state; the newer copy is loaded instead;
- write-behind: a move never waits for the database; saves are retried in
  order; a restart finds the last saved state;
- identity lookups keep working while the database is down (cache);
- graceful stop (SIGTERM): no move taken, pages told, rooms saved;
- matchmaking and waiting tables survive a restart;
- the reconnect window (30 s random, 90 s friends) and the forfeit rule;
- the lobby list pushed over the socket; every move answered.
"""
from __future__ import annotations

import json
import time
import unittest
from unittest import mock

from tests.test_web import Player, WebTestCase, app, web  # noqa: F401  (sets up the test DB)
import ui.sockets as sockets
from models import identity
from models.db import get_connection
from services import game_restore, lifecycle, reconnect
from services.game_store import PersistentGameStore
from services.matchmaking import MatchmakingQueue


def _row(room_id: str):
    conn = get_connection()
    try:
        r = conn.execute("SELECT blob, version FROM game_rooms WHERE room_id = ?", (room_id,)).fetchone()
        return (json.loads(r[0]), int(r[1])) if r else None
    finally:
        conn.close()


def _rid() -> str:
    import secrets
    return "t" + secrets.token_hex(8)


class VersionTests(unittest.TestCase):
    """Two instances on one database (old and new, during a deploy)."""

    def test_a_stale_copy_never_overwrites_newer_state(self):
        rid = _rid()
        old, new = PersistentGameStore(write_behind=False), PersistentGameStore(write_behind=False)
        old.set(rid, {"n": 1})
        self.assertEqual(new.get(rid)["n"], 1)            # the new instance loads it lazily
        old.set(rid, {"n": 2})                             # the old one moves on (version 2)
        told = []
        new.on_stale = told.append
        new.set(rid, {"n": "stale"})                       # the new one's copy is behind: refused
        self.assertEqual(_row(rid), ({"n": 2}, 2))
        self.assertEqual(new.stale_refused, 1)
        self.assertEqual(told, [rid])
        self.assertEqual(new.get(rid)["n"], 2, "the newer copy is loaded at the next read")
        new.set(rid, {"n": 3})                             # and from there on it saves normally
        self.assertEqual(_row(rid), ({"n": 3}, 3))

    def test_a_stale_delete_keeps_the_newer_row(self):
        rid = _rid()
        old, new = PersistentGameStore(write_behind=False), PersistentGameStore(write_behind=False)
        old.set(rid, {"n": 1})
        new.get(rid)
        old.set(rid, {"n": 2})
        old.set(rid, {"n": 3})
        new.delete(rid)                                    # version 2 < 3: not deleted
        self.assertEqual(_row(rid)[0], {"n": 3})

    def test_refresh_takes_a_newer_copy_only(self):
        rid = _rid()
        a, b = PersistentGameStore(write_behind=False), PersistentGameStore(write_behind=False)
        a.set(rid, {"n": 1})
        b.get(rid)
        self.assertEqual(b.refresh(rid)["n"], 1)
        a.set(rid, {"n": 2})
        self.assertEqual(b.refresh(rid)["n"], 2)
        self.assertTrue(game_restore.is_restored(b.get(rid)), "loaded: its clocks get the downtime")

    def test_lazy_loading_after_a_restart(self):
        rid = _rid()
        PersistentGameStore(write_behind=False).set(rid, {"mode": "1v1", "status": "active", "players": []})
        fresh = PersistentGameStore(write_behind=False)
        self.assertGreaterEqual(fresh.restore(), 1)
        self.assertNotIn(rid, fresh._store, "nothing is loaded at start")
        self.assertIn(rid, fresh.list_active())
        self.assertEqual(fresh.get(rid)["status"], "active")


class WriteBehindTests(unittest.TestCase):
    def test_set_returns_at_once_and_saves_in_the_background(self):
        rid = _rid()
        s = PersistentGameStore(write_behind=True)
        for n in range(5):
            s.set(rid, {"n": n})
        self.assertTrue(s.flush(10))
        self.assertEqual(_row(rid), ({"n": 4}, 5))
        self.assertEqual(s.pending(), 0)

    def test_a_slow_database_does_not_slow_a_move(self):
        rid = _rid()
        s = PersistentGameStore(write_behind=True)
        real = __import__("models.db", fromlist=["get_connection"]).get_connection

        def slow():
            time.sleep(0.5)
            return real()
        with mock.patch("models.db.get_connection", slow):
            t0 = time.perf_counter()
            s.set(rid, {"n": 1})
            self.assertLess(time.perf_counter() - t0, 0.1, "set() never waits for the database")
            self.assertEqual(s.get(rid), {"n": 1}, "memory has it at once")
            self.assertTrue(s.flush(10))
        self.assertEqual(_row(rid)[0], {"n": 1})

    def test_an_outage_is_retried_in_order_and_reported(self):
        rid = _rid()
        s = PersistentGameStore(write_behind=True)
        s.RETRY_S = (0.05,)
        s.BEHIND_ALERT_S = 0.1
        with mock.patch("models.db.get_connection", side_effect=OSError("database down")), \
                self.assertLogs("services.game_store", level="ERROR") as logs:
            s.set(rid, {"n": 1})
            s.set(rid, {"n": 2})
            time.sleep(0.4)
            self.assertGreaterEqual(s.pending(), 1)
            self.assertGreater(s.behind_s(), 0.1)
        self.assertTrue(any("behind" in m for m in logs.output))
        self.assertTrue(s.flush(10), "saved once the database is back")
        self.assertEqual(_row(rid), ({"n": 2}, 2))


class IdentityCacheTests(unittest.TestCase):
    def test_reconnect_works_while_the_database_is_down(self):
        raw = identity.issue("g-cache")
        self.assertEqual(identity.lookup(raw)["guest_id"], "g-cache")
        with mock.patch.object(identity, "CACHE_S", 0.0), \
                mock.patch.object(identity, "get_connection", side_effect=OSError("down")):
            row = identity.lookup(raw)
        self.assertEqual(row["guest_id"], "g-cache", "the cached answer is used while the database fails")

    def test_a_deleted_guest_is_forgotten(self):
        raw = identity.issue("g-gone")
        identity.lookup(raw)
        identity.forget_guest("g-gone")
        conn = get_connection()
        conn.execute("DELETE FROM guest_tokens WHERE guest_id = 'g-gone'")
        conn.commit()
        conn.close()
        self.assertIsNone(identity.lookup(raw))


class DrainTests(WebTestCase):
    def setUp(self):
        super().setUp()
        self.addCleanup(lifecycle.reset_for_tests)

    def test_stopping_refuses_moves_and_new_games_and_tells_the_pages(self):
        a, b, room_id, manager = self.room_1v1()
        sa, sb = a.socket(), b.socket()
        sa.emit("game_join", {"room_id": room_id})
        sb.emit("game_join", {"room_id": room_id})
        sa.get_received(), sb.get_received()
        with mock.patch.object(web.socketio, "sleep"):
            out = lifecycle.drain(web.socketio, app.game_store, exit_process=False, reason="test")
        self.assertTrue(out["saved"])
        self.assertTrue(lifecycle.draining)
        self.assertIn("server_restart", [e["name"] for e in sb.get_received()])
        seat = manager.state.current_player
        mover = (a, b)[seat]
        s = mover.socket()
        ack = s.emit("play_card", {"room_id": room_id, "card": _card_data(manager.state.players[seat].hand[0])},
                     callback=True)
        self.assertEqual(ack, {"ok": False, "code": "server_restarting", "retry": True})
        r = Player().post("/api/rooms/quickmatch")
        self.assertEqual((r.status_code, r.get_json()["error"]), (503, "server_restarting"))

    def test_signal_handler_starts_the_drain(self):
        with mock.patch("signal.signal") as sig:
            lifecycle.install_signal_handlers(web.socketio, app.game_store)
        self.assertTrue(sig.called)


def _card_data(card):
    return web.card_to_data(card)


class MoveAckTests(WebTestCase):
    def test_every_move_is_answered(self):
        a, b, room_id, manager = self.room_1v1()
        sa, sb = a.socket(), b.socket()
        sa.emit("game_join", {"room_id": room_id})
        sb.emit("game_join", {"room_id": room_id})
        seat = manager.state.current_player
        mover, other = ((sa, sb) if seat == 0 else (sb, sa))
        # The player tapping out of turn gets a clear "no".
        other_hand = manager.state.players[1 - seat].hand
        ack2 = other.emit("play_card", {"room_id": room_id, "card": _card_data(other_hand[0]), "captures": [],
                                        "action_id": "a2"}, callback=True)
        self.assertFalse(ack2["ok"])
        self.assertIn(ack2["code"], ("not_your_turn", "move_not_possible", "not_in_room"))
        move = manager.state.legal_moves()[0]
        card = move.played_card
        ack = mover.emit("play_card", {"room_id": room_id, "card": _card_data(card),
                                       "captures": [_card_data(c) for c in move.captured_cards],
                                       "action_id": "a1"}, callback=True)
        self.assertEqual(ack, {"ok": True})
        # A resent move (same action id) is answered "ok", never applied twice.
        ack3 = mover.emit("play_card", {"room_id": room_id, "card": _card_data(card), "captures": [],
                                        "action_id": "a1"}, callback=True)
        self.assertEqual(ack3, {"ok": True, "repeat": True})


class MatchmakingRestartTests(WebTestCase):
    def setUp(self):
        super().setUp()
        self.restart()
        conn = get_connection()                  # no waiting table left by another test
        conn.execute("DELETE FROM game_rooms")
        conn.commit()
        conn.close()
        self.restart()

    def restart(self):
        old_q, old_store = app.matchmaking_queue, app.game_store
        app.matchmaking_queue = MatchmakingQueue()
        app.game_store = PersistentGameStore(write_behind=False)

        def back():
            app.matchmaking_queue, app.game_store = old_q, old_store
        self.addCleanup(back)
        web._requeue_checked[0] = 0.0

    def test_the_waiting_player_is_back_in_line_after_a_restart(self):
        a, b = Player(), Player()
        first = a.post("/api/rooms/quickmatch").get_json()
        self.assertFalse(first["matched"])
        sa = a.socket()
        sa.emit("game_join", {"room_id": first["room_id"]})      # on the waiting screen
        queued_at = app.game_store.get(first["room_id"])["queued_at"]
        self.restart()
        blob = app.game_store.get(first["room_id"])
        self.assertIsNone(web.waiting_close_reason(blob), "the table is not closed by the restart")
        got = b.post("/api/rooms/quickmatch").get_json()
        self.assertTrue(got["matched"])
        self.assertEqual(got["room_id"], first["room_id"])
        self.assertAlmostEqual(app.game_store.get(first["room_id"])["queued_at"], queued_at, places=3)

    def test_blocked_players_are_still_kept_apart(self):
        from services import blocks
        a, b = Player(), Player()
        first = a.post("/api/rooms/quickmatch").get_json()
        blocks.block(a.guest_id, b.guest_id)
        self.restart()
        got = b.post("/api/rooms/quickmatch").get_json()
        self.assertFalse(got["matched"])
        self.assertNotEqual(got["room_id"], first["room_id"])

    def test_a_cancelled_search_is_not_put_back(self):
        a, b = Player(), Player()
        first = a.post("/api/rooms/quickmatch").get_json()
        self.assertEqual(a.post("/api/rooms/cancel_queue").status_code, 200)
        self.restart()
        got = b.post("/api/rooms/quickmatch").get_json()
        self.assertFalse(got["matched"])
        self.assertNotEqual(got["room_id"], first["room_id"])

    def test_the_place_in_line_is_kept(self):
        q = MatchmakingQueue()
        q.enqueue("late", "L", "r2")
        q.enqueue("early", "E", "r1", enqueued_at=time.time() - 40)
        self.assertEqual(q.pop_opponent()["guest_id"], "early")


class WaitingTableRestartTests(unittest.TestCase):
    def test_waiting_seats_get_a_fresh_grace(self):
        saved = time.time() - 5
        one = {"mode": "1v1", "status": "waiting", "created_at": "2020-01-01T00:00:00+00:00",
               "players": [{"guest_id": "g", "connected": True, "sid": "x"}]}
        game_restore.mark_restored(one, saved)
        self.assertFalse(one["players"][0]["connected"])
        self.assertTrue(one["players"][0]["disc_at"])
        two = {"mode": "2v2", "status": "waiting",
               "seats": [{"guest_id": "g", "connected": True, "sid": "x", "joined_ts": 0}, None, None, None]}
        game_restore.mark_restored(two, saved)
        self.assertEqual(two["seats"][0]["disc_at"], saved)
        game_restore.resume_2v2(two, time.time(), None, 3)
        self.assertGreater(two["seats"][0]["disc_at"], time.time() - 1, "the grace starts after the downtime")


class ReconnectWindowTests(WebTestCase):
    def test_one_setting_random_30_friends_90(self):
        self.assertEqual(reconnect.window({"mode": "1v1", "source": "matchmaking"}), reconnect.RANDOM_S)
        self.assertEqual(reconnect.window({"mode": "1v1", "source": "lobby"}), reconnect.RANDOM_S)
        self.assertEqual(reconnect.window({"mode": "1v1", "source": "friends"}), reconnect.FRIENDS_S)
        self.assertEqual(reconnect.window({"mode": "2v2", "kind": "online"}), reconnect.RANDOM_S)
        self.assertEqual(reconnect.window({"mode": "2v2", "kind": "friends"}), reconnect.FRIENDS_S)
        self.assertEqual((reconnect.RANDOM_S, reconnect.FRIENDS_S), (30, 90))

    def test_the_others_see_the_real_window(self):
        a, b, room_id, _m = self.room_1v1()                # an invite: a friends table
        sa, sb = a.socket(), b.socket()
        sa.emit("game_join", {"room_id": room_id})
        sb.emit("game_join", {"room_id": room_id})
        sb.get_received()
        sa.disconnect()
        disc = [e["args"][0] for e in sb.get_received() if e["name"] == "player_disconnected"]
        self.assertEqual(disc[-1]["deadline_secs"], 90)
        page = b.http.get(f"/play/{room_id}").get_data(as_text=True)
        self.assertIn('"reconnect_s": 90', page)

    def test_back_in_time_is_never_a_forfeit(self):
        from services.stats import summary
        a, b, room_id, _m = self.room_1v1()
        sa, sb = a.socket(), b.socket()
        sa.emit("game_join", {"room_id": room_id})
        sb.emit("game_join", {"room_id": room_id})
        sa.disconnect()
        self.assertEqual(sockets._disconnect_tasks.get(room_id), a.guest_id)
        a.socket().emit("game_join", {"room_id": room_id})  # back within the window
        with mock.patch.object(web.socketio, "sleep"):
            sockets._reconnect_timeout(room_id, 0, a.guest_id, app.game_store)
        self.assertFalse(app.game_store.get(room_id)["players"][0].get("is_bot"))
        self.assertEqual(summary(a.guest_id)["online"]["losses"], 0)
        self.assertEqual(summary(b.guest_id)["online"]["wins"], 0)


class LobbyPushTests(WebTestCase):
    def test_the_list_comes_over_the_socket(self):
        host, viewer = Player(), Player()
        web._lobby_push["due"] = 0.0
        sv = viewer.socket()
        sv.emit("join_lobby")
        first = [e["args"][0] for e in sv.get_received() if e["name"] == "lobby_tables"]
        self.assertTrue(first, "the list at once on joining")
        self.tasks.side_effect = lambda fn, *a, **k: fn(*a, **k)   # run the push now
        with mock.patch.object(web.socketio, "sleep"):
            room_id = host.post("/api/rooms/public").get_json()["room_id"]
        pushed = [e["args"][0] for e in sv.get_received() if e["name"] == "lobby_tables"]
        self.assertTrue(pushed, "pushed on change")
        rows = [r for r in pushed[-1]["tables"] if r["room_id"] == room_id]
        self.assertEqual(len(rows), 1)
        self.assertFalse(rows[0]["mine"])
        self.assertTrue(rows[0]["host_ref"])
        sh = host.socket()
        sh.emit("join_lobby")
        mine = [r for r in [e["args"][0] for e in sh.get_received() if e["name"] == "lobby_tables"][-1]["tables"]
                if r["room_id"] == room_id]
        self.assertTrue(mine[0]["mine"])
        self.assertEqual(mine[0]["host_ref"], "", "never a ref of yourself")


if __name__ == "__main__":
    unittest.main()
