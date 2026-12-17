"""One database API for SQLite (local development, tests) and Postgres (production).

Which one: ``DATABASE_URL`` (postgres:// or postgresql://) selects Postgres;
without it the app uses the SQLite file ``DB_PATH`` (``CHKOBBA_DB_PATH``).
On Render (``RENDER`` set) SQLite is refused: nothing goes to local files.

The rest of the code is written against the sqlite3 module's API and SQL
that both databases accept (``?`` placeholders, ``ON CONFLICT``, TEXT times
in ISO-8601). For Postgres, ``connect()`` returns a small wrapper with that
same API, over pg8000 (pure Python: with eventlet its socket I/O is green,
so a slow query never blocks the other players):

- ``conn.execute(sql, params)`` / ``conn.cursor().execute(...)``, rows
  readable by name or by index (``row["id"]``, ``row[0]``, ``dict(row)``),
  ``fetchone`` / ``fetchall`` / iteration, ``rowcount``, ``lastrowid``;
- transactions like the sqlite3 module: an INSERT / UPDATE / DELETE opens
  one if none is open, ``commit()`` / ``rollback()`` end it; DDL outside a
  transaction runs on its own; ``BEGIN IMMEDIATE`` becomes ``BEGIN``;
- the few SQLite-only bits are translated: ``PRAGMA`` is ignored,
  ``INTEGER PRIMARY KEY AUTOINCREMENT`` becomes ``BIGSERIAL PRIMARY KEY``,
  ``ADD COLUMN`` becomes ``ADD COLUMN IF NOT EXISTS``;
- Python booleans are sent as 0 / 1 and datetimes as text, as SQLite
  stores them; NUMERIC results (AVG) come back as float.

Connections are pooled (``close()`` gives one back). Code that needs
something database-specific asks ``is_postgres()`` or uses
``table_exists()`` / ``table_columns()``.
"""
from __future__ import annotations

import datetime as _dt
import logging
import os
from pathlib import Path
import re
import sqlite3
import ssl
import threading
import time
from decimal import Decimal
from urllib.parse import parse_qs, unquote, urlparse

logger = logging.getLogger(__name__)

DatabaseError = (sqlite3.DatabaseError,)       # extended with pg8000's below when it is used


def database_url() -> str:
    return (os.environ.get("DATABASE_URL") or "").strip()


def is_postgres() -> bool:
    return database_url().startswith(("postgres://", "postgresql://"))


def describe() -> str:
    """Where the data lives, for the logs (never the password)."""
    if not is_postgres():
        return f"SQLite {DB_PATH}"
    u = urlparse(database_url())
    return f"Postgres {u.hostname}:{u.port or 5432}/{(u.path or '/').lstrip('/')}"


# ── SQLite ───────────────────────────────────────────────────────────────────

# Local development and tests only (CHKOBBA_DB_PATH, or this file at the repo root).
DB_PATH = Path(os.environ.get("CHKOBBA_DB_PATH") or Path(__file__).resolve().parent.parent / "chkobba_games.db")

_dir_ready = False


def _sqlite_connect() -> sqlite3.Connection:
    global _dir_ready
    if os.environ.get("RENDER"):
        # Production writes nothing to local files: its data is in Postgres only.
        raise RuntimeError("SQLite is not used in production; set DATABASE_URL (docs/DATABASE.md)")
    if not _dir_ready:   # once per process: a page load opens several connections
        DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        _dir_ready = True
    conn = sqlite3.connect(DB_PATH, timeout=15.0)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 15000")
    conn.row_factory = sqlite3.Row
    return conn


# ── Postgres ─────────────────────────────────────────────────────────────────

class Row:
    """A result row: by index, by column name, dict(row), unpacking."""
    __slots__ = ("_k", "_v")

    def __init__(self, keys: dict, values):
        self._k = keys
        self._v = values

    def __getitem__(self, i):
        return self._v[self._k[i]] if isinstance(i, str) else self._v[i]

    def keys(self):
        return list(self._k)

    def __iter__(self):
        return iter(self._v)

    def __len__(self):
        return len(self._v)

    def __eq__(self, other):
        return tuple(self._v) == tuple(other)

    def __repr__(self):
        return "Row(%r)" % dict(zip(self._k, self._v))


def _value_in(v):
    if isinstance(v, bool):
        return int(v)
    if isinstance(v, _dt.datetime):
        return v.isoformat(" ")
    if isinstance(v, _dt.date):
        return v.isoformat()
    return v


