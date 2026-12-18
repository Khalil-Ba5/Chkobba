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
from datetime import datetime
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
        self.assertTrue(new.held(rid), "and the old instance still holds the room")
        old.release()                                      # the old one stops (SIGTERM)
        new._held[rid] = 0.0                               # next check reads the row now
        self.assertFalse(new.held(rid))
        new.set(rid, {"n": 3})                             # from there on the new one saves normally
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


class HandoffTests(unittest.TestCase):
    """The per-room lease: during a deploy overlap a room is played on one
    instance at a time, so a move is never undone."""

    def test_the_new_instance_waits_for_the_old_one_to_release(self):
        rid = _rid()
        old, new = PersistentGameStore(write_behind=False), PersistentGameStore(write_behind=False)
        old.set(rid, {"n": 1})
        self.assertEqual(new.get(rid)["n"], 1)
        self.assertTrue(new.held(rid), "held by the old instance: not joined, not played")
        old.set(rid, {"n": 2})                             # the old one's last move
        new.set(rid, {"n": "would undo"})                  # anything the new one tries is not saved
        self.assertEqual(_row(rid)[0], {"n": 2})
        self.assertEqual(old.release(), 1)
        new._held[rid] = 0.0                               # next check reads the row now
        self.assertFalse(new.held(rid))
        self.assertEqual(new.get(rid)["n"], 2, "takes the old one's last state")
        new.set(rid, {"n": 3})
        self.assertEqual(_row(rid)[0], {"n": 3})
        old.set(rid, {"n": "late"})                        # a released instance writes nothing more
        self.assertEqual(_row(rid)[0], {"n": 3})

    def test_a_lease_that_ran_out_is_taken(self):
        rid = _rid()
        dead, new = PersistentGameStore(write_behind=False), PersistentGameStore(write_behind=False)
        dead.set(rid, {"n": 1})                            # then the process died without releasing
        conn = get_connection()
        conn.execute("UPDATE game_rooms SET lease_until = ? WHERE room_id = ?", (time.time() - 1, rid))
        conn.commit()
        conn.close()
        self.assertEqual(new.get(rid)["n"], 1)
        self.assertFalse(new.held(rid))
        new.set(rid, {"n": 2})
        self.assertEqual(_row(rid)[0], {"n": 2})

    def test_a_room_taken_after_a_crash_is_never_given_to_nobody(self):
        rid = _rid()
        dead, new = PersistentGameStore(write_behind=False), PersistentGameStore(write_behind=False)
        dead.set(rid, {"n": 1})                            # then it died, holding the room
        new.get(rid)
        self.assertTrue(new.held(rid))                     # a page waits; the new one asks the dead one
        conn = get_connection()
        conn.execute("UPDATE game_rooms SET lease_until = ? WHERE room_id = ?", (time.time() - 1, rid))
        conn.commit()
        conn.close()
        other = PersistentGameStore(write_behind=False)    # whoever saves it next owns it...
        other.get(rid)
        other.set(rid, {"n": 2})
        conn = get_connection()
        row = conn.execute("SELECT owner, wanted_at, wanted_by FROM game_rooms WHERE room_id = ?", (rid,)).fetchone()
        conn.close()
        self.assertEqual((row[0], float(row[1]), row[2]), (other.instance, 0.0, None), "...and the old ask is gone")
        given = []
        for s in (new, other):
            s.on_given = given.append
            s._polled = 0.0
            s._serve_handoffs()
        self.assertEqual(given, [], "nobody gives a room to itself")

    def test_a_room_nobody_took_comes_back(self):
        rid = _rid()
        old, new = PersistentGameStore(write_behind=False), PersistentGameStore(write_behind=False)
        old.set(rid, {"n": 1})
        new.get(rid)
        new.held(rid)                                      # asks, then goes away
        old.on_given = lambda r: None
        old._polled = 0.0
        old._serve_handoffs()
        self.assertTrue(old.held(rid), "given: not played here")
        old._given[rid] -= old.UNCLAIMED_S + 1             # nobody claimed it in time
        old._held.pop(rid, None)
        self.assertFalse(old.held(rid), "taken back")
        old.set(rid, {"n": 2})
        self.assertEqual(_row(rid)[0], {"n": 2})

    def test_a_join_during_the_handoff_shows_reconnecting(self):
        a, b = Player(), Player()
        room_id = a.post("/api/rooms/invite").get_json()["room_id"]
        b.post(f"/api/rooms/{room_id}/join")
        web.GameManager.create_mp(room_id, 11, app.game_store, 0).commit_opening_cut_choice(True, 0)
        new = PersistentGameStore(write_behind=False)      # the new instance; app.game_store holds the room
        old = app.game_store
        app.game_store = new
        self.addCleanup(setattr, app, "game_store", old)
        with mock.patch.object(web.socketio, "start_background_task"):
            s = a.socket()
            s.emit("game_join", {"room_id": room_id})
            got = [e["name"] for e in s.get_received()]
            self.assertIn("room_handoff", got)
            self.assertNotIn("state_snapshot", got)
            ack = s.emit("play_card", {"room_id": room_id, "card": {"suit": "CUPS", "rank": 1}}, callback=True)
            self.assertEqual(ack, {"ok": False, "code": "server_restarting", "retry": True})
            from test_restart import _released
            _released()                                    # the old instance let go
            new._held[room_id] = 0.0
            s.emit("game_join", {"room_id": room_id})
            self.assertIn("state_snapshot", [e["name"] for e in s.get_received()])


