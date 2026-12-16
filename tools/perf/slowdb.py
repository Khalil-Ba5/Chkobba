"""Slow database: does a slow Postgres freeze the whole server, or one game?

usage: python slowdb.py <label> [db_rtt_ms] [games] [seconds] [outage_s]

The app runs on Postgres (the local test container, a database of its own,
"chkperf") through harness.Proxy. Games are set up and their sockets
connected at full speed; then every round trip to the database takes
db_rtt_ms (default 2000), or, with outage_s, the database stops answering
for that long. Meanwhile:

- N scripted 1v1 games play on (load.py's clients, 1.5 s per move);
- a "pinger" socket asks the server's clock ('clock_sync', which touches no
  database) every 100 ms: how late it is answered is the event-loop lag that
  every player feels. One frozen game shows in the move latency; a frozen
  server shows in the pinger.

Prints JSON and writes tools/perf/out/slowdb_<label>.json.
"""
import json, os, sys, threading, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import harness as H  # noqa: E402

LABEL = sys.argv[1]
RTT = int(sys.argv[2]) if len(sys.argv) > 2 else 2000
GAMES = int(sys.argv[3]) if len(sys.argv) > 3 else 10
SECS = int(sys.argv[4]) if len(sys.argv) > 4 else 60
OUTAGE = int(sys.argv[5]) if len(sys.argv) > 5 else 0
PG = os.environ.get("CHK_PG", "postgresql://chkobba:chkobba@127.0.0.1:54329")
DB = "chkperf"
APP_PORT = H.free_port()
sys.argv = ["load.py", str(APP_PORT), LABEL, str(GAMES), str(SECS), "1.5"]
import load as L  # noqa: E402  (reads its settings from sys.argv)
import simple_websocket  # noqa: E402


def fresh_db():
    import pg8000.native
    from urllib.parse import urlparse
    u = urlparse(PG)
    c = pg8000.native.Connection(u.username, host=u.hostname, port=u.port, password=u.password, database="postgres")
    c.run(f"DROP DATABASE IF EXISTS {DB} WITH (FORCE)")
    c.run(f"CREATE DATABASE {DB}")
    c.close()


class Pinger:
    def __init__(self, client):
        cookie = "; ".join(f"{c.name}={c.value}" for c in client.jar)
        self.ws = simple_websocket.Client(f"ws://127.0.0.1:{APP_PORT}/socket.io/?EIO=4&transport=websocket",
                                          headers={"Cookie": cookie}, max_message_size=None)
        self.sent, self.rtt, self.n = {}, [], 0
        self.ready = threading.Event()
        threading.Thread(target=self.loop, daemon=True).start()
        threading.Thread(target=self.tick, daemon=True).start()

    def loop(self):
        while not L.STOP.is_set():
            try: m = self.ws.receive(timeout=1)
            except Exception: return
            if m is None: continue
            if m[0] == "0": self.ws.send("40")
            elif m == "2": self.ws.send("3")
            elif m.startswith("40"): self.ready.set()
            elif m.startswith("43"):
                i = 2
                while m[i].isdigit(): i += 1
                t = self.sent.pop(int(m[2:i]), None)
                if t: self.rtt.append((time.time(), (time.time() - t) * 1000))

    def tick(self):
        self.ready.wait(20)
        while not L.STOP.is_set():
            self.n += 1
            self.sent[self.n] = time.time()
            try: self.ws.send(f"42{self.n}" + json.dumps(["clock_sync", {}]))
            except Exception: return
            time.sleep(0.1)


def main():
    fresh_db()
    proxy = H.Proxy(H.free_port(), int(PG.rsplit(":", 1)[1]), lat_ms=0)
    srv = H.Server(APP_PORT, extra_env={"DATABASE_URL": f"postgresql://chkobba:chkobba@127.0.0.1:{proxy.listen}/{DB}",
                                        "CHKOBBA_TEST_HOOKS": "1"})
    srv.start()
    try:
        clients = []
        for _ in range(GAMES):
            a, b = L.Client(), L.Client()
            room = a.post("/api/rooms/invite", {"target_score": 31})["room_id"]
            b.post(f"/api/rooms/{room}/join")
            a.room = b.room = room
            a.connect(); b.connect()
            clients += [a, b]
        pinger = Pinger(L.Client())
        time.sleep(6)                                    # games start (countdown), pinger connects
        base = [r for _t, r in pinger.rtt]
        L.LAT.clear()
        t_slow = time.time()
        if OUTAGE:
            proxy.down(OUTAGE)
        else:
            proxy.set(lat_ms=RTT)
        time.sleep(SECS)
        L.STOP.set()
        lag = [r for t, r in pinger.rtt if t >= t_slow]
        unanswered = sum(1 for t in pinger.sent.values() if t >= t_slow and time.time() - t > 3)
        res = {"label": LABEL, "db_rtt_ms": RTT if not OUTAGE else None, "db_outage_s": OUTAGE or None,
               "games": GAMES, "seconds": SECS,
               "ping_before_ms": {"p50": round(H.pct(base, 50) or 0, 1), "max": round(max(base or [0]), 1)},
               "ping_ms": {"n": len(lag), "p50": round(H.pct(lag, 50) or 0, 1), "p95": round(H.pct(lag, 95) or 0, 1),
                           "max": round(max(lag or [0]), 1), "unanswered": unanswered},
               "moves": sum(c.moves for c in clients),
               "move_latency_ms": {"n": len(L.LAT), "p50": round(H.pct(L.LAT, 50) or 0, 1),
                                   "p95": round(H.pct(L.LAT, 95) or 0, 1), "max": round(max(L.LAT or [0]), 1)},
               "errors": {e: L.ERR.count(e) for e in set(L.ERR)}}
        print(json.dumps(res), flush=True)
        os.makedirs(L.OUT, exist_ok=True)
        json.dump(res, open(os.path.join(L.OUT, f"slowdb_{LABEL}.json"), "w"), indent=1)
    finally:
        L.STOP.set(); srv.stop()


if __name__ == "__main__":
    main()
