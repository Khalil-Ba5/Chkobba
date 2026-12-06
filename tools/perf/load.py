"""Load test: N concurrent 1v1 games, two scripted clients each (no browser).

usage: python load.py <port> <label> [games] [seconds] [think_s]
Each client speaks Engine.IO v4 / Socket.IO v5 over a WebSocket, plays a legal
move (from the server's own move list) after think_s +- 30 %, and records the
latency from its emit to the opponent receiving the move. The server's CPU and
memory are sampled every second (Windows process counters).
"""
import ctypes, ctypes.wintypes as wt, http.cookiejar, json, os, random, re, sys, threading, time, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import harness as H
import simple_websocket

PORT = int(sys.argv[1]); LABEL = sys.argv[2]
GAMES = int(sys.argv[3]) if len(sys.argv) > 3 else 100
SECS = int(sys.argv[4]) if len(sys.argv) > 4 else 180
THINK = float(sys.argv[5]) if len(sys.argv) > 5 else 1.5
BASE = f"http://127.0.0.1:{PORT}"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out")
SUIT = {"♦": "DENARI", "♥": "CUPS", "♠": "SWORDS", "♣": "CLUBS"}
RANK = {"A": 1, "2": 2, "3": 3, "4": 4, "5": 5, "6": 6, "7": 7, "J": 9, "Q": 8, "K": 10}
CARD = re.compile(r"(10|[A2-7JQK])([♦♥♠♣])")

LAT, ERR, BYTES = [], [], {"in": 0, "in_msgs": 0, "snap": 0, "snap_n": 0}
SENT = {}          # (room, seat, card) -> emit time
LOCK = threading.Lock()
STOP = threading.Event()


def data(c):
    m = CARD.fullmatch(c.strip())
    return {"suit": SUIT[m.group(2)], "rank": RANK[m.group(1)]}


class Client:
    def __init__(self):
        self.jar = http.cookiejar.CookieJar()
        self.http = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        html = self.http.open(BASE + "/lobby", timeout=30).read().decode("utf-8")
        self.csrf = re.search(r'name="csrf-token" content="([^"]+)"', html).group(1)
        self.room = None; self.seat = None; self.view = None; self.moves = 0
        self.ws = None; self.timer = None

    def post(self, path, body=None):
        req = urllib.request.Request(BASE + path, data=json.dumps(dict(body or {}, _csrf_token=self.csrf)).encode(),
                                     headers={"Content-Type": "application/json"})
        return json.loads(self.http.open(req, timeout=30).read() or b"{}")

    def connect(self):
        cookie = "; ".join(f"{c.name}={c.value}" for c in self.jar)
        self.ws = simple_websocket.Client(f"ws://127.0.0.1:{PORT}/socket.io/?EIO=4&transport=websocket",
                                          headers={"Cookie": cookie}, max_message_size=None)
        threading.Thread(target=self.loop, daemon=True).start()

    def emit(self, name, payload):
        try: self.ws.send("42" + json.dumps([name, payload]))
        except Exception as e: ERR.append("send " + str(e)[:60])

    def loop(self):
        while not STOP.is_set():
            try: m = self.ws.receive(timeout=1)
            except Exception as e:
                if not STOP.is_set(): ERR.append("recv " + str(e)[:60])
                return
            if m is None: continue
            with LOCK: BYTES["in"] += len(m); BYTES["in_msgs"] += 1
            if m[0] == "0": self.ws.send("40")
            elif m == "2": self.ws.send("3")
            elif m.startswith("40"): self.emit("game_join", {"room_id": self.room})
            elif m.startswith("42"):
                arr = json.loads(m[2:])
                self.on(arr[0], arr[1] if len(arr) > 1 and isinstance(arr[1], dict) else {}, len(m))

    def on(self, name, d, size):
        now = time.time() * 1000
        if name in ("card_played", "cards_captured") and d.get("seat") != self.seat:
            card = d.get("card") or d.get("played_card")
            with LOCK:
                t = SENT.pop((self.room, d.get("seat"), card), None)
                if t: LAT.append(now - t)
        elif name == "state_snapshot":
            with LOCK: BYTES["snap"] += size; BYTES["snap_n"] += 1
            self.view = d
            self.seat = d.get("my_seat", self.seat)
            self.maybe_act()
        elif name == "error":
            ERR.append("server " + str(d.get("code")))
        elif name == "round_over":
            threading.Timer(1.0, lambda: self.emit("request_next_round", {"room_id": self.room})).start()

    def maybe_act(self):
        v = self.view or {}
        if v.get("match_over"): return
        if v.get("awaiting_cut_choice") and v.get("is_opening_cutter"):
            self.emit("cut_choice", {"room_id": self.room, "keep": True, "action_id": os.urandom(6).hex(),
                                     "turn_key": (v.get("turn") or {}).get("key")})
            return
        if not v.get("human_is_current") or not v.get("move_buttons"): return
        if self.timer: self.timer.cancel()
        key = (v.get("turn") or {}).get("key")
        btn = random.choice(v["move_buttons"])["label"]
        def act():
            if STOP.is_set(): return
            played, _, rest = btn.partition("→")
            caps = CARD.findall(rest)
            card = played.strip()
            with LOCK: SENT[(self.room, self.seat, card)] = time.time() * 1000
            self.emit("play_card", {"room_id": self.room, "card": data(card),
                                    "captures": [data(r + s) for r, s in caps],
                                    "turn_key": key, "action_id": os.urandom(6).hex()})
            self.moves += 1
        self.timer = threading.Timer(THINK * random.uniform(0.7, 1.3), act)
        self.timer.start()


