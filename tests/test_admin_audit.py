"""The audit log: append-only, readable by admins only (models/admin.py, /admin/audit)."""
from __future__ import annotations

from tests.admin_helpers import AdminClient, AdminTestCase, Player, audit_rows, unittest
from models import admin as A
from models.db import get_connection


class AuditLogTests(AdminTestCase):
    def test_entries_cannot_be_changed_or_deleted(self):
        A.audit("someone", "test_entry", target_type="player", target_id="g1", reason="why", old="a", new="b")
        conn = get_connection()
        try:
            for sql in ("UPDATE admin_audit SET reason = 'x'", "DELETE FROM admin_audit"):
                with self.assertRaises(Exception) as cm:          # sqlite3 or pg8000 DatabaseError
                    conn.execute(sql)
                self.assertIn("append-only", str(cm.exception))
                conn.rollback()
        finally:
            conn.close()
        row = audit_rows("test_entry")[0]
        self.assertEqual((row["reason"], row["old_value"], row["new_value"]), ("why", "a", "b"))

    def test_admins_read_it_with_filters_and_pages(self):
        for i in range(60):
            A.audit("bulk", "bulk_entry", target_type="setting", target_id=str(i))
        c = self.signed_in()
        page = c.get("/admin/audit?action=bulk_entry").get_data(as_text=True)
        self.assertIn("bulk_entry", page)
        self.assertIn("Page 1 of 2", page)
        self.assertIn("setting 59", page)
        self.assertNotIn("setting 5<", page)
        self.assertIn("setting 0", c.get("/admin/audit?action=bulk_entry&page=2").get_data(as_text=True))
        # Its own sign-in is there too.
        self.assertIn("login_success", c.get("/admin/audit?action=login_success").get_data(as_text=True))

    def test_there_is_no_way_to_edit_it(self):
        c = self.signed_in()
        for m in ("POST", "PUT", "DELETE", "PATCH"):
            self.assertEqual(c.http.open("/admin/audit", method=m, headers={"X-CSRF-Token": c.csrf}).status_code, 405, m)

    def test_players_cannot_read_it(self):
        r = Player().http.get("/admin/audit")
        self.assertEqual(r.status_code, 302)
        self.assertNotIn(b"bulk_entry", AdminClient().get("/admin/audit").data)


if __name__ == "__main__":
    unittest.main()
