"""Runs before any test module is imported: every test uses a throw-away
database, never the real chkobba_games.db (engine.persistence reads the path
once, at first import, so this must happen before anything imports it)."""
import os
import tempfile
from pathlib import Path

_TMP = tempfile.mkdtemp(prefix="chkobba-test-")
os.environ["CHKOBBA_DB_PATH"] = str(Path(_TMP) / "test.db")
os.environ.setdefault("SECRET_KEY", "test-secret")
os.environ.pop("REDIS_URL", None)
