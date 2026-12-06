"""Shared helpers for the online 2v2 tests (ui/team_online.py).

Four scripted players (HTTP client + socket client each). Background tasks
are not started: the tests call ``tick`` themselves with a fake clock.
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent.parent))
os.environ.setdefault("CHKOBBA_DB_PATH", str(Path(tempfile.mkdtemp(prefix="chkobba-test-")) / "test.db"))
os.environ.setdefault("SECRET_KEY", "test-secret")

import ui.app as web  # noqa: E402
from ui import team_online as T  # noqa: E402
from engine.heuristic_bot import get_greedy_move  # noqa: E402

app = web.app
app.config["TESTING"] = True
store = app.game_store


class Player:
    def __init__(self, name):
        self.http = app.test_client()
        self.http.get("/lobby")
        with self.http.session_transaction() as s:
            s.setdefault("_csrf_token", "tok")
            self.csrf, self.guest_id = s["_csrf_token"], s["guest_id"]
        self.post("/api/profile/name", name=name)
        self.name = name
        self.sock = None
        self.seen = []          # every socket payload this player received

    def post(self, url, **body):
        return self.http.post(url, json={"_csrf_token": self.csrf, **body})

    def connect(self, room_id):
        self.sock = web.socketio.test_client(app, flask_test_client=self.http)
        self.sock.emit("t_join", {"room_id": room_id})
        self.drain()
        return self.sock

    def drain(self):
        got = self.sock.get_received() if self.sock else []
        self.seen.extend(got)
        return got

    def names(self):
        return [e["name"] for e in self.drain()]


class Clock:
    def __init__(self):
        self.t = 1_000_000.0

    def __call__(self):
        return self.t

    def advance(self, s):
        self.t += s
        return self.t


class Base(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(web.socketio, "start_background_task")
        p.start()
        self.addCleanup(p.stop)
        self.clock = Clock()
        p2 = mock.patch.object(T, "_now", self.clock)
        p2.start()
        self.addCleanup(p2.stop)
        # Fast, deterministic bots (the PIMC search is tested elsewhere).
        p3 = mock.patch.object(T, "_bot_move", lambda state, difficulty: get_greedy_move(state))
        p3.start()
        self.addCleanup(p3.stop)
        for rid in store.list_active():          # no tables left from other tests
            if T.load_room(rid):
                store.delete(rid)

    # ── helpers ──────────────────────────────────────────────────────────
    def room(self, room_id):
        return T.load_room(room_id)

    def friends_room(self, n_humans=4):
        players = [Player(f"P{i}") for i in range(n_humans)]
        room_id = players[0].post("/api/t/create").get_json()["room_id"]
        for p in players[1:]:
            self.assertEqual(p.post(f"/api/t/{room_id}/join").status_code, 200)
        return players, room_id

    def by_seat(self, players, room_id):
        blob = self.room(room_id)
        return {T.seat_of(blob, p.guest_id): p for p in players if T.seat_of(blob, p.guest_id) is not None}

    def set_target(self, room_id, target):
        with store.room_lock(room_id):
            blob = self.room(room_id)
            blob["game"]["target"] = target
            T._save(blob)

    def step(self, room_id, seats):
        """The seat to play plays its first legal move (or the clock lets a bot play)."""
        blob = self.room(room_id)
        g = T._game(blob)
        cur = g.state.current_player
        s = blob["seats"][cur]
        if s.get("is_bot"):
            self.clock.advance(5)
            T.tick(room_id, self.clock())
            return
        move = g.state.legal_moves()[0]
        hi, ti = web._move_to_indices(g.state, move, cur)
        seats[cur].sock.emit("t_play", {"room_id": room_id, "hand_index": hi, "table_indices": ti,
                                        "key": blob["clock"]["key"]})
        self.clock.advance(3)

    def finish_round(self, room_id, seats):
        while self.room(room_id)["status"] == "active":
            self.step(room_id, seats)

    def play_match(self, room_id, seats):
        """Play rounds to the end; returns the round points the engine gave."""
        points = []
        while True:
            self.finish_round(room_id, seats)
            blob = self.room(room_id)
            g = T._game(blob)
            points.append(list(g.round_points_last))
            if blob["status"] == "match_over":
                return points
            for p in seats.values():
                if p.sock:
                    p.sock.emit("t_next_round", {"room_id": room_id})
            self.clock.advance(3)
            T.tick(room_id, self.clock())

    def history(self, player):
        from services.stats import history
        return [h for h in history(player.guest_id) if h["mode"] == "2v2"]
