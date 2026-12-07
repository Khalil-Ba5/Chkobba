"""Reports (test 7): made from a game with its chat as evidence, the rate
limits, the queue, resolving with an action, evidence expiry, deletion."""
from __future__ import annotations

import json

from tests.admin_helpers import AdminTestCase, Player, audit_rows, unittest
from models.db import get_connection
from services import moderation, reports


def clear_reports():
    conn = get_connection()
    conn.execute("DELETE FROM reports")
    conn.commit()
    conn.close()


class ReportTests(AdminTestCase):
    def setUp(self):
        super().setUp()
        clear_reports()

    def report(self, by, who, reason="abusive_chat", **kw):
        return by.post("/api/reports", guest_id=who.guest_id, reason=reason, **kw)

    def test_from_a_game_with_chat_evidence(self):
        a, b, room_id, _m = self.room_1v1()
        b.post("/api/profile/name", name="Rude Guy")
        sb = b.socket(); sb.emit("game_join", {"room_id": room_id})
        sa = a.socket(); sa.emit("game_join", {"room_id": room_id})
        sb.emit("room_chat", {"room_id": room_id, "message": "you are trash"})
        sa.emit("room_chat", {"room_id": room_id, "message": "please stop"})
        r = self.report(a, b, text="  insults   all game ", room_id=room_id)
        self.assertEqual(r.get_json(), {"ok": True})
        conn = get_connection()
        row = dict(conn.execute("SELECT * FROM reports WHERE reporter_id = ?", (a.guest_id,)).fetchone())
        conn.close()
        self.assertEqual((row["reported_id"], row["reason"], row["text"], row["game_id"], row["status"]),
                         (b.guest_id, "abusive_chat", "insults all game", room_id, "open"))
        ev = json.loads(row["evidence"])
        self.assertEqual(ev["reported_name"], "Rude Guy")
        self.assertEqual([c["message"] for c in ev["chat"]], ["you are trash", "please stop"])
        self.assertEqual(ev["chat"][0]["guest_id"], b.guest_id)
        # A game the reporter was not in: no chat attached.
        c = Player()
        self.report(c, b, reason="other", room_id=room_id)
        conn = get_connection()
        other = conn.execute("SELECT game_id, evidence FROM reports WHERE reporter_id = ?", (c.guest_id,)).fetchone()
        conn.close()
        self.assertIsNone(other["game_id"])
        self.assertNotIn("chat", json.loads(other["evidence"]))

    def test_rules_and_rate_limits(self):
        a, b = Player(), Player()
        self.assertEqual(self.report(a, a).get_json()["error"], "report_self")
        self.assertEqual(self.report(a, b, reason="spam").get_json()["error"], "report_invalid")
        self.assertEqual(self.report(a, b, text="x" * 301).get_json()["error"], "report_invalid")
        self.assertEqual(a.post("/api/reports", guest_id=b.guest_id, reason="other", _csrf_token="bad").status_code, 403)
        self.assertEqual(self.report(a, b).status_code, 200)
        self.assertEqual(self.report(a, b, reason="cheating").get_json()["error"], "report_already_open")
        for _ in range(4):
            self.assertEqual(self.report(a, Player()).status_code, 200)
        r = self.report(a, Player())
        self.assertEqual((r.status_code, r.get_json()["error"]), (429, "report_rate_limited"))

    def test_queue_resolve_with_a_mute(self):
        admin = self.signed_in()
        a, b = Player(), Player()
        b.post("/api/profile/name", name="Bad Words")
        self.report(a, b)
        rid = reports.queue("open")[0][0]["id"]
        html = admin.get("/admin/reports").get_data(as_text=True)
        self.assertIn("Bad Words", html)
        self.assertIn(f"#{rid}", html)
        self.assertIn("open reports", admin.get("/admin/").get_data(as_text=True))
        self.assertIn(b.guest_id[:8], admin.get("/admin/players?filter=reported").get_data(as_text=True))
        page = admin.get(f"/admin/reports/{rid}").get_data(as_text=True)
        self.assertIn("Name when reported: <strong>Bad Words</strong>", page)
        # The note is required.
        r = admin.post(f"/admin/reports/{rid}/resolve", data={"action": "mute", "reason": ""})
        self.assertIn("need_reason", r.headers["Location"])
        r = admin.post(f"/admin/reports/{rid}/resolve",
                       data={"action": "mute", "duration": "3d", "category": "abusive_chat", "reason": "confirmed in chat"})
        self.assertIn("resolved", r.headers["Location"])
        self.assertIsNotNone(moderation.active(b.guest_id)["mute"])
        done = reports.get(rid)
        self.assertEqual((done["status"], done["action"], done["resolution"], done["resolved_by"]),
                         ("resolved", "mute", "confirmed in chat", self.username))
        # Resolved reports stay visible.
        self.assertIn(f"#{rid}", admin.get("/admin/reports?status=closed").get_data(as_text=True))
        self.assertNotIn(f"#{rid}<", admin.get("/admin/reports").get_data(as_text=True))
        self.assertTrue(audit_rows("report_resolved", target_id=str(rid)))
        self.assertTrue(audit_rows("mute", target_id=b.guest_id))
        # A closed report cannot be closed again.
        r = admin.post(f"/admin/reports/{rid}/resolve", data={"action": "ban", "reason": "again"})
        self.assertIn("gone", r.headers["Location"])
        self.assertIsNone(moderation.active(b.guest_id)["ban"])

    def test_dismiss_and_reset_name(self):
        admin = self.signed_in()
        a, b, c = Player(), Player(), Player()
        b.post("/api/profile/name", name="Offensive")
        self.report(a, b, reason="offensive_name")
        self.report(c, b, reason="cheating")
        q = {r["reporter_id"]: r["id"] for r in reports.queue("open")[0]}
        admin.post(f"/admin/reports/{q[c.guest_id]}/resolve", data={"action": "dismiss", "reason": "no proof"})
        self.assertEqual(reports.get(q[c.guest_id])["status"], "dismissed")
        admin.post(f"/admin/reports/{q[a.guest_id]}/resolve", data={"action": "reset_name", "reason": "slur"})
        self.assertRegex(moderation.name_history(b.guest_id)[0]["new_name"], r"^#\d{4}$")
        self.assertTrue(audit_rows("report_dismissed", target_id=str(q[c.guest_id])))
        self.assertTrue(audit_rows("reset_name", target_id=b.guest_id))
        # Once closed, the pair may report again.
        self.assertEqual(self.report(c, b).status_code, 200)

    def test_evidence_is_deleted_after_90_days_and_on_account_deletion(self):
        a, b, room_id, _m = self.room_1v1()
        sb = b.socket(); sb.emit("game_join", {"room_id": room_id})
        sa = a.socket(); sa.emit("game_join", {"room_id": room_id})
        sb.emit("room_chat", {"room_id": room_id, "message": "bad words"})
        sa.emit("room_chat", {"room_id": room_id, "message": "my line"})
        self.report(a, b, room_id=room_id, text="see chat")
        rid = reports.queue("open")[0][0]["id"]
        # Deleting the reporter's account takes their text and chat lines out.
        moderation.delete_account(a.guest_id, reason="gdpr", admin="t", ip="-")
        r = reports.get(rid)
        self.assertIsNone(r["text"])
        self.assertEqual([c["message"] for c in r["evidence"]["chat"]], ["bad words"])
        # After 90 days the evidence goes; the report stays.
        self.assertEqual(reports.purge_evidence(now="2999-01-01T00:00:00+00:00"), 1)
        self.assertIsNone(reports.get(rid)["evidence"])
        self.assertEqual(reports.get(rid)["status"], "open")

    def test_player_card_has_the_report_dialog(self):
        a, b, room_id, _m = self.room_1v1()
        html = a.http.get(f"/play/{room_id}").get_data(as_text=True)
        self.assertIn('id="player-profile-report-btn"', html)
        self.assertIn('id="report-dialog"', html)


if __name__ == "__main__":
    unittest.main()
