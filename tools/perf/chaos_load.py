"""Chaos test 8: 150 pages lose their connection at once and come back within
2 s (a mobile network hiccup, a proxy restart). All must be back in their
game, with its full state, within 10 s; the games go on.

usage: python chaos_load.py <label> [games] [spread_s] [db: sqlite|pg]

75 scripted 1v1 games (150 sockets, overlap.py's clients: they answer every
move, resend an unanswered one with the same action id, and reconnect after
the delay asked) play through one router (harness.Proxy) to one server.
Then the router drops every connection at once; each client reconnects after
a random 0..spread_s. Measured per client: socket lost -> game state again.
Also the event-loop lag while they come back (the 'lag' sample the server
reports) and moves per minute before and after.
Writes tools/perf/out/chaos_load_<label>.json.
"""
import json, os, random, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
LABEL = sys.argv[1] if len(sys.argv) > 1 else "run"
GAMES = int(sys.argv[2]) if len(sys.argv) > 2 else 75
SPREAD = float(sys.argv[3]) if len(sys.argv) > 3 else 2.0
DBK = sys.argv[4] if len(sys.argv) > 4 else "pg"
sys.argv = ["overlap.py", "chaos8", str(GAMES), "1", "0", "0"]
import overlap as O  # noqa: E402

H, L = O.H, O.L


def main():
    env = {"CHKOBBA_TEST_HOOKS": "1"}
    if DBK == "pg":
        O.fresh_db()
        env["DATABASE_URL"] = f"{O.PG}/{O.DB}"
    srv = H.Server(O.PA, extra_env=env)
    router = H.Proxy(O.ROUTER, O.PA)
    srv.start()
    clients = []
    try:
        for _ in range(GAMES):
            x, y = O.C(), O.C()
            room = x.post("/api/rooms/invite", {"target_score": 31})["room_id"]
            y.post(f"/api/rooms/{room}/join")
            x.room = y.room = room
            x.connect(); y.connect()
            clients += [x, y]
        time.sleep(20)                                    # all games under way
        m0, t0 = sum(c.moves for c in clients), time.time()
        time.sleep(15)
        before = (sum(c.moves for c in clients) - m0) * 60 / (time.time() - t0)
        O.STATS["reconnect_ms"].clear()
        for c in clients:
            c.restart_ms = (0, SPREAD * 1000)             # each comes back within SPREAD s
        t_cut = time.time()
        router.cut()
        deadline = t_cut + 30
        while time.time() < deadline and len(O.STATS["reconnect_ms"]) < len(clients):
            time.sleep(0.2)
        back = sorted(O.STATS["reconnect_ms"])
        m1, t1 = sum(c.moves for c in clients), time.time()
        time.sleep(15)
        after = (sum(c.moves for c in clients) - m1) * 60 / (time.time() - t1)
        L.STOP.set()
        log = open(srv.log, encoding="utf-8", errors="replace").read()
        res = {"label": LABEL, "games": GAMES, "sockets": len(clients), "spread_s": SPREAD, "db": DBK,
               "back": len(back), "back_within_10s": sum(1 for x in back if x <= 10000),
               "reconnect_ms": {"p50": round(H.pct(back, 50) or 0), "p95": round(H.pct(back, 95) or 0),
                                "max": round(max(back or [0]))},
               "moves_per_min": {"before": round(before), "after": round(after)},
               "undone_moves_seen": len(O.STATS["undone"]), "acks": O.STATS["acks"],
               "server_tracebacks": log.count("Traceback")}
        res["ok"] = res["back_within_10s"] == len(clients) and after > 0.5 * before and not res["undone_moves_seen"]
        print(json.dumps(res), flush=True)
        os.makedirs(L.OUT, exist_ok=True)
        json.dump(res, open(os.path.join(L.OUT, f"chaos_load_{LABEL}.json"), "w"), indent=1)
    finally:
        L.STOP.set()
        for c in clients:
            c.alive = False
        srv.stop()


if __name__ == "__main__":
    random.seed()
    main()
