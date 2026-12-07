"""Ops part 4: "Feedback / Report a bug": reachable everywhere, validated,
rate limited, details attached, listed for admins (new / done)."""
from __future__ import annotations

import os
from unittest import mock

from tests.admin_helpers import AdminTestCase, Player
from tests.test_web import WebTestCase
from models.db import get_connection
from services import feedback


def _rows():
    conn = get_connection()
    try:
        return [dict(r) for r in conn.execute("SELECT * FROM feedback ORDER BY id")]
    finally:
        conn.close()


def _clear():
    conn = get_connection()
    try:
        conn.execute("DELETE FROM feedback")
        conn.commit()
    finally:
        conn.close()


class FeedbackApiTests(WebTestCase):
    def setUp(self):
        super().setUp()
        _clear()

    def test_reachable_from_footer_and_menu_on_every_page(self):
        p = Player()
        p.http.post("/start", data={"target_score": 11, "_csrf_token": p.csrf})     # a game page too
        for path in ("/", "/lobby", "/profile", "/rules", "/privacy", "/friends"):
            html = p.http.get(path).get_data(as_text=True)
            self.assertIn("js/feedback.js", html, path)
            self.assertIn('id="hud-menu-feedback"', html, path)
        self.assertIn('class="footer-feedback" data-feedback-open', p.http.get("/lobby").get_data(as_text=True))

    def test_stored_with_its_details(self):
        p = Player()
        r = p.http.post("/api/feedback", json={"_csrf_token": p.csrf, "kind": "bug", "message": "  Cards froze  ",
                                               "email": "me@example.tn", "page": "/play/abc123DEF456?x=1",
                                               "screen": "390x844 @3", "lang": "ar-TN"},
                        headers={"User-Agent": "TestBrowser/1.0"})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        f = _rows()[-1]
        self.assertEqual((f["kind"], f["message"], f["email"], f["page"], f["screen"], f["lang"], f["game_id"],
                          f["browser"], f["status"], f["guest_id"]),
                         ("bug", "Cards froze", "me@example.tn", "/play/abc123DEF456", "390x844 @3", "ar-TN",
                          "abc123DEF456", "TestBrowser/1.0", "new", p.guest_id))
        self.assertTrue(f["app_version"])

    def test_game_id_from_the_session_for_bot_games(self):
        self.assertEqual(feedback.game_id_from("/", [None, "team-9"]), "team-9")
        self.assertEqual(feedback.game_id_from("/t/room77", ["solo-1"]), "room77")
        self.assertIsNone(feedback.game_id_from("/lobby", [None, None]))

    def test_validation(self):
        p = Player()
        for body, err in (({"kind": "spam", "message": "x"}, "feedback_kind"), ({"kind": "bug", "message": "  "}, "feedback_empty"),
                          ({"kind": "idea", "message": "x" * 1001}, "feedback_too_long"),
                          ({"kind": "other", "message": "hi", "email": "not-an-email"}, "feedback_email")):
            r = p.http.post("/api/feedback", json={"_csrf_token": p.csrf, **body})
            self.assertEqual((r.status_code, r.get_json()["error"]), (400, err))
        self.assertEqual(p.http.post("/api/feedback", json={"kind": "bug", "message": "x"}).status_code, 403)
        self.assertEqual(p.http.post("/api/feedback", json={"_csrf_token": p.csrf, "kind": "idea",
                                                            "message": "x" * 1000}).status_code, 200)
        self.assertEqual(len(_rows()), 1)

    def test_rate_limited(self):
        from services import rate_limit
        with mock.patch.dict(os.environ, {"CHKOBBA_RATE_LIMITS": "1"}):
            rate_limit.reset()
            p = Player()
            codes = [p.http.post("/api/feedback", json={"_csrf_token": p.csrf, "kind": "idea", "message": f"m{i}"}).status_code
                     for i in range(4)]
        self.assertEqual(codes, [200, 200, 200, 429])

    def test_account_deletion_removes_email_and_message(self):
        p = Player()
        p.http.post("/api/feedback", json={"_csrf_token": p.csrf, "kind": "bug", "message": "secret", "email": "a@b.tn"})
        p.post("/api/account/delete", confirm="DELETE")
        f = _rows()[-1]
        self.assertEqual((f["email"], f["message"], f["guest_id"], f["kind"]), (None, "[deleted]", None, "bug"))

    def test_translated(self):
        import json
        for lang in ("en", "fr", "ar-TN"):
            d = json.load(open(os.path.join(os.path.dirname(os.path.dirname(__file__)), "locales", f"{lang}.json"), encoding="utf-8"))
            for k in ("open", "title", "send", "thanks", "attached"):
                self.assertTrue(d["feedback"][k], (lang, k))


class FeedbackAdminTests(AdminTestCase):
    def setUp(self):
        super().setUp()
        _clear()

    def test_list_details_and_done(self):
        p = Player()
        p.http.post("/api/feedback", json={"_csrf_token": p.csrf, "kind": "bug", "message": "Score wrong after round",
                                           "page": "/", "screen": "1920x1080", "lang": "fr"})
        fid = _rows()[-1]["id"]
        c = self.signed_in()
        html = c.get("/admin/feedback").get_data(as_text=True)
        self.assertIn("Score wrong after round", html)
        self.assertIn(">Feedback<", c.get("/admin/").get_data(as_text=True))          # in the navigation
        page = c.get(f"/admin/feedback/{fid}").get_data(as_text=True)
        for s in ("1920x1080", "fr", "Browser", "App version", "Mark as done"):
            self.assertIn(s, page)
        r = c.post(f"/admin/feedback/{fid}/status", {"status": "done"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(_rows()[-1]["status"], "done")
        self.assertNotIn("Score wrong after round", c.get("/admin/feedback").get_data(as_text=True))
        self.assertIn("Score wrong after round", c.get("/admin/feedback?status=done").get_data(as_text=True))
