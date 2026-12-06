# Browser and load tests (animations, online play)

Scripts used for [REPORT.md](../../REPORT.md). They start their own copy of the
app (a throw-away database, `CHKOBBA_TEST_HOOKS=1`) and drive real Chrome
windows over the DevTools protocol. Results go to `tools/perf/out/`.

Run them from the repository root with the project venv (Windows paths; set
`CHROME` if Chrome is installed elsewhere). Each takes a free port number.

| Script | What it does | Example |
|---|---|---|
| `perf.py` | Frame times, long tasks and a Chrome trace for every card animation, per mode (solo, online, team), at 1920×1080 and 390×844, with and without 4x CPU throttling. | `venv\Scripts\python tools\perf\perf.py tools\perf\out 5760 after` |
| `summarize.py` | Tables from a `perf.py` run (`FULL=1` for each animation). | `set FULL=1 && python tools\perf\summarize.py tools\perf\out after` |
| `robust.py` | Two online clients at 390×844 plus a bot game. Checks double clicks, a hidden tab mid-animation, rotation, fast play, refresh, reduced motion, clipping, covering, the screen-vs-state check and the longest input block. | `venv\Scripts\python tools\perf\robust.py 5790` |
| `online.py` | Move latency (A's play → B receives it → B sees the card): local, 100 ms RTT, 300 ms RTT with 2 % loss, or a deployed URL (`remote:https://…`). | `venv\Scripts\python tools\perf\online.py 5810 after 30` |
| `scen.py` | The online scenarios: full match, Fast 3G match, drops of 5/20/40 s, refresh, 30 s in the background, two tabs, simultaneous moves, timer against an in-flight move, server restart. | `venv\Scripts\python tools\perf\scen.py 5800 after` |
| `load.py` | N concurrent 1v1 games played by scripted socket clients; server CPU, memory and move latency. Set `PROFILE_SECS` to run the server under cProfile (`prof_server.py`). | `venv\Scripts\python tools\perf\load.py 5820 after 100 180` |
| `sound.py` | Music and sound effects in real Chrome: first tap, moving between pages, refreshes, back/forward, quick mute, hidden tab, menu↔game tracks, two tabs, deal flicks. Prints when the music is heard, at what position, and any jump or restarted fade. | `venv\Scripts\python tools\perf\sound.py 5910 real` |
| `prod/*.py` | Production measurements (no test hooks): websocket round trip (`rtt.py`), 1v1 move delay (`run_online.py` → `online.py remote:`), 4-window online 2v2 sync, deal and frames (`t2prod.py`, `t2check.py`, `analyze.py`), page load on Fast 4G (`pageload.py`). `prodlib.py` drops "Headless" from the user agent: the server gives crawlers no identity. | `venv\Scripts\python tools\perf\prod\t2prod.py 4 48 tools\perf\out\prod\cpu4.json` |
| `rec.py` | Screen recordings at 390×844: a capture, a Chkobba, the 7aya, and a reconnect seen from both sides. | `venv\Scripts\python tools\perf\rec.py 5830 tools\perf\out\rec` |
| `gif.py` | Turns `rec.py` frames into GIFs (needs Pillow). | `python tools\perf\gif.py tools\perf\out\rec docs\media` |

`harness.py` holds the shared pieces: the app server, the CDP client, and a TCP
proxy that adds latency, loss (held and resent as TCP would) and outages.
`monitor.js` and `robmon.js` are injected into the pages to record frames and
checks.

`POST /__test/rig` (see `ui/test_hooks.py`) deals chosen cards so a Chkobba or
the 7aya happens on demand. It exists only when `CHKOBBA_TEST_HOOKS=1` and
never in production.
