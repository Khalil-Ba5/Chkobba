"""Deploy overlap: two instances of the app on one database (Render's
zero-downtime deploys). Can a move be undone?

usage: python overlap.py <label> [games] [lease 0|1] [overlap_s] [after_s] [crash|crash-noblip]

1. Instance A starts; N scripted 1v1 games play through a router (a TCP
   proxy whose target can be switched, as Render's load balancer).
2. Instance B starts; the router sends new connections to B. Pages already
   on A stay there (open WebSockets are not moved), so both instances run
   at once for overlap_s. Meanwhile half of the pages lose their
   connection (a network blip) and come back, now on B, while their
   opponent is still on A.
3. A is stopped the way Render stops it (SIGTERM: POST /__test/drain): it
   tells its pages, saves, releases its rooms and exits. Its pages come
   back on B after a random 0.3-3 s.
4. The games go on for after_s on B.

Counted:
- undone moves: a client's move answered "ok" whose card is back in its
  hand in a later state (seen by the client), and saves refused because
  the other instance had a newer copy (both servers' logs);
- room_handoff answers (pages told "Reconnexion…" while A still held the
  game) and how long they waited;
- reconnect time: socket lost -> full state received again;
- moves played after A stopped (the games go on).

CHKOBBA_ROOM_LEASE (lease 0|1) turns the per-room handoff off/on, for the
before/after comparison. Writes tools/perf/out/overlap_<label>.json.
"""
import json, os, random, sys, threading, time, urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import harness as H  # noqa: E402

LABEL = sys.argv[1]
GAMES = int(sys.argv[2]) if len(sys.argv) > 2 else 10
LEASE = sys.argv[3] if len(sys.argv) > 3 else "1"
OVERLAP = float(sys.argv[4]) if len(sys.argv) > 4 else 8
AFTER = float(sys.argv[5]) if len(sys.argv) > 5 else 20
MODE = sys.argv[6] if len(sys.argv) > 6 else ""
CRASH = MODE.startswith("crash")      # A dies (no SIGTERM): nothing released
NOBLIP = "noblip" in MODE             # no page changes instance before A stops
PG = os.environ.get("CHK_PG", "postgresql://chkobba:chkobba@127.0.0.1:54329")
DB = "chkoverlap"
ROUTER = H.free_port()
PA, PB = H.free_port(), H.free_port()
sys.argv = ["load.py", str(ROUTER), LABEL, str(GAMES), "1", "1.2"]
import load as L  # noqa: E402
import simple_websocket  # noqa: E402

STATS = {"undone": [], "handoff": 0, "handoff_wait_ms": [], "reconnect_ms": [], "resync_needed": 0,
         "server_restart": 0, "told_handoff": 0, "acks": {}, "resent": 0, "repeat": 0}
SLOCK = threading.Lock()


def fresh_db():
    import pg8000.native
    from urllib.parse import urlparse
    u = urlparse(PG)
    c = pg8000.native.Connection(u.username, host=u.hostname, port=u.port, password=u.password, database="postgres")
    c.run(f"DROP DATABASE IF EXISTS {DB} WITH (FORCE)")
    c.run(f"CREATE DATABASE {DB}")
    c.close()


