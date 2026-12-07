"""models/dbapi.py: one API for SQLite and Postgres; production needs Postgres."""
from __future__ import annotations

import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from models import dbapi
import ui.app  # noqa: F401,E402  (creates the tables)

ROOT = Path(__file__).resolve().parent.parent


class ProductionConfigTests(unittest.TestCase):
    def test_production_without_database_url_refuses(self):
        with mock.patch.dict(os.environ, {"RENDER": "true"}, clear=False):
            os.environ.pop("DATABASE_URL", None)
            with self.assertRaises(SystemExit) as cm:
                dbapi.check_production_config()
        self.assertIn("DATABASE_URL", str(cm.exception))

    def test_production_with_postgres_is_fine_and_local_needs_nothing(self):
        with mock.patch.dict(os.environ, {"RENDER": "true", "DATABASE_URL": "postgresql://u:p@db.example/x"}):
            dbapi.check_production_config()
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("RENDER", None)
            dbapi.check_production_config()

    def test_the_app_does_not_start_in_production_without_it(self):
        env = {k: v for k, v in os.environ.items() if k not in ("DATABASE_URL", "CHKOBBA_TEST_DATABASE_URL")}
        env.update(RENDER="true", SECRET_KEY="x")
        r = subprocess.run([sys.executable, "-c", "import ui.app"], cwd=ROOT, env=env,
                           capture_output=True, text=True, timeout=120)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("DATABASE_URL is missing", r.stderr)


class AdapterTests(unittest.TestCase):
    def test_sql_translation_for_postgres(self):
        t = dbapi._translate
        self.assertIn("BIGSERIAL PRIMARY KEY", t("CREATE TABLE x (id INTEGER PRIMARY KEY AUTOINCREMENT)"))
        self.assertEqual(t("ALTER TABLE g ADD COLUMN a TEXT"), "ALTER TABLE g ADD COLUMN IF NOT EXISTS a TEXT")
        self.assertEqual(t("ALTER TABLE g ADD COLUMN IF NOT EXISTS a TEXT"), "ALTER TABLE g ADD COLUMN IF NOT EXISTS a TEXT")

    def test_rows_and_values(self):
        import datetime
        r = dbapi.Row({"id": 0, "name": 1}, [7, "x"])
        self.assertEqual((r["id"], r[1], dict(r), tuple(r)), (7, "x", {"id": 7, "name": "x"}, (7, "x")))
        self.assertEqual(dbapi._value_in(True), 1)
        self.assertEqual(dbapi._value_in(datetime.datetime(2026, 1, 2, 3, 4, 5)), "2026-01-02 03:04:05")

    def test_connection_settings(self):
        p = dbapi._connect_params("postgresql://me:s%40cret@ep-x.eu-central-1.aws.neon.tech/chk?sslmode=require")
        self.assertEqual((p["user"], p["password"], p["host"], p["database"]), ("me", "s@cret", "ep-x.eu-central-1.aws.neon.tech", "chk"))
        self.assertIsNotNone(p["ssl_context"])
        self.assertIsNone(dbapi._connect_params("postgresql://u:p@localhost:5432/t")["ssl_context"])

    def test_portable_helpers_on_this_database(self):
        conn = dbapi.connect()
        try:
            self.assertTrue(dbapi.table_exists(conn, "guests"))
            self.assertIn("display_name", dbapi.table_columns(conn, "guests"))
            self.assertEqual(dbapi.table_columns(conn, "no_such_table"), set())
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
