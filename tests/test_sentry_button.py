"""Branch small-ops, part 3: the owner's "Send test error to Sentry" button."""
from __future__ import annotations

import os
from unittest import mock

from tests.admin_helpers import AdminTestCase, audit_rows, unittest
from models.db import get_connection
from services import errors

ON = {"SENTRY_DSN": "https://pub@o1.ingest.sentry.io/2"}


class SentryTestButtonTests(AdminTestCase):
    def setUp(self):
        super().setUp()
        self.admin = self.signed_in()

    def press(self):
        return self.admin.post("/admin/errors/test", data={})

    def test_owner_sees_the_button(self):
        with mock.patch.dict(os.environ, ON):
            html = self.admin.get("/admin/settings").get_data(as_text=True)
        self.assertIn("Send test error to Sentry", html)
        self.assertIn('action="/admin/errors/test"', html)

    def test_one_server_exception_then_the_browser_page_once(self):
        with mock.patch.dict(os.environ, ON), \
                mock.patch("sentry_sdk.capture_exception") as cap, mock.patch("sentry_sdk.flush"):
            r = self.press()
            self.assertEqual(r.status_code, 302)
            url = r.headers["Location"]
            self.assertRegex(url, r"/sentry-test/[0-9a-f]{8}$")
            test_id = url.rsplit("/", 1)[1]
            self.assertEqual(cap.call_count, 1)
            exc = cap.call_args[0][0]
            self.assertIsInstance(exc, errors.SentryTestError)
            self.assertEqual(str(exc), f"Chkobba Sentry test (server) {test_id}")
            page = self.admin.get(url)
            self.assertEqual(page.status_code, 200)
            html = page.get_data(as_text=True)
            self.assertIn(f"throw new Error('Chkobba Sentry test (browser) {test_id}')", html)
            self.assertIn("js/vendor/sentry.min.js", html)
            self.assertIn("Server exception: sent.", html)
            self.assertEqual(page.headers["Cache-Control"], "no-store")
            self.assertEqual(self.admin.get(url).status_code, 404)          # once only
        row = audit_rows("sentry_test", target_type="setting", target_id="sentry")[0]
        self.assertTrue(row["admin"].startswith("owner"))
        self.assertIn(test_id, row["detail"])

    def test_made_up_ids_are_refused(self):
        self.assertEqual(self.admin.get("/sentry-test/0123abcd").status_code, 404)
        self.assertEqual(self.admin.get("/sentry-test/not-an-id").status_code, 404)

    def test_off_without_dsn(self):
        with mock.patch.dict(os.environ, {"SENTRY_DSN": ""}), mock.patch("sentry_sdk.capture_exception") as cap:
            r = self.press()
            self.assertIn("sentry_off", r.headers["Location"])
            self.assertEqual(cap.call_count, 0)
            self.assertIn("disabled>Send test error to Sentry", self.admin.get("/admin/settings").get_data(as_text=True))

    def test_owner_only(self):
        conn = get_connection()
        try:
            conn.execute("UPDATE admin_sessions SET role = 'moderator'")
            conn.commit()
        finally:
            conn.close()
        with mock.patch.dict(os.environ, ON), mock.patch("sentry_sdk.capture_exception") as cap:
            self.assertEqual(self.press().status_code, 403)
            self.assertEqual(cap.call_count, 0)
        self.assertIn('"errors.test"', audit_rows("denied")[0]["detail"])


if __name__ == "__main__":
    unittest.main()
