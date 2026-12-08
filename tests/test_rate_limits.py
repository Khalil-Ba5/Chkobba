"""Rate limits (services/rate_limit.py): game actions, room creation, matchmaking,
friend requests, name changes. The other tests run with them off."""
from __future__ import annotations

import json
import os
import unittest
from pathlib import Path
from unittest import mock

from team_helpers import web  # noqa: F401  (sets up the app)
from services import rate_limit

app = web.app
ROOT = Path(__file__).resolve().parent.parent


class Browser:
    def __init__(self):
        self.http = app.test_client()
        self.http.get("/lobby")
        with self.http.session_transaction() as s:
            s.setdefault("_csrf_token", "tok")
            self.csrf, self.guest_id = s["_csrf_token"], s["guest_id"]

    def post(self, url, **body):
        return self.http.post(url, json={"_csrf_token": self.csrf, **body})


class RateLimitTests(unittest.TestCase):
    def setUp(self):
        p = mock.patch.dict(os.environ, {"CHKOBBA_RATE_LIMITS": "1"})
        p.start()
        self.addCleanup(p.stop)
        p2 = mock.patch.object(web.socketio, "start_background_task")
        p2.start()
        self.addCleanup(p2.stop)
        rate_limit.reset()
        self.addCleanup(rate_limit.reset)

    def over_limit(self, bucket, call):
        """*call* succeeds LIMITS[bucket] times, then answers 429 rate_limited."""
        count, _window = rate_limit.LIMITS[bucket]
        for i in range(count):
            r = call(i)
            self.assertNotEqual(r.status_code, 429, f"{bucket}: call {i + 1} of {count} refused")
        r = call(count)
        self.assertEqual(r.status_code, 429, bucket)
        body = r.get_json()
        self.assertEqual(body["error"], "rate_limited")
        self.assertGreater(body["retry_after"], 0)

    def test_name_changes(self):
        p = Browser()
        self.over_limit("name", lambda i: p.post("/api/profile/name", name=f"Name{i}"))
        # Someone else is not affected.
        self.assertNotEqual(Browser().post("/api/profile/name", name="Other").status_code, 429)

    def test_room_creation(self):
        p = Browser()
        self.over_limit("room_create", lambda i: p.post("/api/rooms/invite"))
        self.assertEqual(p.post("/api/t/create").status_code, 429, "the same budget for 2v2 tables")
        self.assertEqual(p.post("/api/rooms/create-bot").status_code, 429)

    def test_matchmaking(self):
        p = Browser()
        self.over_limit("matchmaking", lambda i: p.post("/api/rooms/quickmatch"))
        self.assertEqual(p.post("/api/t/quickmatch").status_code, 429)

    def test_friend_requests(self):
        p = Browser()
        self.assertEqual(p.post("/api/account/recovery", action="create").status_code, 200)  # saved first
        friends = [Browser() for _ in range(rate_limit.LIMITS["friend"][0] + 1)]
        self.over_limit("friend", lambda i: p.post("/api/friends/add", guest_id=friends[i].guest_id))

    def test_game_actions_over_sockets(self):
        p = Browser()
        sock = web.socketio.test_client(app, flask_test_client=p.http)
        sock.get_received()
        count, _w = rate_limit.LIMITS["game"]
        for _ in range(count):
            sock.emit("play_card", {"room_id": "nope", "card": {}})
        codes = [e["args"][0].get("code") for e in sock.get_received() if e["name"] == "error"]
        self.assertNotIn("rate_limited", codes)
        sock.emit("play_card", {"room_id": "nope", "card": {}})
        codes = [e["args"][0].get("code") for e in sock.get_received() if e["name"] == "error"]
        self.assertEqual(codes, ["rate_limited"])
        # 2v2 pages get it as a t_error (shown over the table).
        sock.emit("t_play", {"room_id": "nope", "hand_index": 0})
        got = [e["args"][0] for e in sock.get_received() if e["name"] == "t_error"]
        self.assertEqual(got, [{"code": "rate_limited"}])

    def test_solo_http_moves(self):
        p = Browser()
        self.over_limit("game", lambda i: p.post("/api/play", card_index=0))

    def test_message_is_translated(self):
        for lang in ("en", "fr", "ar-TN"):
            d = json.loads((ROOT / "locales" / f"{lang}.json").read_text(encoding="utf-8"))
            self.assertTrue(d["errors"]["rate_limited"].strip(), lang)
        self.assertIn("rate_limited", (ROOT / "ui/static/js/socket-client.js").read_text(encoding="utf-8"))

    def test_always_on_in_production(self):
        with mock.patch.dict(os.environ, {"RENDER": "true", "CHKOBBA_RATE_LIMITS": "0"}):
            self.assertTrue(rate_limit.enabled())
        with mock.patch.dict(os.environ, {"CHKOBBA_RATE_LIMITS": "0"}):
            os.environ.pop("RENDER", None)
            self.assertFalse(rate_limit.enabled())


if __name__ == "__main__":
    unittest.main()
