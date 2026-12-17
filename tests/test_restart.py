"""Games survive a server restart (services/game_store.PersistentGameStore,
services/game_restore.py).

A "restart" here: the socket maps of the old process are dropped, a new store
is built from the database alone, and the players' pages reconnect with new
sockets. The database copy is aged by DOWNTIME seconds, as if the server had
been down that long.
"""
from __future__ import annotations

import copy
import time
import unittest
from unittest import mock

from team_helpers import Base, Player as TeamPlayer, T, web  # noqa: F401
import ui.sockets as sockets
from models.db import get_connection
from services.game_store import PersistentGameStore

app = web.app
DOWNTIME = 600.0


def _age_saved_rooms(seconds: float, at: float | None = None) -> None:
    """Pretend the database copy was written *seconds* earlier."""
    conn = get_connection()
    try:
        if at is None:
            conn.execute("UPDATE game_rooms SET saved_at = saved_at - ?", (seconds,))
        else:
            conn.execute("UPDATE game_rooms SET saved_at = ?", (at,))
        conn.commit()
    finally:
        conn.close()


def _released() -> None:
    """What the old process's release() does (the test keeps using it, so it
    cannot really release): no room is held any more."""
    conn = get_connection()
    try:
        conn.execute("UPDATE game_rooms SET owner = NULL, lease_until = 0")
        conn.commit()
    finally:
        conn.close()


def _restart(test: unittest.TestCase) -> PersistentGameStore:
    """A new process: empty socket maps, the rooms only from the database."""
    for m in (sockets._sid_to_room, sockets._sid_to_seat, sockets._room_to_sids, sockets._room_seqs,
              sockets._disconnect_tasks, sockets._guest_to_sid, T._sid_room):
        m.clear()
    for s in (sockets._turn_watchers, sockets._round_watchers, T._drivers):
        s.clear()
    old = app.game_store
    _released()                      # the old process let go of its rooms (SIGTERM: store.release)
    new = PersistentGameStore()
    new.restore()
    app.game_store = new

    def back():
        app.game_store = old
    test.addCleanup(back)
    return new


class Player1v1:
    def __init__(self):
        self.http = app.test_client()
        self.http.get("/lobby")
        with self.http.session_transaction() as s:
            s.setdefault("_csrf_token", "tok")
            self.csrf, self.guest_id = s["_csrf_token"], s["guest_id"]
        self.sock = None

    def post(self, url, **body):
        return self.http.post(url, json={"_csrf_token": self.csrf, **body})

    def join(self, room_id):
        self.sock = web.socketio.test_client(app, flask_test_client=self.http)
        self.sock.emit("game_join", {"room_id": room_id})
        return self.sock.get_received()


def _named(received, name):
    return [e["args"][0] for e in received if e["name"] == name]


