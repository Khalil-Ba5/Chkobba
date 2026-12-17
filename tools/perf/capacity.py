"""Capacity (Part 5 of connection hardening): where does one Render-sized
instance stop being smooth?

usage: python capacity.py <label> [think_s] [step_s] [steps...]
  env CAP_CPUS (default 0.5), CAP_SOLO (share of games against the computer,
  default 0), CAP_DIFF (its level, default hard), CAP_IMAGE (default chkobba-capacity)

The app runs in Docker as Render runs it (capacity.Dockerfile: python
serve.py, one process) with --cpus 0.5 --memory 512m, on Postgres (the
chkobba-pg container, a fresh database "chkcap"). Scripted 1v1 games
(load.py's clients: think_s +- 30 % per move, a legal move from the server's
list) are added step by step and keep playing; each step is measured for
step_s seconds after a 10 s settle:
- move latency: a player's emit -> the opponent receives the move (p50/p95);
- event-loop lag felt by a player: a separate socket asks 'clock_sync' (no
  database) every 100 ms; its answer time minus the idle answer time;
- the server's own lag probe (conn_samples, one row a minute: lag max/p95);
- the container's CPU and memory (docker stats).
The run stops after two steps in a row with the server's lag > 100 ms or
move p95 > 300 ms.
The load clients run outside the container, so they do not use its CPU.
Writes tools/perf/out/capacity_<label>.json.
"""
import json, os, subprocess, sys, threading, time, urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
LABEL = sys.argv[1] if len(sys.argv) > 1 else "run"
THINK = float(sys.argv[2]) if len(sys.argv) > 2 else 3.0
STEP_S = int(sys.argv[3]) if len(sys.argv) > 3 else 60
STEPS = [int(x) for x in sys.argv[4:]] or [10, 25, 50, 75, 100, 150, 200, 300, 400]
APP = 58000
sys.argv = ["load.py", str(APP), "cap", "0", "0", str(THINK)]
import load as L  # noqa: E402
import simple_websocket  # noqa: E402

H = L.H
IMAGE, NAME = os.environ.get("CAP_IMAGE", "chkobba-capacity"), "chkobba-cap"
PG_USER = PG_PASS = "chkobba"
PG_PORT = 54329
DB = "chkcap"
LAG_MS, P95_MS = 100.0, 300.0
CPUS = os.environ.get("CAP_CPUS", "0.5")
SOLO = float(os.environ.get("CAP_SOLO", "0"))
DIFF = os.environ.get("CAP_DIFF", "hard")


def sh(*a, check=True):
    r = subprocess.run(list(a), capture_output=True, text=True)
    if check and r.returncode:
        raise RuntimeError(f"{a[:3]}: {r.stderr.strip()[:300]}")
    return r.stdout.strip()


def pg():
    import pg8000.native
    return pg8000.native.Connection(PG_USER, host="127.0.0.1", port=PG_PORT, password=PG_PASS, database="postgres")


def fresh_db():
    c = pg()
    c.run(f"DROP DATABASE IF EXISTS {DB} WITH (FORCE)")
    c.run(f"CREATE DATABASE {DB}")
    c.close()


def server_lag(t0, t1):
    import pg8000.native
    c = pg8000.native.Connection(PG_USER, host="127.0.0.1", port=PG_PORT, password=PG_PASS, database=DB)
    try:
        rows = c.run("SELECT lag_max_ms, lag_p95_ms FROM conn_samples WHERE ts >= :a AND ts <= :b", a=t0, b=t1 + 61)
    finally:
        c.close()
    mx = [r[0] for r in rows if r[0] is not None]
    p95 = [r[1] for r in rows if r[1] is not None]
    return {"minutes": len(rows), "max": max(mx) if mx else None, "p95_worst": max(p95) if p95 else None}


def start_container():
    sh("docker", "rm", "-f", NAME, check=False)
    sh("docker", "run", "-d", "--name", NAME, "--cpus", CPUS, "--memory", "512m", "--memory-swap", "512m",
       "-p", f"{APP}:8000",
       "-e", f"DATABASE_URL=postgresql://{PG_USER}:{PG_PASS}@host.docker.internal:{PG_PORT}/{DB}?sslmode=disable",
       "-e", "SECRET_KEY=capacity", IMAGE)
    for _ in range(240):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{APP}/lobby", timeout=2)
            return
        except Exception:
            time.sleep(0.5)
    log = sh("docker", "logs", "--tail", "40", NAME, check=False)
    sh("docker", "rm", "-f", NAME, check=False)
    raise RuntimeError("the container did not answer:\n" + log)


class Stats(threading.Thread):
    """docker stats every ~2 s: CPU % (of one core; 50 = the whole 0.5 CPU) and memory MB."""
    def __init__(self):
        super().__init__(daemon=True)
        self.rows, self.stop = [], threading.Event()

    def run(self):
        while not self.stop.is_set():
            out = sh("docker", "stats", "--no-stream", "--format", "{{.CPUPerc}};{{.MemUsage}}", NAME, check=False)
            try:
                cpu, mem = out.split(";")
                m = mem.split("/")[0].strip()
                mb = float(m[:-3]) * (1024 if m.endswith("GiB") else 1) if m.endswith("iB") else float(m[:-1]) / 1e6
                self.rows.append((time.time(), float(cpu.rstrip("%")), mb))
            except Exception:
                pass

    def window(self, t0, t1):
        r = [x for x in self.rows if t0 <= x[0] <= t1]
        cpu = [x[1] for x in r] or [0]
        return {"cpu_mean": round(sum(cpu) / len(cpu), 1), "cpu_max": max(cpu),
                "mem_max_mb": round(max([x[2] for x in r] or [0]), 1)}


