"""The production entry point (serve.py) and "no local files in production".

- serve.py patches with eventlet first: no "RLock(s) were not greened" warning.
- On Render (RENDER set) the app never opens a SQLite file: everything goes to
  Postgres. That run needs a test Postgres (CHKOBBA_TEST_DATABASE_URL, see
  docs/DATABASE.md); without one it is skipped.
"""
from __future__ import annotations

import ast
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

from models import dbapi

ROOT = Path(__file__).resolve().parent.parent
TEST_PG = os.environ.get("CHKOBBA_TEST_DATABASE_URL", "").strip()


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _serve(env_extra: dict, paths=("/lobby", "/")) -> tuple[list[int], str]:
    """Start `python serve.py`, load *paths*, stop it. Returns (statuses, stderr)."""
    port = _free_port()
    env = {k: v for k, v in os.environ.items()
           if k not in ("PYTEST_CURRENT_TEST", "DATABASE_URL", "RENDER", "CHKOBBA_TEST_DATABASE_URL")}
    env.update(PORT=str(port), HOST="127.0.0.1", SECRET_KEY="x", **env_extra)
    err = tempfile.TemporaryFile()
    p = subprocess.Popen([sys.executable, "serve.py"], cwd=ROOT, env=env,
                         stdout=subprocess.DEVNULL, stderr=err)
    statuses = []
    try:
        deadline = time.time() + 60
        while time.time() < deadline:
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/lobby", timeout=2)
                break
            except Exception:
                if p.poll() is not None:
                    break
                time.sleep(0.3)
        for path in paths:
            try:
                statuses.append(urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=10).status)
            except Exception as e:
                statuses.append(getattr(e, "code", -1))
    finally:
        p.terminate()
        try:
            p.wait(10)
        except subprocess.TimeoutExpired:
            p.kill()
    err.seek(0)
    return statuses, err.read().decode("utf-8", "replace")


class EntryPointTests(unittest.TestCase):
    def test_eventlet_patches_before_anything_else(self):
        tree = ast.parse((ROOT / "serve.py").read_text(encoding="utf-8"))
        code = [n for n in tree.body if not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant))]
        self.assertIsInstance(code[0], ast.Import)
        self.assertEqual(code[0].names[0].name, "eventlet")
        self.assertIn("eventlet.monkey_patch()", ast.unparse(code[1]))
        self.assertIn("python serve.py", (ROOT / "render.yaml").read_text(encoding="utf-8"))

    def test_render_runs_python_3_11(self):
        """On Python 3.13 eventlet itself warns "RLock(s) were not greened" (checked in
        Docker: a bare monkey_patch() does it); 3.11 is what the tests run on."""
        version = (ROOT / ".python-version").read_text(encoding="utf-8").strip()
        self.assertRegex(version, r"^3\.11\.\d+$")
        self.assertIn(f"value: {version}", (ROOT / "render.yaml").read_text(encoding="utf-8"))
        self.assertEqual(sys.version_info[:2], (3, 11), "the tests run on the same Python")

    def test_serves_pages_without_the_rlock_warning(self):
        db = Path(tempfile.mkdtemp(prefix="chk-serve-")) / "dev.db"
        statuses, err = _serve({"CHKOBBA_DB_PATH": str(db)})
        self.assertEqual(statuses, [200, 200], err[-2000:])
        self.assertNotIn("not greened", err)


class NoLocalFilesInProductionTests(unittest.TestCase):
    def test_sqlite_is_refused_on_render(self):
        with mock.patch.dict(os.environ, {"RENDER": "true"}):
            with self.assertRaises(RuntimeError):
                dbapi._sqlite_connect()

    @unittest.skipUnless(TEST_PG, "needs a test Postgres (CHKOBBA_TEST_DATABASE_URL)")
    def test_production_run_writes_no_sqlite_file(self):
        folder = Path(tempfile.mkdtemp(prefix="chk-prod-"))
        db = folder / "must-not-exist.db"
        root_db = ROOT / "chkobba_games.db"
        before = root_db.stat().st_mtime if root_db.exists() else None
        statuses, err = _serve({"RENDER": "true", "DATABASE_URL": TEST_PG, "CHKOBBA_DB_PATH": str(db)},
                               paths=("/lobby", "/", "/profile"))
        self.assertEqual(statuses, [200, 200, 200], err[-2000:])
        self.assertIn("database: Postgres", err)
        self.assertFalse(db.exists(), "a SQLite file was created in production")
        self.assertEqual(list(folder.iterdir()), [])
        after = root_db.stat().st_mtime if root_db.exists() else None
        self.assertEqual(before, after, "the repo's SQLite file was touched")
        self.assertNotIn("not greened", err)


if __name__ == "__main__":
    unittest.main()