class HandoffOnDemandTests(WebTestCase):
    """The old instance, still healthy during the overlap, gives a room as
    soon as the new one asks; the wait is never counted against a player."""

    def setUp(self):
        super().setUp()
        self.old = app.game_store
        self.addCleanup(setattr, self.old, "on_given", self.old.on_given)
        self.addCleanup(setattr, app, "game_store", self.old)
        self.given = []
        self.old.on_given = self.given.append
        self.new = PersistentGameStore(write_behind=False)

    def _owner(self, room_id):
        conn = get_connection()
        try:
            return conn.execute("SELECT owner, wanted_at FROM game_rooms WHERE room_id = ?", (room_id,)).fetchone()
        finally:
            conn.close()

    def test_the_old_instance_gives_a_wanted_room_at_once(self):
        _a, _b, room_id, _m = self.room_1v1()
        self.assertEqual(self._owner(room_id)[0], self.old.instance)
        self.new.get(room_id)
        self.assertTrue(self.new.held(room_id), "held: the new instance asks for it")
        self.assertGreater(float(self._owner(room_id)[1]), 0)
        self.old._polled = 0.0
        self.old._serve_handoffs()                         # the old one's next look (every 0.5 s)
        self.assertEqual(self.given, [room_id], "its pages are told to reconnect")
        self.new._held[room_id] = 0.0
        self.assertFalse(self.new.held(room_id), "taken at once, no lease to wait for")
        self.assertEqual(tuple(self._owner(room_id)), (self.new.instance, 0))
        before = _row(room_id)
        self.old.set(room_id, {"late": True})              # the old one writes nothing more...
        self.assertEqual(_row(room_id), before)
        self.assertTrue(self.old.held(room_id), "...and plays nothing more")

    def test_waiting_on_a_handoff_is_never_a_forfeit(self):
        from services.stats import summary
        a, b, room_id, _m = self.room_1v1()
        sa, sb = a.socket(), b.socket()
        sa.emit("game_join", {"room_id": room_id})
        sb.emit("game_join", {"room_id": room_id})
        sa.disconnect()                                    # A's page left the old instance...
        self.new.get(room_id)
        self.assertTrue(self.new.held(room_id))            # ...reached the new one, which asked
        # The old instance's reconnect window for A runs out before it gives
        # the room: no forfeit (the wait is the server's fault).
        with mock.patch.object(web.socketio, "sleep"), \
                mock.patch.object(reconnect, "window", return_value=0):
            sockets._reconnect_timeout(room_id, 0, a.guest_id, self.old)
        self.assertFalse(self.old.get(room_id)["players"][0].get("is_bot"))
        self.old._polled = 0.0
        self.old._serve_handoffs()
        # A long wait on the new instance's side, longer than the window.
        conn = get_connection()
        conn.execute("UPDATE game_rooms SET saved_at = saved_at - 120 WHERE room_id = ?", (room_id,))
        conn.commit()
        conn.close()
        app.game_store = self.new
        self.new._held[room_id] = 0.0
        sa2 = a.socket()
        sa2.emit("game_join", {"room_id": room_id})
        self.assertIn("state_snapshot", [e["name"] for e in sa2.get_received()])
        blob = self.new.get(room_id)
        self.assertEqual(blob["mode"], "1v1")
        self.assertFalse(any(p.get("is_bot") for p in blob["players"]))
        # B (told to reconnect) gets the whole window, from the handoff on.
        left = datetime.fromisoformat(blob["disconnect"]["deadline"]).timestamp() - time.time()
        self.assertGreater(left, reconnect.window(blob) - 3)
        self.assertEqual(summary(a.guest_id)["online"]["losses"], 0)
        self.assertEqual(summary(b.guest_id)["online"]["losses"], 0)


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