def _value_out(v):
    return float(v) if isinstance(v, Decimal) else v


_DML = ("INSERT", "UPDATE", "DELETE", "REPLACE")
_ADD_COLUMN = re.compile(r"\bADD\s+COLUMN\s+(?!IF\s+NOT\s+EXISTS)", re.IGNORECASE)


def _translate(sql: str) -> str:
    if "AUTOINCREMENT" in sql:
        sql = re.sub(r"INTEGER\s+PRIMARY\s+KEY\s+AUTOINCREMENT", "BIGSERIAL PRIMARY KEY", sql, flags=re.IGNORECASE)
    if "ADD" in sql.upper() and "COLUMN" in sql.upper():
        sql = _ADD_COLUMN.sub("ADD COLUMN IF NOT EXISTS ", sql)
    return sql


class PgCursor:
    def __init__(self, conn: "PgConnection"):
        self.connection = conn
        self._rows: list = []
        self._i = 0
        self.rowcount = -1
        self.description = None
        self._inserted = False

    def execute(self, sql: str, params=()):
        self.connection._run(self, sql, params)
        return self

    def executemany(self, sql: str, seq):
        for p in seq:
            self.execute(sql, p)
        return self

    def fetchone(self):
        if self._i >= len(self._rows):
            return None
        r = self._rows[self._i]
        self._i += 1
        return r

    def fetchall(self):
        out = self._rows[self._i:]
        self._i = len(self._rows)
        return out

    def __iter__(self):
        while True:
            r = self.fetchone()
            if r is None:
                return
            yield r

    @property
    def lastrowid(self):
        """The id the last INSERT gave (its table's sequence), like sqlite3's lastrowid."""
        if not self._inserted:
            return None
        cur = self.connection._raw.cursor()
        cur.execute("SELECT lastval()")
        return cur.fetchone()[0]

    def close(self):
        self._rows = []


class PgConnection:
    def __init__(self, raw):
        self._raw = raw
        self._in_tx = False
        self.row_factory = None          # accepted for compatibility; rows always work by name
        self._broken = False

    # sqlite3-style shortcuts
    def execute(self, sql: str, params=()):
        return self.cursor().execute(sql, params)

    def cursor(self):
        return PgCursor(self)

    def _raw_exec(self, sql: str):
        cur = self._raw.cursor()
        cur.execute(sql)
        return cur

    def _run(self, cur: PgCursor, sql: str, params) -> None:
        head = sql.lstrip()[:16].upper()
        cur._rows, cur._i, cur.rowcount, cur.description, cur._inserted = [], 0, -1, None, False
        if head.startswith("PRAGMA"):
            return
        if head.startswith("BEGIN"):
            if not self._in_tx:
                self._raw_exec("BEGIN")
                self._in_tx = True
            return
        if head.startswith(("COMMIT", "END")):
            self.commit()
            return
        if head.startswith("ROLLBACK"):
            self.rollback()
            return
        if head.startswith(_DML) and not self._in_tx:
            self._raw_exec("BEGIN")
            self._in_tx = True
        raw = self._raw.cursor()
        try:
            raw.execute(_translate(sql), tuple(_value_in(v) for v in (params or ())))
        except Exception as e:
            if _is_connection_error(e):
                self._broken = True
            raise
        cur.rowcount = raw.rowcount
        cur._inserted = head.startswith("INSERT")
        if raw.description:
            names = {}
            for i, d in enumerate(raw.description):
                names.setdefault(d[0], i)
            cur.description = raw.description
            cur._rows = [Row(names, [_value_out(v) for v in r]) for r in raw.fetchall()]

    def commit(self):
        if self._in_tx:
            self._in_tx = False
            self._raw_exec("COMMIT")

    def rollback(self):
        if self._in_tx:
            self._in_tx = False
            try:
                self._raw_exec("ROLLBACK")
            except Exception as e:
                if _is_connection_error(e):
                    self._broken = True
                else:
                    raise

    def close(self):
        if self._raw is None:
            return
        try:
            self.rollback()
        except Exception:
            self._broken = True
        _checkin(self._raw, self._broken)
        self._raw = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, *_):
        if exc_type is None:
            self.commit()
        else:
            self.rollback()
        return False


def _is_connection_error(e: Exception) -> bool:
    try:
        import pg8000
        return isinstance(e, (pg8000.InterfaceError, OSError, ssl.SSLError))
    except ImportError:
        return isinstance(e, OSError)


# ── The pool ─────────────────────────────────────────────────────────────────