# ── Server process counters (Windows) ───────────────────────────────────────
class PMC(ctypes.Structure):
    _fields_ = [("cb", wt.DWORD), ("PageFaultCount", wt.DWORD)] + [(n, ctypes.c_size_t) for n in (
        "PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage", "QuotaPagedPoolUsage",
        "QuotaPeakNonPagedPoolUsage", "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage")]


def proc_stats(pid):
    k = ctypes.windll.kernel32
    h = k.OpenProcess(0x1000 | 0x0400 | 0x0010, False, pid)
    c, e, kt, ut = (wt.FILETIME() for _ in range(4))
    k.GetProcessTimes(h, ctypes.byref(c), ctypes.byref(e), ctypes.byref(kt), ctypes.byref(ut))
    pm = PMC(); pm.cb = ctypes.sizeof(PMC)
    ctypes.windll.psapi.GetProcessMemoryInfo(h, ctypes.byref(pm), pm.cb)
    k.CloseHandle(h)
    cpu = ((kt.dwHighDateTime << 32 | kt.dwLowDateTime) + (ut.dwHighDateTime << 32 | ut.dwLowDateTime)) / 1e7
    return cpu, pm.WorkingSetSize / 2**20


def server_pid(srv):
    # ui/app.py runs directly under the venv launcher: take the deepest python child.
    import subprocess
    out = subprocess.run(["powershell", "-NoProfile", "-Command",
                          f"(Get-CimInstance Win32_Process -Filter 'ParentProcessId={srv.p.pid}').ProcessId"],
                         capture_output=True, text=True).stdout.split()
    return int(out[0]) if out else srv.p.pid


def main():
    srv = H.Server(PORT)
    if os.environ.get("PROFILE_SECS"):
        # Same server, started under cProfile (prof_server.py).
        import subprocess
        here = os.path.dirname(os.path.abspath(__file__))
        srv.p = subprocess.Popen([os.path.join(H.PROJECT, "venv", "Scripts", "python.exe"), "-W", "ignore",
                                  os.path.join(here, "prof_server.py"), os.environ["PROFILE_SECS"],
                                  os.path.join(here, "out", f"server_{LABEL}.prof")],
                                 env=srv.env, stdout=open(srv.log, "a"), stderr=subprocess.STDOUT)
        for _ in range(120):
            try: urllib.request.urlopen(f"{BASE}/lobby", timeout=2); break
            except Exception: time.sleep(0.25)
    else:
        srv.start()
    pid = server_pid(srv)
    cpu0, mem0 = proc_stats(pid)
    try:
        clients = []
        t0 = time.time()
        for g in range(GAMES):
            a, b = Client(), Client()
            room = a.post("/api/rooms/invite", {"target_score": 31})["room_id"]
            b.post(f"/api/rooms/{room}/join")
            a.room = b.room = room
            a.connect(); b.connect()
            clients += [a, b]
        setup = time.time() - t0
        print(f"{GAMES} games set up in {setup:.1f}s", flush=True)
        samples = []
        last_cpu, last_t = proc_stats(pid)[0], time.time()
        end = time.time() + SECS
        while time.time() < end:
            time.sleep(1)
            cpu, mem = proc_stats(pid); t = time.time()
            samples.append((round(100 * (cpu - last_cpu) / (t - last_t), 1), round(mem, 1)))
            last_cpu, last_t = cpu, t
        STOP.set()
        moves = sum(c.moves for c in clients)
        cpus = [s[0] for s in samples[5:]] or [0]
        res = {"games": GAMES, "clients": len(clients), "seconds": SECS, "think_s": THINK, "moves": moves,
               "moves_per_s": round(moves / SECS, 1),
               "latency_ms": {"n": len(LAT), "p50": round(H.pct(LAT, 50) or 0, 1), "p95": round(H.pct(LAT, 95) or 0, 1),
                              "p99": round(H.pct(LAT, 99) or 0, 1), "max": round(max(LAT or [0]), 1)},
               "server_cpu_pct": {"mean": round(sum(cpus) / len(cpus), 1), "p95": H.pct(cpus, 95), "max": max(cpus)},
               "server_mem_mb": {"idle": round(mem0, 1), "end": samples[-1][1] if samples else None,
                                 "max": max(s[1] for s in samples) if samples else None},
               "bytes_in_per_client_s": round(BYTES["in"] / len(clients) / SECS),
               "snapshot_avg_bytes": round(BYTES["snap"] / max(1, BYTES["snap_n"])),
               "errors": {e: ERR.count(e) for e in set(ERR)}, "setup_s": round(setup, 1)}
        print(json.dumps(res, ensure_ascii=False), flush=True)
        json.dump(res, open(os.path.join(OUT, f"load_{LABEL}.json"), "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    finally:
        STOP.set(); srv.stop()


if __name__ == "__main__":
    main()