class C(L.Client):
    """load.Client that reconnects (with jitter), answers every move, resends
    an unanswered move with the same action id, and notices undone moves."""

    def __init__(self):
        super().__init__()
        self.ack_n = 0; self.pending = None; self.acked = {}   # card -> time acked ok
        self.lost_at = None; self.handoff_at = None; self.alive = True; self.restart_ms = None

    def connect(self):
        cookie = "; ".join(f"{c.name}={c.value}" for c in self.jar)
        try:
            self.ws = simple_websocket.Client(f"ws://127.0.0.1:{ROUTER}/socket.io/?EIO=4&transport=websocket",
                                              headers={"Cookie": cookie}, max_message_size=None)
        except Exception:
            self.lost(); return
        threading.Thread(target=self.loop, daemon=True).start()

    def lost(self, delay=None):
        if L.STOP.is_set() or not self.alive: return
        if self.lost_at is None: self.lost_at = time.time()
        lo, hi = self.restart_ms or (300, 3000)          # what the server's last server_restart asked for
        self.restart_ms = None
        threading.Timer(delay if delay is not None else random.uniform(lo, hi) / 1000, self.connect).start()

    def blip(self):
        """A network blip: the socket dies; the page reconnects (through the router)."""
        try: self.ws.close()
        except Exception: pass

    def loop(self):
        ws = self.ws
        while not L.STOP.is_set():
            try: m = ws.receive(timeout=1)
            except Exception:
                if ws is self.ws: self.lost()
                return
            if m is None: continue
            if m[0] == "0": ws.send("40")
            elif m == "2": ws.send("3")
            elif m.startswith("40"): self.emit("game_join", {"room_id": self.room})
            elif m.startswith("43"):
                i = 2
                while m[i].isdigit(): i += 1
                self.on_ack(int(m[2:i]), json.loads(m[i:])[0] or {})
            elif m.startswith("42"):
                arr = json.loads(m[2:])
                self.on(arr[0], arr[1] if len(arr) > 1 and isinstance(arr[1], dict) else {}, len(m))
            elif m.startswith("41"):
                self.lost()
                return

    def on(self, name, d, size):
        if name == "state_snapshot":
            now = time.time()
            if self.lost_at is not None:
                with SLOCK: STATS["reconnect_ms"].append((now - self.lost_at) * 1000)
                self.lost_at = None
            if self.handoff_at is not None:
                with SLOCK: STATS["handoff_wait_ms"].append((now - self.handoff_at) * 1000)
                self.handoff_at = None
            hand = d.get("human_hand") or []
            moves, scores = d.get("round_moves_played") or 0, d.get("match_scores")
            for card, (t, m0, s0) in list(self.acked.items()):
                if now - t > 10: self.acked.pop(card, None)
                elif s0 != scores or moves < m0 - 2:     # a new round (missed its round_over): dealt again
                    self.acked.pop(card, None)
                elif card in hand:                       # answered "played", now back in the hand
                    with SLOCK: STATS["undone"].append({"card": card, "moves_then": m0, "moves_now": moves})
                    self.acked.pop(card, None)
            p = self.pending
            if p and p.get("resend"):
                if p["card"] in hand and d.get("human_is_current"):
                    p["payload"]["turn_key"] = (d.get("turn") or {}).get("key")
                    p["resend"] = False
                    with SLOCK: STATS["resent"] += 1
                    self.send(p)
                else:
                    self.pending = None
        elif name == "room_handoff":
            with SLOCK: STATS["handoff"] += 1
            if self.handoff_at is None: self.handoff_at = time.time()
            if self.pending: self.pending["resend"] = True
            threading.Timer((d.get("retry_ms") or 500) / 1000, lambda: self.emit("game_join", {"room_id": self.room})).start()
            return
        elif name == "resync_needed":
            with SLOCK: STATS["resync_needed"] += 1
            self.emit("game_join", {"room_id": self.room})
            return
        elif name == "server_restart":
            with SLOCK: STATS["server_restart"] += 1
            if d.get("reason") == "handoff":
                with SLOCK: STATS["told_handoff"] += 1
            self.restart_ms = (d.get("retry_min_ms") or 300, d.get("retry_max_ms") or 3000)
            if self.pending: self.pending["resend"] = True
            return
        elif name == "round_over":
            self.acked.clear()                           # a new deal: the same card may come back
        super().on(name, d, size)

    def send(self, p):
        self.ack_n += 1
        p["ack"] = self.ack_n
        try: self.ws.send(f"42{self.ack_n}" + json.dumps(["play_card", p["payload"]]))
        except Exception: p["resend"] = True

    def on_ack(self, n, res):
        p = self.pending
        if not p or p.get("ack") != n: return
        code = ("repeat" if res.get("repeat") else "ok") if res.get("ok") else res.get("code")
        with SLOCK: STATS["acks"][str(code)] = STATS["acks"].get(str(code), 0) + 1
        if res.get("ok"):
            if res.get("repeat"):
                with SLOCK: STATS["repeat"] += 1
            v = self.view or {}
            self.acked[p["card"]] = (time.time(), (v.get("round_moves_played") or 0) + 1, v.get("match_scores"))
            self.pending = None
        elif res.get("retry"):
            p["resend"] = True
        else:
            self.pending = None

    def maybe_act(self):
        v = self.view or {}
        if self.pending or v.get("match_over"): return
        if v.get("awaiting_cut_choice") and v.get("is_opening_cutter"):
            self.emit("cut_choice", {"room_id": self.room, "keep": True, "action_id": os.urandom(6).hex(),
                                     "turn_key": (v.get("turn") or {}).get("key")})
            return
        if not v.get("human_is_current") or not v.get("move_buttons"): return
        if self.timer: self.timer.cancel()
        key = (v.get("turn") or {}).get("key")
        btn = random.choice(v["move_buttons"])["label"]

        def act():
            if L.STOP.is_set() or self.pending: return
            played, _, rest = btn.partition("→")
            caps = L.CARD.findall(rest)
            card = played.strip()
            with L.LOCK: L.SENT[(self.room, self.seat, card)] = time.time() * 1000
            self.pending = {"card": card, "payload": {"room_id": self.room, "card": L.data(card),
                                                      "captures": [L.data(r + s) for r, s in caps],
                                                      "turn_key": key, "action_id": os.urandom(6).hex()}}
            self.send(self.pending)
            self.moves += 1
        self.timer = threading.Timer(L.THINK * random.uniform(0.7, 1.3), act)
        self.timer.start()


