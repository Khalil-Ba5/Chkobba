"""Test harness: app server, Chrome/Edge over CDP, throttling, a lossy proxy.

Used by perf.py (animation frames), online.py (latency + scenarios) and
load.py. Nothing here touches the project except starting ui/app.py.
"""
import asyncio, base64, json, os, random, socket, subprocess, sys, tempfile, threading, time, urllib.request

# The repository root (tools/perf/../..); the venv there runs the app.
PROJECT = os.environ.get("CHK_PROJECT", os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.append(os.path.join(PROJECT, "venv", "Lib", "site-packages"))
import simple_websocket  # noqa: E402

CHROME = os.environ.get("CHROME", r"C:\Program Files\Google\Chrome\Application\chrome.exe")
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
PROCS = []
import atexit
atexit.register(lambda: cleanup())


# ── App server ──────────────────────────────────────────────────────────────
class Server:
    def __init__(self, port, db=None, extra_env=None):
        self.port = port
        self.db = db or os.path.join(tempfile.mkdtemp(), "h.db")
        self.env = dict(os.environ, PORT=str(port), HOST="127.0.0.1", SECRET_KEY="harness",
                        CHKOBBA_DB_PATH=self.db, PYTHONUNBUFFERED="1", **(extra_env or {}))
        self.log = os.path.join(tempfile.gettempdir(), f"harness_{port}.log")
        self.p = None

    def start(self):
        root = os.environ.get("CHK_APP_ROOT", PROJECT)
        self.p = subprocess.Popen([os.path.join(PROJECT, "venv", "Scripts", "python.exe"), "-W", "ignore",
                                   os.path.join(root, "ui", "app.py")],
                                  env=self.env, stdout=open(self.log, "a"), stderr=subprocess.STDOUT)
        for _ in range(120):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{self.port}/lobby", timeout=2); return self
            except Exception:
                time.sleep(0.25)
        raise RuntimeError("server did not start")

    def stop(self):
        if self.p:
            subprocess.run(["taskkill", "/PID", str(self.p.pid), "/T", "/F"], capture_output=True)
            self.p.wait(); self.p = None

    def pid(self):
        return self.p.pid if self.p else None


# ── CDP ─────────────────────────────────────────────────────────────────────
class CDP:
    def __init__(self, url):
        self.ws = simple_websocket.Client(url, max_message_size=None)
        self.i = 0; self.log = []; self.events = []; self.lock = threading.Lock()

    def _handle(self, m):
        meth = m.get("method")
        if meth == "Runtime.exceptionThrown":
            d = m["params"]["exceptionDetails"]
            self.log.append("EXC " + str(d.get("exception", {}).get("description", d.get("text")))[:400])
        elif meth == "Runtime.consoleAPICalled" and m["params"]["type"] in ("error", "warning"):
            txt = " ".join(str(a.get("value", a.get("description"))) for a in m["params"]["args"])[:400]
            self.log.append(m["params"]["type"].upper() + " " + txt)
        if meth:
            self.events.append(m)

    def call(self, method, timeout=120, **params):
        with self.lock:
            self.i += 1; my = self.i
            self.ws.send(json.dumps({"id": my, "method": method, "params": params}))
            while True:
                m = json.loads(self.ws.receive(timeout=timeout))
                if m.get("id") == my:
                    if "error" in m: raise RuntimeError(f"{method}: {m['error']}")
                    return m.get("result", {})
                self._handle(m)

    def pump(self, secs=0.0):
        """Read pending events for up to secs."""
        end = time.time() + secs
        with self.lock:
            while True:
                left = end - time.time()
                try:
                    raw = self.ws.receive(timeout=max(0.01, left))
                except Exception:
                    raw = None
                if raw: self._handle(json.loads(raw))
                if time.time() >= end: break

    def js(self, expr, timeout=120):
        r = self.call("Runtime.evaluate", timeout=timeout, expression=expr, returnByValue=True, awaitPromise=True)
        if "exceptionDetails" in r: raise RuntimeError(str(r["exceptionDetails"])[:600])
        return r["result"].get("value")

    def shot(self, path):
        open(path, "wb").write(base64.b64decode(self.call("Page.captureScreenshot")["data"]))


def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


def browser(kind="chrome", headless=True, w=1366, h=768, mobile=False, gpu=True, extra=()):
    port = free_port()
    exe = CHROME if kind == "chrome" else EDGE
    args = [exe, f"--remote-debugging-port={port}", "--remote-allow-origins=*", "--no-first-run",
            "--no-default-browser-check", "--disable-extensions", "--mute-audio",
            "--autoplay-policy=no-user-gesture-required",
            # Keep timers and rAF running in background windows (two clients side by side).
            "--disable-background-timer-throttling", "--disable-renderer-backgrounding",
            "--disable-backgrounding-occluded-windows",
            "--user-data-dir=" + tempfile.mkdtemp(), f"--window-size={w},{h}", *extra, "about:blank"]
    if headless: args.insert(1, "--headless=new")
    if not gpu: args.insert(1, "--disable-gpu")
    b = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    PROCS.append(b)
    for _ in range(80):
        try:
            tabs = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=2))
            page = [t for t in tabs if t["type"] == "page"][0]; break
        except Exception:
            time.sleep(0.25)
    c = CDP(page["webSocketDebuggerUrl"])
    c.call("Runtime.enable"); c.call("Page.enable")
    c.call("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=1, mobile=mobile)
    if mobile: c.call("Emulation.setTouchEmulationEnabled", enabled=True, maxTouchPoints=5)
    c.proc = b; c.port = port
    return c


def cleanup():
    for p in PROCS:
        subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)