class Restart1v1Tests(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(web.socketio, "start_background_task")
        p.start()
        self.addCleanup(p.stop)

    def game(self):
        a, b = Player1v1(), Player1v1()
        room_id = a.post("/api/rooms/invite").get_json()["room_id"]
        self.assertEqual(b.post(f"/api/rooms/{room_id}/join").status_code, 200)
        m = web.GameManager.create_mp(room_id, 11, app.game_store, 0)
        m.commit_opening_cut_choice(True, 0)
        a.join(room_id)
        b.join(room_id)
        for _ in range(3):                       # a few moves
            m = web.GameManager.load(room_id, app.game_store)
            m._execute_human_move(m.state.legal_moves()[0], seat=m.state.current_player)
            m.save()
        return a, b, room_id

    def test_restart_mid_game_same_state_and_timer(self):
        a, b, room_id = self.game()
        before = copy.deepcopy(app.game_store.get(room_id))
        remaining = before["turn"]["deadline"] - time.time()
        holder = before["turn"]["seat"]
        _age_saved_rooms(DOWNTIME)
        # The turn deadline in the saved copy is DOWNTIME old too.
        conn = get_connection()
        try:
            import json
            raw = conn.execute("SELECT blob FROM game_rooms WHERE room_id = ?", (room_id,)).fetchone()[0]
            blob = json.loads(raw)
            blob["turn"]["deadline"] -= DOWNTIME
            conn.execute("UPDATE game_rooms SET blob = ? WHERE room_id = ?", (json.dumps(blob), room_id))
            conn.commit()
        finally:
            conn.close()

        store = _restart(self)
        restored = store.get(room_id)
        self.assertIsNotNone(restored, "the running game is back after the restart")
        self.assertTrue(restored.get("_restored"))
        self.assertFalse(any(p.get("connected") for p in restored["players"]))

        # Player a comes back: same seat, same hand; b is shown as away.
        got = a.join(room_id)
        snap = _named(got, "state_snapshot")[-1]
        self.assertTrue(_named(got, "player_disconnected"), "the other player gets the usual window")
        m = web.GameManager.load(room_id, store)
        seat_a = next(p["seat"] for p in store.get(room_id)["players"] if p["guest_id"] == a.guest_id)
        self.assertEqual(seat_a, next(p["seat"] for p in before["players"] if p["guest_id"] == a.guest_id))
        self.assertEqual(snap["my_seat"], seat_a)
        self.assertEqual(snap["human_hand"],
                         web.GameManager.load(room_id, store).view_data(viewer_seat=seat_a)["human_hand"])
        self.assertEqual(len(snap["human_hand"]), len(m.state.players[seat_a].hand))

        # Player b comes back: the turn has the time it had left, plus nothing lost.
        got = b.join(room_id)
        self.assertTrue(_named(got, "state_snapshot"))
        after = store.get(room_id)
        self.assertEqual(after["game"], before["game"], "hands, table, deck, scores unchanged")
        self.assertEqual(after["turn"]["seat"], holder)
        left = after["turn"]["deadline"] - time.time()
        self.assertGreater(left, 0, "nobody lost the turn to the restart")
        self.assertAlmostEqual(left, remaining, delta=3)
        self.assertNotIn("_restored", after)
        self.assertNotIn("turn_held", after)
        self.assertTrue(all(p.get("connected") for p in after["players"]))

        # And the game goes on: the holder's move is accepted.
        m = web.GameManager.load(room_id, store)
        n = len(m.state.move_history)
        m._execute_human_move(m.state.legal_moves()[0], seat=holder)
        m.save()
        self.assertEqual(len(web.GameManager.load(room_id, store).state.move_history), n + 1)

    def test_every_move_is_saved(self):
        _a, _b, room_id = self.game()
        import json
        conn = get_connection()
        try:
            raw = conn.execute("SELECT blob FROM game_rooms WHERE room_id = ?", (room_id,)).fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(json.loads(raw)["game"], app.game_store.get(room_id)["game"])

    def test_finished_room_is_removed_from_the_database(self):
        _a, _b, room_id = self.game()
        app.game_store.delete(room_id)
        conn = get_connection()
        try:
            n = conn.execute("SELECT COUNT(*) FROM game_rooms WHERE room_id = ?", (room_id,)).fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(n, 0)

    def test_expired_rooms_are_not_restored(self):
        _a, _b, room_id = self.game()
        conn = get_connection()
        try:
            conn.execute("UPDATE game_rooms SET expires_at = ? WHERE room_id = ?", (time.time() - 1, room_id))
            conn.commit()
        finally:
            conn.close()
        store = _restart(self)
        self.assertIsNone(store.get(room_id))

    def test_solo_game_vs_bot_survives(self):
        p = Player1v1()
        room_id = p.post("/api/rooms/create-bot", target_score=11).get_json().get("room_id")
        self.assertTrue(room_id)
        p.join(room_id)
        before = copy.deepcopy(app.game_store.get(room_id))
        store = _restart(self)
        got = p.join(room_id)
        self.assertTrue(_named(got, "state_snapshot") or before.get("status") == "waiting")
        self.assertEqual(store.get(room_id).get("game"), before.get("game"))


class Restart2v2Tests(Base):
    def moves(self, room_id):
        st = T._game(self.room(room_id)).state      # cards played so far this round
        return 40 - len(st.deck) - sum(len(p.hand) for p in st.players)

    def play_moves(self, room_id, seats, n):
        """Step until *n* more cards are on the table (the first waits for the deal)."""
        goal = self.moves(room_id) + n
        for _ in range(40):
            if self.moves(room_id) >= goal:
                return
            if T._game(self.room(room_id)).state.legal_moves():
                self.step(room_id, seats)
            else:
                self.clock.advance(1)
            T.tick(room_id, self.clock())
        self.fail("the game did not move")

    def test_restart_mid_game_same_state_and_timer(self):
        players, room_id = self.friends_room(4)
        self.assertEqual(players[0].post(f"/api/t/{room_id}/start").status_code, 200)
        for p in players:
            p.connect(room_id)
        seats = self.by_seat(players, room_id)
        self.play_moves(room_id, seats, 3)
        before = copy.deepcopy(self.room(room_id))
        clock = before["clock"]
        remaining = clock["deadline"] - max(self.clock(), clock["ready_at"])
        holder = clock["seat"]

        _age_saved_rooms(0, at=self.clock())          # saved "now" on the fake clock...
        store = _restart(self)
        self.clock.advance(DOWNTIME)                   # ...then the server is down a while
        self.assertTrue(store.get(room_id).get("_restored"))

        # Everyone comes back, the turn holder last.
        order = [s for s in range(4) if s != holder] + [holder]
        for s in order:
            seats[s].connect(room_id)
            view = [e["args"][0] for e in seats[s].seen if e["name"] == "t_state"][-1]["view"]
            self.assertEqual(view["seat"] if "seat" in view else s, s)
        after = self.room(room_id)
        self.assertEqual(after["game"], before["game"], "hands, table, deck, scores unchanged")
        self.assertEqual([x["guest_id"] for x in after["seats"]], [x["guest_id"] for x in before["seats"]])
        self.assertTrue(all(x["connected"] for x in after["seats"]))
        self.assertEqual(after["clock"]["seat"], holder)
        left = after["clock"]["deadline"] - max(self.clock(), after["clock"]["ready_at"])
        self.assertAlmostEqual(left, remaining, delta=0.01)
        self.assertNotIn("_restored", after)

        # The game goes on.
        self.play_moves(room_id, seats, 1)

    def test_holder_back_first_keeps_the_shifted_clock(self):
        players, room_id = self.friends_room(4)
        players[0].post(f"/api/t/{room_id}/start")
        for p in players:
            p.connect(room_id)
        seats = self.by_seat(players, room_id)
        self.play_moves(room_id, seats, 1)
        before = copy.deepcopy(self.room(room_id))
        holder = before["clock"]["seat"]
        _age_saved_rooms(0, at=self.clock())
        _restart(self)
        self.clock.advance(DOWNTIME)
        seats[holder].connect(room_id)
        after = self.room(room_id)
        self.assertAlmostEqual(after["clock"]["deadline"], before["clock"]["deadline"] + DOWNTIME, delta=0.01)
        # The others are away: announced on the next tick, then the usual window.
        T.tick(room_id, self.clock.advance(0.3))
        notes = [e["args"][0]["kind"] for e in seats[holder].drain() if e["name"] == "t_notice"]
        self.assertIn("disconnected", notes)
        self.assertFalse(any(after["seats"][i]["is_bot"] for i in range(4)))


if __name__ == "__main__":
    unittest.main()
