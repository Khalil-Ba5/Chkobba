"""Does the home art delay the first paint? (REPORT.md "Home art")

    venv/Scripts/python tools/perf/home_paint.py

Loads the home cold, on a throttled phone connection (1.6 Mbit/s, 150 ms) and
on a fast one, with the art and with its files blocked, and prints First
Contentful Paint, Largest Contentful Paint and the time the art is shown.
"""
import json, os, sys, time

sys.path.insert(0, os.path.dirname(__file__))
import harness as H  # noqa: E402

RUNS = 3
PROFILES = {"phone 390x844, 1.6 Mbit/s": (390, 844, True, 150, 200_000),
            "desktop 1920x1080, fast": (1920, 1080, False, 0, -1)}
OBSERVE = """(() => { window.__p = {};
  new PerformanceObserver(l => l.getEntries().forEach(e => { if (e.name === 'first-contentful-paint') __p.fcp = e.startTime; }))
    .observe({type: 'paint', buffered: true});
  new PerformanceObserver(l => l.getEntries().forEach(e => { __p.lcp = e.startTime; __p.lcpEl = (e.element && (e.element.className || e.element.tagName)) || ''; }))
    .observe({type: 'largest-contentful-paint', buffered: true}); })()"""


def one(base, w, h, mobile, lat, bps, block):
    c = H.browser(w=w, h=h, mobile=mobile)
    try:
        H.set_name(c, base, "Perf")
        H.post(c, "/api/first_visit/dismiss")
        c.call("Network.enable"); c.call("Network.clearBrowserCache")
        c.call("Network.setBlockedURLs", urls=["*/img/home/*"] if block else [])
        c.call("Network.emulateNetworkConditions", offline=False, latency=lat, downloadThroughput=bps, uploadThroughput=bps)
        c.call("Page.addScriptToEvaluateOnNewDocument", source=OBSERVE)
        c.call("Page.navigate", url=base + "/")
        t0 = time.time(); art = None
        while time.time() - t0 < 25:
            time.sleep(0.2)
            if art is None and c.js("(document.querySelector('.home-art img')||{}).dataset && document.querySelector('.home-art img').dataset.ready === '1'"):
                art = (time.time() - t0) * 1000
            if art is not None or block:
                if block and time.time() - t0 > 4: break
                if art is not None: break
        time.sleep(1.0)
        p = c.js("JSON.stringify(window.__p)")
        return json.loads(p), art
    finally:
        c.proc.kill()


def main():
    srv = H.Server(H.free_port(), extra_env={"CHKOBBA_RATE_LIMITS": "0"}).start()
    base = f"http://127.0.0.1:{srv.port}"
    try:
        for name, (w, h, mob, lat, bps) in PROFILES.items():
            for block in (False, True):
                rows = [one(base, w, h, mob, lat, bps, block) for _ in range(RUNS)]
                med = lambda xs: sorted(xs)[len(xs) // 2] if xs else float("nan")
                fcp = med([r[0].get("fcp", float("nan")) for r in rows]); lcp = med([r[0].get("lcp", float("nan")) for r in rows])
                art = med([r[1] for r in rows if r[1]])
                print(f"{name:28s} art {'blocked' if block else 'loaded '}: FCP {fcp:6.0f} ms  LCP {lcp:6.0f} ms  art shown {art:6.0f} ms" if not block else
                      f"{name:28s} art blocked: FCP {fcp:6.0f} ms  LCP {lcp:6.0f} ms", flush=True)
    finally:
        srv.stop(); H.cleanup(); sys.stdout.flush(); os._exit(0)


if __name__ == "__main__":
    main()