def count(log, text):
    try:
        return sum(1 for line in open(log, encoding="utf-8", errors="replace") if text in line)
    except OSError:
        return None


def refused(log):
    return count(log, "was not saved and will be reloaded")


def main():
    fresh_db()
    env = {"DATABASE_URL": f"{PG}/{DB}", "CHKOBBA_TEST_HOOKS": "1", "CHKOBBA_ROOM_LEASE": LEASE}
    a = H.Server(PA, extra_env=env)
    b = H.Server(PB, extra_env=env)
    for s in (a, b):
        if os.path.exists(s.log): os.remove(s.log)
    router = H.Proxy(ROUTER, PA)
    a.start()
    t = {}
    clients = []
    try:
        for _ in range(GAMES):
            x, y = C(), C()
            room = x.post("/api/rooms/invite", {"target_score": 31})["room_id"]
            y.post(f"/api/rooms/{room}/join")
            x.room = y.room = room
            x.connect(); y.connect()
            clients += [x, y]
        time.sleep(12)                                   # games under way on A
        b.start()                                        # the new instance boots
        router.target = PB                               # the load balancer switches
        t["switch"] = time.time()
        moves_at_switch = sum(c.moves for c in clients)
        for c in ([] if NOBLIP else clients[::2]):       # network blips: back through the router, on B
            c.blip()
        time.sleep(OVERLAP)
        t["drain"] = time.time()
        if CRASH:
            a.stop()
        req = None if CRASH else urllib.request.Request(f"http://127.0.0.1:{PA}/__test/drain", data=b"{}",
                                     headers={"Content-Type": "application/json"})
        try:
            if req: urllib.request.urlopen(req, timeout=5)
        except Exception as e: print("drain:", e)
        moves_at_drain = sum(c.moves for c in clients)
        time.sleep(AFTER)
        L.STOP.set()
        moves_end = sum(c.moves for c in clients)
        lat = [x for x in L.LAT]
        res = {"label": LABEL, "lease": LEASE == "1", "old_instance": "crash" if CRASH else "SIGTERM", "blips": not NOBLIP, "games": GAMES, "overlap_s": OVERLAP, "after_s": AFTER,
               "moves": {"before_switch": moves_at_switch, "during_overlap": moves_at_drain - moves_at_switch,
                         "after_old_stopped": moves_end - moves_at_drain},
               "undone_moves_seen_by_players": len(STATS["undone"]),
               "saves_refused_stale": {"A": refused(a.log), "B": refused(b.log)},
               "rooms_released_by_A": count(a.log, "to the next instance"),
               "resync_needed": STATS["resync_needed"],
               "room_handoff_answers": STATS["handoff"],
               "handoff_wait_ms": {"n": len(STATS["handoff_wait_ms"]),
                                   "p50": round(H.pct(STATS["handoff_wait_ms"], 50) or 0),
                                   "max": round(max(STATS["handoff_wait_ms"] or [0]))},
               "reconnect_ms": {"n": len(STATS["reconnect_ms"]), "p50": round(H.pct(STATS["reconnect_ms"], 50) or 0),
                                "p95": round(H.pct(STATS["reconnect_ms"], 95) or 0),
                                "max": round(max(STATS["reconnect_ms"] or [0]))},
               "moves_resent": STATS["resent"], "resent_already_played": STATS["repeat"],
               "acks": STATS["acks"], "server_restart_told": STATS["server_restart"],
               "pages_moved_by_handoff": STATS["told_handoff"],
               "rooms_given_on_demand": count(a.log, "handed over to the new instance"),
               "move_latency_ms": {"p50": round(H.pct(lat, 50) or 0, 1), "p95": round(H.pct(lat, 95) or 0, 1)},
               "games_still_playing": sum(1 for i in range(0, len(clients), 2)
                                          if clients[i].moves + clients[i + 1].moves > 0)}
        print(json.dumps(res), flush=True)
        os.makedirs(L.OUT, exist_ok=True)
        json.dump(res, open(os.path.join(L.OUT, f"overlap_{LABEL}.json"), "w"), indent=1)
    finally:
        L.STOP.set()
        for c in clients:
            c.alive = False
        a.stop(); b.stop()


if __name__ == "__main__":
    main()