def go(c, base, path, wait=1.5):
    """Navigate, wait until the new page has loaded (slow networks), then `wait` s."""
    c.call("Page.navigate", url=base + path)
    time.sleep(0.2)
    end = time.time() + 60
    while time.time() < end:
        try:
            if c.js("document.readyState==='complete'&&!!document.querySelector('meta[name=csrf-token]')", timeout=10):
                break
        except Exception:
            pass
        time.sleep(0.2)
    time.sleep(wait)


def post(c, url, body="{}"):
    return c.js("fetch('%s',{method:'POST',headers:{'Content-Type':'application/json'},"
                "body:JSON.stringify(Object.assign({_csrf_token:document.querySelector('meta[name=csrf-token]').content},%s))})"
                ".then(r=>r.text())" % (url, body))


def set_name(c, base, name):
    go(c, base, "/lobby", 1.2)
    post(c, "/api/profile/name", "{name:%s}" % json.dumps(name))


def start_online(a, b, base, target=11):
    """A invites, B joins; returns the room id with both pages on /play/<room>."""
    go(a, base, "/lobby", 1.0)
    room = json.loads(post(a, "/api/rooms/invite", "{target_score:%d}" % target))["room_id"]
    go(a, base, "/play/" + room, 1.5)
    post(b, "/api/rooms/%s/join" % room)
    go(b, base, "/play/" + room, 1.0)
    return room


# ── Lossy, slow TCP proxy (WebSocket traffic included) ──────────────────────
class Proxy:
    """Adds one-way delay `lat_ms/2` per direction plus jitter; with `loss`,
    a share of chunks is held back as a TCP retransmit would (RTO 200–400 ms),
    keeping order (head-of-line blocking, as on a real lossy link)."""

    def __init__(self, listen, target, lat_ms=0, jitter_ms=0, loss=0.0):
        self.listen, self.target = listen, target
        self.lat, self.jit, self.loss = lat_ms / 2000.0, jitter_ms / 1000.0, loss
        self.down_until = 0.0; self.conns = set(); self.block_ws = False
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True).start()
        asyncio.run_coroutine_threadsafe(self._serve(), self.loop).result()

    def down(self, secs):
        """The link dies for secs: open connections stall silently (no FIN, no
        RST; bytes are delivered when it comes back, as TCP resends them) and
        new connections are refused."""
        self.down_until = time.time() + secs

    def cut(self):
        """A network switch (Wi-Fi to 4G): every open connection dies at once
        (RST); the page must open new ones."""
        def _abort():
            for w in list(self.conns):
                try: w.transport.abort()
                except Exception: pass
            self.conns.clear()
        self.loop.call_soon_threadsafe(_abort)

    def is_down(self):
        return time.time() < self.down_until

    def set(self, lat_ms=None, loss=None, jitter_ms=None):
        if lat_ms is not None: self.lat = lat_ms / 2000.0
        if loss is not None: self.loss = loss
        if jitter_ms is not None: self.jit = jitter_ms / 1000.0

    async def _serve(self):
        self.srv = await asyncio.start_server(self._conn, "127.0.0.1", self.listen)

    async def _pipe(self, r, w):
        q = asyncio.Queue(); last = [0.0]

        async def reader():
            try:
                while True:
                    data = await r.read(65536)
                    if not data: break
                    now = self.loop.time()
                    due = now + self.lat + random.uniform(0, self.jit)
                    if self.loss and random.random() < self.loss:
                        due += random.uniform(0.2, 0.4)
                    if self.is_down():          # held, then resent when the link is back (TCP)
                        due = max(due, self.down_until + self.loop.time() - time.time())
                    due = max(due, last[0]); last[0] = due      # keep order
                    await q.put((due, data))
            finally:
                await q.put((0, None))

        async def writer():
            try:
                while True:
                    due, data = await q.get()
                    if data is None: break
                    d = due - self.loop.time()
                    if d > 0: await asyncio.sleep(d)
                    w.write(data); await w.drain()
            except Exception:
                pass
            finally:
                try: w.close()
                except Exception: pass

        await asyncio.gather(reader(), writer())

    async def _conn(self, cr, cw):
        if self.is_down():
            cw.close(); return
        first = b""
        if self.block_ws:                       # a network that lets no WebSocket through
            try: first = await cr.read(65536)
            except Exception: first = b""
            if b"transport=websocket" in first.split(b"\r\n", 1)[0]:
                cw.transport.abort(); return
        try:
            sr, sw = await asyncio.open_connection("127.0.0.1", self.target)
        except Exception:
            cw.close(); return
        if first:
            sw.write(first)
        self.conns.add(cw); self.conns.add(sw)
        try:
            await asyncio.gather(self._pipe(cr, sw), self._pipe(sr, cw), return_exceptions=True)
        finally:
            self.conns.discard(cw); self.conns.discard(sw)


def pct(xs, p):
    xs = sorted(xs)
    if not xs: return None
    k = (len(xs) - 1) * p / 100.0
    f = int(k); c = min(f + 1, len(xs) - 1)
    return xs[f] + (xs[c] - xs[f]) * (k - f)