class IdleTests(unittest.TestCase):
    """Nobody connected: the app sends the database nothing on its own, so a
    Neon compute can scale to zero (docs/OPERATIONS.md)."""

    def _no_db(self):
        return mock.patch("models.db.get_connection", side_effect=AssertionError("the database was asked"))

    def test_an_idle_store_does_not_watch_leases_or_list_rooms(self):
        rid = _rid()
        s = PersistentGameStore(write_behind=False)
        s.set(rid, {"n": 1})                               # a room in memory, nobody connected
        s.list_active()                                    # the first list is read once
        s.busy = lambda: False
        s._renewed = s._polled = 0.0
        s._db_ids = (float("-inf"), {rid})                           # the cached list is old
        with self._no_db():
            s._renew_leases()
            s._serve_handoffs()
            self.assertIn(rid, s.list_active())
        s.busy = lambda: True                              # someone connects: watched again
        s._renewed = s._polled = 0.0
        with mock.patch("models.db.get_connection", wraps=get_connection) as asked:
            s._renew_leases()
            s._serve_handoffs()
        self.assertEqual(asked.call_count, 2)

    def test_an_idle_minute_writes_nothing(self):
        from services import conn_health
        conn_health.reset()
        self.addCleanup(conn_health.reset)
        with conn_health._lock:
            conn_health._lags[:] = [1.0, 2.0]
        conn_health._take_sample()
        self.assertEqual(conn_health._samples, [], "no socket, no lag, no queue: no sample")
        with mock.patch.object(conn_health, "_last_prune", float("-inf")), self._no_db():
            self.assertTrue(conn_health.flush(), "and nothing to write, not even a prune")
        with conn_health._lock:
            conn_health._lags[:] = [250.0]
        conn_health._take_sample()
        self.assertEqual(len(conn_health._samples), 1, "a slow event loop is always kept")

    def test_idle_pooled_connections_are_closed(self):
        from models import dbapi
        closed = []
        fake = mock.Mock(close=lambda: closed.append(1))
        with dbapi._pool_lock:
            saved = list(dbapi._pool)
            dbapi._pool[:] = [(fake, time.monotonic() - 120), (mock.Mock(), time.monotonic())]
        try:
            self.assertEqual(dbapi.close_idle(60), 1)
            self.assertEqual(closed, [1])
            self.assertEqual(len(dbapi._pool), 1)
        finally:
            with dbapi._pool_lock:
                dbapi._pool[:] = saved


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
        # The shared test store keeps saving for the other tests: release() is only checked.
        with mock.patch.object(web.socketio, "sleep"), \
                mock.patch.object(app.game_store, "release") as release:
            out = lifecycle.drain(web.socketio, app.game_store, exit_process=False, reason="test")
        self.assertTrue(out["saved"])
        release.assert_called_once()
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
        from test_restart import _released
        _released()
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
        # Joining can sweep stale rooms of earlier tests, which schedules a push
        # (a no-op task here) and would hold the next one back for 5 s.
        web._lobby_push["due"] = 0.0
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
