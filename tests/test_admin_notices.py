"""Announcements and maintenance (test 9): pushed live to connected pages;
maintenance stops new games and rooms, not the games already running."""
from __future__ import annotations

import os
from unittest import mock

from tests.admin_helpers import AdminTestCase, Player, app, audit_rows, unittest, web
from models.db import get_connection
from models import admin as A
from services import notices


def reset():
    conn = get_connection()
    conn.execute("UPDATE announcements SET ended_at = '2000-01-01T00:00:00+00:00' WHERE ended_at IS NULL")
    conn.commit()
    conn.close()
    A.set_setting("maintenance", {"on": False})
    notices._forget()


def pushed(sock, name="notices"):
    return [e["args"][0] for e in sock.get_received() if e["name"] == name]


class NoticeTests(AdminTestCase):
    def setUp(self):
        super().setUp()
        reset()
        self.addCleanup(reset)
        self.admin = self.signed_in()

    def announce(self, **kw):
        form = {"text_en": "New cards next week", "text_fr": "Nouvelles cartes", "text_ar": "كارطة جديدة",
                "kind": "info", **kw}
        return self.admin.post("/admin/announcements", data=form)

    def test_announcement_is_pushed_live_and_shown_on_pages(self):
        p = Player()
        sock = p.socket()
        sock.get_received()
        r = self.announce()
        self.assertIn("announced", r.headers["Location"])
        got = pushed(sock)
        self.assertEqual(got[-1]["announcements"][0]["text"],
                         {"en": "New cards next week", "fr": "Nouvelles cartes", "ar-TN": "كارطة جديدة"})
        # Pages load it too (home page and game screens).
        for url in ("/", "/lobby"):
            self.assertIn("New cards next week", p.http.get(url).get_data(as_text=True), url)
        aid = got[-1]["announcements"][0]["id"]
        self.assertTrue(audit_rows("announcement_create", target_id=str(aid)))
        # Ending it: pushed again, gone from the pages.
        self.admin.post(f"/admin/announcements/{aid}/end", data={})
        self.assertEqual(pushed(sock)[-1]["announcements"], [])
        self.assertNotIn("New cards next week", p.http.get("/").get_data(as_text=True))
        self.assertTrue(audit_rows("announcement_end", target_id=str(aid)))

    def test_announcement_rules(self):
        self.assertIn("bad_input", self.announce(text_fr="").headers["Location"])
        self.assertIn("bad_input", self.announce(kind="party").headers["Location"])
        self.assertIn("bad_input", self.announce(starts_at="2030-01-02T10:00", ends_at="2030-01-01T10:00").headers["Location"])
        # A future one is stored but not shown yet.
        self.announce(starts_at="2999-01-01T00:00")
        self.assertEqual(notices.public()["announcements"], [])
        self.assertIn("scheduled", self.admin.get("/admin/announcements").get_data(as_text=True))

    def maintenance(self, on, minutes=0):
        return self.admin.post("/admin/maintenance", data={"on": "1" if on else "0", "minutes": str(minutes),
                                                           "reason": "deploy"})

    def test_warning_then_active_blocks_new_games_not_running_ones(self):
        a, b, room_id, manager = self.room_1v1(starting_seat=0)
        sa = a.socket(); sa.emit("game_join", {"room_id": room_id}); sa.get_received()
        self.maintenance(True, minutes=10)
        warn = pushed(sa)[-1]["maintenance"]
        self.assertEqual(warn["phase"], "warning")
        self.assertTrue(warn["starts_at"])
        self.assertEqual(Player().post("/api/rooms/invite").status_code, 200)     # still open while warning

        self.maintenance(True, minutes=0)
        self.assertEqual(pushed(sa)[-1]["maintenance"]["phase"], "active")
        c = Player()
        for url in ("/api/rooms/quickmatch", "/api/rooms/invite", "/api/rooms/public", "/api/rooms/create-bot",
                    "/api/t/create", "/api/t/quickmatch"):
            r = c.post(url)
            self.assertEqual((r.status_code, r.get_json()["error"]), (503, "maintenance"), url)
        self.assertEqual(c.http.post("/start", data={"target_score": 11, "_csrf_token": c.csrf}).status_code, 302)
        with c.http.session_transaction() as s:                                   # no bot game was made
            rid = s.get("solo_room_id")
        self.assertTrue(rid is None or app.game_store.get(rid) is None)
        # The running game goes on.
        m = web.GameManager.load(room_id, app.game_store)
        move = m.state.legal_moves()[0]
        before = len(m.state.move_history)
        sa.emit("play_card", {"room_id": room_id, "card": web.card_to_data(move.played_card),
                              "captures": [web.card_to_data(c) for c in move.captured_cards],
                              "turn_key": app.game_store.get(room_id)["turn"]["key"]})
        self.assertEqual(len(web.GameManager.load(room_id, app.game_store).state.move_history), before + 1)
        sa.get_received()
        # A rematch would be a new game: refused.
        sa.emit("rematch_offer", {"room_id": room_id})
        self.assertIn({"code": "maintenance"}, [e["args"][0] for e in sa.get_received() if e["name"] == "error"])
        # The admin area still works; the home page shows the message.
        self.assertEqual(self.admin.get("/admin/").status_code, 200)
        self.assertIn('"phase": "active"', c.http.get("/").get_data(as_text=True))
        self.assertIn("Maintenance in progress", c.http.get("/i18n/en.js").get_data(as_text=True))

        self.maintenance(False)
        self.assertEqual(pushed(sa)[-1]["maintenance"]["phase"], "off")
        self.assertEqual(c.post("/api/rooms/invite").status_code, 200)
        self.assertEqual([x["action"] for x in audit_rows(target_type="setting", target_id="maintenance")][:3],
                         ["maintenance_off", "maintenance_on", "maintenance_on"])
        self.assertIn("off", self.admin.get("/admin/").get_data(as_text=True))

    def test_env_switch(self):
        with mock.patch.dict(os.environ, {"MAINTENANCE_MODE": "1"}):
            notices._forget()
            self.assertEqual(Player().post("/api/rooms/invite").status_code, 503)
            self.assertIn("MAINTENANCE_MODE=1", self.admin.get("/admin/maintenance").get_data(as_text=True))
        notices._forget()
        self.assertEqual(Player().post("/api/rooms/invite").status_code, 200)

    def test_a_reason_is_needed_and_moderators_cannot(self):
        r = self.admin.post("/admin/maintenance", data={"on": "1", "minutes": "0", "reason": ""})
        self.assertIn("need_reason", r.headers["Location"])
        self.assertEqual(notices.maintenance()["phase"], "off")
        conn = get_connection()
        conn.execute("UPDATE admin_sessions SET role = 'moderator'")
        conn.commit(); conn.close()
        self.assertEqual(self.maintenance(True).status_code, 403)
        self.assertEqual(self.announce().status_code, 403)


if __name__ == "__main__":
    unittest.main()
