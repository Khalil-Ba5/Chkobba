"""Part 4 of social-basics: the app version (git short hash + date) on the
profile and with every feedback / bug report (services/version.py)."""
from __future__ import annotations

import os
import re
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from tests.test_web import Player, WebTestCase, app  # noqa: F401  (sets up the test DB)
from models.db import get_connection
from services import version

ROOT = Path(__file__).resolve().parents[1]


def reset():
    version.info.cache_clear()


class VersionSourceTests(unittest.TestCase):
    def setUp(self):
        reset()
        self.addCleanup(reset)
        p = mock.patch.dict(os.environ)
        p.start()
        self.addCleanup(p.stop)
        os.environ.pop("RENDER_GIT_COMMIT", None)
        os.environ.pop("APP_VERSION", None)

    def test_from_git_hash_and_date(self):
        want = subprocess.run(["git", "log", "-1", "--format=%h %cs"], cwd=ROOT, capture_output=True,
                              text=True).stdout.split()
        v = version.info()
        self.assertEqual(v["hash"], want[0][:7])
        self.assertEqual(v["date"], want[1])
        self.assertRegex(version.label(), r"^[0-9a-f]{7} · \d{4}-\d{2}-\d{2}$")

    def test_version_file_when_there_is_no_git(self):
        with mock.patch.object(version, "from_git", return_value=None), \
                mock.patch.object(Path, "read_text", return_value="abc1234 2026-12-10\n"):
            self.assertEqual(version.label(), "abc1234 · 2026-12-10")

    def test_render_commit_wins_with_the_build_date(self):
        env = {"RENDER_GIT_COMMIT": "0123456789abcdef"}
        with mock.patch.object(version, "from_git", return_value=None), \
                mock.patch.object(Path, "read_text", side_effect=OSError), mock.patch.dict(os.environ, env):
            self.assertEqual(version.label(), "0123456")              # no date known
        reset()
        with mock.patch.object(version, "from_git", return_value=None), \
                mock.patch.object(Path, "read_text", return_value="0123456 2026-12-10"), mock.patch.dict(os.environ, env):
            self.assertEqual(version.label(), "0123456 · 2026-12-10")
        reset()
        with mock.patch.object(version, "from_git", return_value=("fedcba9", "2026-01-01")), \
                mock.patch.object(Path, "read_text", side_effect=OSError), mock.patch.dict(os.environ, env):
            self.assertEqual(version.label(), "0123456")              # another commit's date: not shown

    def test_build_step_and_render_yaml(self):
        self.assertIn("python tools/write_version.py", (ROOT / "render.yaml").read_text(encoding="utf-8"))
        self.assertIn("/VERSION", (ROOT / ".gitignore").read_text(encoding="utf-8"))


class VersionShownTests(WebTestCase):
    def test_profile_settings_show_it(self):
        html = Player().http.get("/settings").get_data(as_text=True)
        self.assertIn('id="app-version">', html)
        self.assertIn(f'<span dir="ltr">{version.label()}</span>', html)

    def test_pages_know_it_for_feedback(self):
        html = Player().http.get("/").get_data(as_text=True)
        self.assertIn(f'window.CHK_VERSION="{version.info()["hash"]}"', html)
        js = (ROOT / "ui/static/js/feedback.js").read_text(encoding="utf-8")
        self.assertIn("app_version: window.CHK_VERSION", js)

    def stored(self, **extra):
        p = Player()
        r = p.post("/api/feedback", kind="bug", message="cards froze", page="/", **extra)
        self.assertEqual(r.status_code, 200)
        conn = get_connection()
        try:
            return conn.execute("SELECT app_version FROM feedback WHERE guest_id = ? ORDER BY id DESC",
                                (p.guest_id,)).fetchone()[0]
        finally:
            conn.close()

    def test_feedback_carries_hash_and_date(self):
        self.assertEqual(self.stored(app_version=version.info()["hash"]), version.label())
        self.assertEqual(self.stored(), version.label())
        self.assertEqual(self.stored(app_version="<script>"), version.label())

    def test_a_page_from_before_a_deploy_says_so(self):
        got = self.stored(app_version="9f8e7d6")
        self.assertEqual(got, version.label() + " (page 9f8e7d6)")
        self.assertTrue(re.fullmatch(r"[0-9a-f]{7} · [\d-]{10} \(page 9f8e7d6\)", got))


if __name__ == "__main__":
    unittest.main()