POOL_IDLE_MAX = 8            # connections kept open between requests
CHECK_AFTER_S = 30.0         # an idle connection is checked before reuse (Neon closes idle ones)

_pool: list[tuple[object, float]] = []
_pool_lock = threading.Lock()
_pool_url = ""


def _connect_params(url: str) -> dict:
    u = urlparse(url)
    q = {k: v[-1] for k, v in parse_qs(u.query).items()}
    host = u.hostname or "localhost"
    mode = (q.get("sslmode") or ("disable" if host in ("localhost", "127.0.0.1", "::1") else "verify-full")).lower()
    ctx = None
    if mode != "disable":
        ctx = ssl.create_default_context()
        if mode in ("require", "prefer", "allow"):           # encrypted, certificate not checked (libpq meaning)
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
    return {
        "user": unquote(u.username or ""), "password": unquote(u.password or "") or None,
        "host": host, "port": u.port or 5432, "database": unquote((u.path or "/").lstrip("/")) or None,
        "ssl_context": ctx, "timeout": 30, "application_name": "chkobba",
    }


def _new_raw():
    import pg8000.dbapi
    global DatabaseError
    pg8000.dbapi.paramstyle = "qmark"            # the app's SQL uses ? placeholders (module-wide in pg8000)
    DatabaseError = (sqlite3.DatabaseError, pg8000.dbapi.DatabaseError)
    raw = pg8000.dbapi.connect(**_connect_params(database_url()))
    raw.autocommit = True
    return raw


def _checkout():
    global _pool_url
    url = database_url()
    with _pool_lock:
        if url != _pool_url:                    # another database (tests): forget the old pool
            old, _pool[:] = list(_pool), []
            _pool_url = url
        else:
            old = []
    for raw, _t in old:
        _close_quietly(raw)
    while True:
        with _pool_lock:
            if not _pool:
                break
            raw, since = _pool.pop()
        if time.monotonic() - since < CHECK_AFTER_S:
            return raw
        try:
            c = raw.cursor()
            c.execute("SELECT 1")
            c.fetchall()
            return raw
        except Exception:
            _close_quietly(raw)
    return _new_raw()


def _checkin(raw, broken: bool) -> None:
    if broken:
        _close_quietly(raw)
        return
    with _pool_lock:
        if len(_pool) < POOL_IDLE_MAX:
            _pool.append((raw, time.monotonic()))
            return
    _close_quietly(raw)


def _close_quietly(raw) -> None:
    try:
        raw.close()
    except Exception:
        pass


def close_idle(max_idle_s: float) -> int:
    """Close pooled connections nobody used for *max_idle_s*: an idle server
    keeps no connection open to the database. Returns how many."""
    now = time.monotonic()
    with _pool_lock:
        old = [(r, t) for r, t in _pool if now - t >= max_idle_s]
        _pool[:] = [(r, t) for r, t in _pool if now - t < max_idle_s]
    for raw, _t in old:
        _close_quietly(raw)
    return len(old)


def reset_pool() -> None:
    """Close every pooled connection (tests, shutdown)."""
    with _pool_lock:
        old, _pool[:] = list(_pool), []
    for raw, _t in old:
        _close_quietly(raw)


# ── Public ───────────────────────────────────────────────────────────────────

def connect():
    """A connection (caller must close): sqlite3.Connection or PgConnection."""
    if is_postgres():
        return PgConnection(_checkout())
    return _sqlite_connect()


def table_exists(conn, name: str) -> bool:
    if isinstance(conn, sqlite3.Connection):
        return conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)).fetchone() is not None
    return conn.execute("SELECT 1 FROM information_schema.tables WHERE table_schema = current_schema() "
                        "AND table_name = ?", (name,)).fetchone() is not None


def table_columns(conn, table: str) -> set[str]:
    """Column names of *table* (empty when there is no such table)."""
    if isinstance(conn, sqlite3.Connection):
        return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
    return {r[0] for r in conn.execute("SELECT column_name FROM information_schema.columns "
                                       "WHERE table_schema = current_schema() AND table_name = ?", (table,))}


def check_production_config() -> None:
    """In production (RENDER set) the data must live in Postgres: refuse to start without DATABASE_URL."""
    if os.environ.get("RENDER") and not is_postgres():
        raise SystemExit(
            "DATABASE_URL is missing (or is not a postgres:// URL). In production the app keeps its data "
            "in Postgres; set DATABASE_URL in the Render dashboard (Environment). See docs/DATABASE.md.")
