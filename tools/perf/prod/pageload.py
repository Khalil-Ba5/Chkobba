"""Page load on production under Chrome's "Fast 4G" preset, 390x844.
Visit 1 (cold): home, then a practice game. Visit 2 (same browser): home, practice game.
Per load: TTFB, FCP, DOMContentLoaded, load, LCP, bytes over the network, and
which card images / sounds came from the cache."""
import json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import prodlib
import harness as H
BASE = prodlib.BASE
FAST4G = dict(offline=False, latency=165, downloadThroughput=9e6 / 8 * 0.9, uploadThroughput=1.5e6 / 8 * 0.9)

PERF = r"""(()=>{const n=performance.getEntriesByType('navigation')[0]||{};
const fcp=(performance.getEntriesByName('first-contentful-paint')[0]||{}).startTime;
return {ttfb:Math.round(n.responseStart), dcl:Math.round(n.domContentLoadedEventEnd), load:Math.round(n.loadEventEnd),
 fcp:fcp&&Math.round(fcp), lcp:window.__lcp&&Math.round(window.__lcp), usable:window.__usable&&Math.round(window.__usable),
 doc_kb:Math.round((n.encodedBodySize||0)/1024)};})()"""
LCP = r"""(function(){try{new PerformanceObserver(function(l){l.getEntries().forEach(function(e){window.__lcp=e.startTime;});})
 .observe({type:'largest-contentful-paint',buffered:true});}catch(e){}
 // Usable: the main button is on screen and the page script that wires it has run (DOMContentLoaded).
 document.addEventListener('DOMContentLoaded',function(){requestAnimationFrame(function(){requestAnimationFrame(function(){
   var b=document.getElementById('find-game-btn'); if(b){var r=b.getBoundingClientRect(); if(r.width&&r.top<innerHeight) window.__usable=performance.now();}
 });});});})();"""


def kind(url, mime):
    u = url.split("?")[0]
    if "/img/court/" in u or "card" in u.rsplit("/", 1)[-1] or u.endswith("oc-card-back.svg"): return "card image"
    if "/sounds/" in u or (mime or "").startswith("audio"): return "sound"
    if (mime or "").startswith("font") or "fonts.g" in u: return "font"
    if u.endswith(".js") or "javascript" in (mime or "") or "/i18n/" in u: return "script"
    if u.endswith(".css") or "css" in (mime or ""): return "css"
    if (mime or "").startswith("image"): return "image"
    if "text/html" in (mime or ""): return "document"
    return "other"


class Rec:
    def __init__(self, c): self.c = c
    def start(self): self.c.events.clear()
    def collect(self):
        self.c.pump(0.2)
        req, res, fin, cache = {}, {}, {}, set()
        for m in self.c.events:
            meth, p = m.get("method"), m.get("params", {})
            if meth == "Network.requestWillBeSent": req[p["requestId"]] = p["request"]["url"]
            elif meth == "Network.responseReceived": res[p["requestId"]] = p["response"]
            elif meth == "Network.loadingFinished": fin[p["requestId"]] = p.get("encodedDataLength", 0)
            elif meth == "Network.requestServedFromCache": cache.add(p["requestId"])
        rows = []
        for rid, url in req.items():
            r = res.get(rid, {})
            cached = rid in cache or r.get("fromDiskCache") or r.get("fromPrefetchCache") or r.get("fromServiceWorker")
            rows.append({"url": url[:110], "kind": kind(url, r.get("mimeType")), "status": r.get("status"),
                         "cached": bool(cached), "net_bytes": 0 if cached else fin.get(rid, 0),
                         "cache_control": (r.get("headers") or {}).get("cache-control") or (r.get("headers") or {}).get("Cache-Control")})
        return rows


def wait_idle(c, quiet=2.0, cap=30):
    """Until no network event for `quiet` s (or cap)."""
    end = time.time() + cap; last = time.time(); n = len(c.events)
    while time.time() < end:
        c.pump(0.25)
        if len(c.events) != n: n = len(c.events); last = time.time()
        elif time.time() - last >= quiet: break


def summary(rows):
    by = {}
    for r in rows:
        b = by.setdefault(r["kind"], {"n": 0, "cached": 0, "kb": 0.0})
        b["n"] += 1; b["cached"] += r["cached"]; b["kb"] += r["net_bytes"] / 1024
    for b in by.values(): b["kb"] = round(b["kb"], 1)
    return {"total_kb": round(sum(r["net_bytes"] for r in rows) / 1024, 1), "requests": len(rows),
            "from_cache": sum(r["cached"] for r in rows), "by_kind": by}


def main():
    c = H.browser(w=390, h=844, mobile=True)
    c.call("Network.enable"); c.call("Network.setCacheDisabled", cacheDisabled=False)
    c.call("Page.addScriptToEvaluateOnNewDocument", source=LCP)
    rec = Rec(c); out = {}
    try:
        # Warm the server (a sleeping Render instance would skew the first load), not the browser.
        import urllib.request; urllib.request.urlopen(BASE + "/", timeout=60).read()
        c.call("Network.emulateNetworkConditions", **FAST4G)
        for visit in ("visit1", "visit2"):
            rec.start()
            c.call("Page.navigate", url=BASE + "/")
            end = time.time() + 60
            while time.time() < end:
                c.pump(0.2)
                try:
                    if c.js("document.readyState==='complete'&&location.href", timeout=5): break
                except Exception:
                    pass
            wait_idle(c, 2.5)
            print(visit, "at", c.js("location.href+' '+document.readyState+' form:'+!!document.getElementById('solo-form')"), flush=True)
            home = {"timing": c.js(PERF), "net": summary(rec.collect()), "rows": rec.collect()}
            # A practice game: the table brings the card images and sounds.
            rec.start()
            if visit == "visit1":
                c.js("(()=>{const f=document.getElementById('solo-form'); f.submit(); return 1})()")
                time.sleep(1.0); wait_idle(c, 3.0)
                out["game_url"] = c.js("location.href")
            else:
                c.call("Page.navigate", url=out["game_url"]); time.sleep(1.0); wait_idle(c, 3.0)
            c.js("document.body.click(); 1")          # first tap: the audio manager may load sounds now
            wait_idle(c, 2.5)
            rows = rec.collect()
            game = {"timing": c.js(PERF), "net": summary(rows), "rows": rows}
            out[visit] = {"home": home, "game": game}
            print(visit, "home", json.dumps(home["timing"]), json.dumps(home["net"]), flush=True)
            print(visit, "game", json.dumps(game["timing"]), json.dumps(game["net"]), flush=True)
            # Leave the practice game page (the game record stays a bot game, as any practice).
            c.call("Page.navigate", url="about:blank"); time.sleep(0.5)
        out["console"] = c.log[:10]
    finally:
        json.dump(out, open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "out", "pageload.json"), "w", encoding="utf-8"), indent=1)
        H.cleanup()


if __name__ == "__main__":
    main()
