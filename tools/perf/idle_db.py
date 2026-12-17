"""What the app sends to the database while nobody plays (Neon scale to zero).

usage: python idle_db.py <label> [idle_s] [play_s]

A fresh database on the local Postgres (Docker container chkobba-pg) gets
log_statement = 'all'. The app starts on it; with play_s > 0 two scripted
players first play a 1v1 for play_s and leave (the realistic case: the last
game of the night). Then nobody does anything for idle_s, and every
statement the database received in that time is counted, by kind.

Neon (Free plan) suspends the compute after 5 minutes without activity; a
query (or a new connection) restarts that timer. So "idle" must mean:
no statement at all for > 5 minutes.
Writes tools/perf/out/idle_db_<label>.json.
"""
import collections, json, os, re, subprocess, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import harness as H  # noqa: E402

LABEL = sys.argv[1]
IDLE = float(sys.argv[2]) if len(sys.argv) > 2 else 360
PLAY = float(sys.argv[3]) if len(sys.argv) > 3 else 0
PG = os.environ.get("CHK_PG", "postgresql://chkobba:chkobba@127.0.0.1:54329")
DB = "chkidle"
CONTAINER = os.environ.get("CHK_PG_CONTAINER", "chkobba-pg")


def admin(sql):
    import pg8000.native
    from urllib.parse import urlparse
    u = urlparse(PG)
    c = pg8000.native.Connection(u.username, host=u.hostname, port=u.port, password=u.password, database="postgres")
    for s in sql:
        c.run(s)
    c.close()


def logs_since(t0):
    since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t0))
    p = subprocess.run(["docker", "logs", "--since", since, CONTAINER], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    return (p.stdout + p.stderr).splitlines()


def kind(stmt):
    s = re.sub(r"\s+", " ", stmt.strip())
    s = re.sub(r"'[^']*'", "?", s)
    s = re.sub(r"\b\d+(\.\d+)?\b", "?", s)
    return s[:110]


def main():
    admin([f"DROP DATABASE IF EXISTS {DB} WITH (FORCE)", f"CREATE DATABASE {DB}",
           f"ALTER DATABASE {DB} SET log_statement = 'all'"])
    port = H.free_port()
    srv = H.Server(port, extra_env={"DATABASE_URL": f"{PG}/{DB}"})
    srv.start()
    try:
        if PLAY:
            sys.argv = ["load.py", str(port), LABEL, "1", "1", "1.0"]
            import load as L
            x, y = L.Client(), L.Client()
            room = x.post("/api/rooms/invite", {"target_score": 31})["room_id"]
            y.post(f"/api/rooms/{room}/join")
            x.room = y.room = room
            x.connect(); y.connect()
            time.sleep(PLAY)
            L.STOP.set()
            for c in (x, y):
                try: c.ws.close()
                except Exception: pass
        time.sleep(15)                                   # the last requests settle
        t0 = time.time()
        time.sleep(IDLE)
        lines = logs_since(t0)
    finally:
        srv.stop()
    stmts = []
    for ln in lines:                                     # only this database logs its statements
        m = re.search(r"LOG:\s+(?:statement|execute [^:]*):\s*(.*)$", ln)
        if m:
            stmts.append(m.group(1))
    by = collections.Counter(kind(s) for s in stmts if not s.startswith(("BEGIN", "COMMIT", "ROLLBACK")))
    res = {"label": LABEL, "idle_s": IDLE, "played_s": PLAY, "statements": sum(by.values()),
           "per_5_min": round(sum(by.values()) * 300 / IDLE, 1), "by_kind": by.most_common(25)}
    print(json.dumps(res, indent=1, ensure_ascii=False))
    os.makedirs(os.path.join(os.path.dirname(os.path.abspath(__file__)), "out"), exist_ok=True)
    json.dump(res, open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "out", f"idle_db_{LABEL}.json"), "w"),
              indent=1, ensure_ascii=False)


if __name__ == "__main__":
    main()