class Pinger:
    """clock_sync every 100 ms over its own socket: how late the answer comes."""
    def __init__(self, client):
        cookie = "; ".join(f"{c.name}={c.value}" for c in client.jar)
        self.ws = simple_websocket.Client(f"ws://127.0.0.1:{APP}/socket.io/?EIO=4&transport=websocket",
                                          headers={"Cookie": cookie}, max_message_size=None)
        self.sent, self.rtt, self.n, self.ready = {}, [], 0, threading.Event()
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
        self.ready.wait(30)
        while not L.STOP.is_set():
            self.n += 1
            self.sent[self.n] = time.time()
            try: self.ws.send(f"42{self.n}" + json.dumps(["clock_sync", {}]))
            except Exception: return
            time.sleep(0.1)

    def window(self, t0, t1):
        return [r for t, r in self.rtt if t0 <= t <= t1]


def solo_client():
    """A player against the computer (the home page's form), over the socket:
    the server commits the computer's move itself while a page is connected."""
    import re, urllib.parse
    c = L.Client()
    body = urllib.parse.urlencode({"_csrf_token": c.csrf, "target_score": 31,
                                   "opening_mode": "alternate", "bot_difficulty": DIFF}).encode()
    html = c.http.open(urllib.request.Request(L.BASE + "/start", data=body), timeout=30).read().decode("utf-8")
    m = re.search(r'"room_id":\s*"([0-9a-f]{8,})"', html)
    if not m:
        raise RuntimeError("no solo room in the page after /start")
    c.room = m.group(1)
    c.connect()
    return c


def main():
    fresh_db()
    start_container()
    stats = Stats(); stats.start()
    pinger = Pinger(L.Client())
    time.sleep(8)
    base = H.pct([r for _t, r in pinger.rtt], 50) or 0
    idle = stats.window(time.time() - 8, time.time())
    res = {"label": LABEL, "think_s": THINK, "step_s": STEP_S, "limits": f"--cpus {CPUS} --memory 512m", "solo_share": SOLO, "solo_level": DIFF,
           "ping_idle_ms": round(base, 1), "idle": idle, "steps": []}
    clients, solos, over = [], [], 0
    try:
        for games in STEPS:
            t_setup = time.time()
            n_solo = round(games * SOLO)
            while len(clients) < (games - n_solo) * 2:
                a, b = L.Client(), L.Client()
                room = a.post("/api/rooms/invite", {"target_score": 61})["room_id"]
                b.post(f"/api/rooms/{room}/join")
                a.room = b.room = room
                a.connect(); b.connect()
                clients += [a, b]
            while len(solos) < n_solo:
                solos.append(solo_client())
            setup = time.time() - t_setup
            time.sleep(10)
            with L.LOCK: L.LAT.clear()
            e0 = len(L.ERR)
            m0, t0 = sum(c.moves for c in clients), time.time()
            s0 = sum(c.moves for c in solos)
            time.sleep(STEP_S)
            t1 = time.time()
            with L.LOCK: lat = list(L.LAT)
            ping = pinger.window(t0, t1)
            lag = [max(0.0, p - base) for p in ping]
            errs = L.ERR[e0:]
            solo_mps = (sum(c.moves for c in solos) - s0) / (t1 - t0)
            step = {"games": games, "vs_computer": n_solo, "players": (games - n_solo) * 2 + n_solo,
                    "setup_s": round(setup, 1),
                    "moves_per_s": round((sum(c.moves for c in clients) - m0) / (t1 - t0) + 2 * solo_mps, 1),
                    "computer_moves_per_s": round(solo_mps, 1),
                    "move_ms": {"n": len(lat), "p50": round(H.pct(lat, 50) or 0), "p95": round(H.pct(lat, 95) or 0),
                                "max": round(max(lat or [0]))},
                    "loop_lag_ms": {"n": len(ping), "p95": round(H.pct(lag, 95) or 0), "max": round(max(lag or [0])),
                                    "unanswered": sum(1 for t in list(pinger.sent.values()) if t0 <= t <= t1 - 3)},
                    "server_lag_ms": server_lag(t0, t1),
                    **stats.window(t0, t1),
                    "errors": {e: errs.count(e) for e in set(errs)}}
            res["steps"].append(step)
            print(json.dumps(step), flush=True)
            os.makedirs(L.OUT, exist_ok=True)
            json.dump(res, open(os.path.join(L.OUT, f"capacity_{LABEL}.json"), "w"), indent=1)
            # The server's own probe decides: the pinger runs in this busy client process.
            if (step["server_lag_ms"]["max"] or 0) > LAG_MS or step["move_ms"]["p95"] > P95_MS:
                over += 1
                if over >= 2: break                      # two steps in a row over a limit
            else:
                over = 0
    finally:
        L.STOP.set(); stats.stop.set()
        res["container_log_tail"] = sh("docker", "logs", "--tail", "15", NAME, check=False)[-2000:]
        json.dump(res, open(os.path.join(L.OUT, f"capacity_{LABEL}.json"), "w"), indent=1)
        sh("docker", "rm", "-f", NAME, check=False)


if __name__ == "__main__":
    main()
