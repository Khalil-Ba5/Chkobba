"""Settings: the name blocklist (applies at once) and MIN_ONLINE_TO_SHOW; audited."""
from __future__ import annotations

from tests.admin_helpers import AdminTestCase, Player, audit_rows, unittest
from models import admin as A
from services import settings as S


def reset():
    A.set_setting("name_blocklist", [])
    A.set_setting("min_online_to_show", 0)
    S._cache.clear()


class SettingsTests(AdminTestCase):
    def setUp(self):
        super().setUp()
        reset()
        self.addCleanup(reset)
        self.admin = self.signed_in()

    def post(self, **form):
        return self.admin.post("/admin/settings", data=form)

    def test_blocklist_applies_to_new_names_at_once(self):
        p = Player()
        self.assertEqual(p.post("/api/profile/name", name="Zebda King").status_code, 200)
        self.assertIn("word_added", self.post(what="add_word", word="Zebda").headers["Location"])
        self.assertEqual(p.post("/api/profile/name", name="zebda again").status_code, 400)
        self.assertEqual(p.post("/api/profile/name", name="Zebdani").status_code, 200)   # whole words only
        self.post(what="add_word", word="كلمة")                                          # any script
        self.assertEqual(p.post("/api/profile/name", name="يا كلمة").status_code, 400)
        self.assertIn("bad_input", self.post(what="add_word", word="two words").headers["Location"])
        self.assertIn("zebda", self.admin.get("/admin/settings").get_data(as_text=True))
        self.post(what="remove_word", word="zebda")
        self.assertEqual(p.post("/api/profile/name", name="zebda again").status_code, 200)
        actions = [a["action"] for a in audit_rows(target_type="setting", target_id="name_blocklist")]
        self.assertEqual(actions[:3], ["name_word_remove", "name_word_add", "name_word_add"])

    def test_min_online_to_show(self):
        p = Player()
        self.assertNotIn('id="online-pill" aria-live="polite" hidden', p.http.get("/").get_data(as_text=True))
        self.post(what="min_online", value="50")
        self.assertIn('id="online-pill" aria-live="polite" hidden', p.http.get("/").get_data(as_text=True))
        self.assertFalse(p.http.get("/api/online").get_json()["show"])
        entry = audit_rows("setting_change", target_id="min_online_to_show")[0]
        self.assertEqual((entry["old_value"], entry["new_value"]), ("0", "50"))
        self.assertIn("bad_input", self.post(what="min_online", value="lots").headers["Location"])

    def test_owner_only(self):
        from models.db import get_connection
        conn = get_connection()
        conn.execute("UPDATE admin_sessions SET role = 'moderator'")
        conn.commit(); conn.close()
        self.assertEqual(self.post(what="add_word", word="nope").status_code, 403)
        self.assertEqual(S.blocklist(), [])


if __name__ == "__main__":
    unittest.main()
