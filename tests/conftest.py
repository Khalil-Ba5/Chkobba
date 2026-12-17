"""Runs before any test module is imported: every test uses a throw-away
database, never the real one.

- SQLite (default): a temporary file (models.dbapi reads the path once,
  at first import, so this must happen before anything imports it).
- Postgres: set CHKOBBA_TEST_DATABASE_URL to a database used ONLY for tests
  (docs/DATABASE.md). Its schema is emptied at the start of the run. A plain
  DATABASE_URL is ignored here, so the tests can never touch production.
"""
import os
import tempfile
from pathlib import Path
from urllib.parse import urlparse

_TMP = tempfile.mkdtemp(prefix="chkobba-test-")
os.environ["CHKOBBA_DB_PATH"] = str(Path(_TMP) / "test.db")
os.environ.setdefault("SECRET_KEY", "test-secret")
os.environ.pop("REDIS_URL", None)
os.environ.pop("RENDER", None)
os.environ["CHKOBBA_RATE_LIMITS"] = "0"     # tests/test_rate_limits.py turns them on
os.environ["CHKOBBA_LOBBY_SWEEPER"] = "0"   # tests sweep by hand (tests/test_lobby.py)
os.environ["CHKOBBA_STALE_SWEEPER"] = "0"   # likewise (tests/test_stale_games.py)
os.environ["CHKOBBA_CONN_HEALTH"] = "0"     # no lag probe; tests flush services/conn_health by hand
os.environ["CHKOBBA_WRITE_BEHIND"] = "0"    # rooms saved inside set(); tests/test_write_behind.py turns it on

_TEST_PG = os.environ.get("CHKOBBA_TEST_DATABASE_URL", "").strip()
os.environ.pop("DATABASE_URL", None)
if _TEST_PG:
    host = urlparse(_TEST_PG).hostname or ""
    if host not in ("localhost", "127.0.0.1", "::1") and os.environ.get("CHKOBBA_TEST_DB_REMOTE_OK") != "1":
        raise SystemExit(f"CHKOBBA_TEST_DATABASE_URL points at {host}: tests empty that database. "
                         "Use a local one, or set CHKOBBA_TEST_DB_REMOTE_OK=1 if it is really a throw-away database.")
    os.environ["DATABASE_URL"] = _TEST_PG
    from models import dbapi as _dbapi
    _c = _dbapi.connect()
    _c.execute("DROP SCHEMA IF EXISTS public CASCADE")
    _c.execute("CREATE SCHEMA public")
    _c.close()
    print(f"\n[tests] Postgres at {host}: schema emptied")
