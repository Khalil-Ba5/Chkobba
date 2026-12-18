"""Screenshots of the daily loop (REPORT.md "Daily loop"): the Goals page
(missions, weekly chest, daily reward track, first goals), the mission reward
moment, the leaderboard podium (full and empty) and the Open Graph preview.

    venv/Scripts/python tools/perf/daily_shots.py <outdir> [what] [langs]

*what*: goals, board, og or all (default). Phone size 390x844, fr and ar-TN.
A local server with test hooks and its own database. Prints per shot whether
the page overflows sideways. Output files are .webp, one per language.
"""
import base64, io, json, os, subprocess, sys, time

sys.path.insert(0, os.path.dirname(__file__))
import harness as H  # noqa: E402
from PIL import Image  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
OUT = os.path.abspath(sys.argv[1])
WHAT = sys.argv[2] if len(sys.argv) > 2 else "all"
LANGS = (sys.argv[3] if len(sys.argv) > 3 else "fr,ar-TN").split(",")
W, HH = 390, 844


SEED = r'''
import json, random, secrets, sys
sys.path.insert(0, ".")
from models.guests import ensure_guest, update_avatar_key
from services import accounts
from services.avatars import list_player_avatar_keys
from services.stats import record_game
random.seed(7)
keys = list_player_avatar_keys()
NAMES = ["Yasmine", "Mehdi", "Amira", "Sami", "Hedi", "Rania", "Walid", "Ines", "Karim", "Salma"]
ids = []
for i, name in enumerate(NAMES):
    gid = "seed-" + secrets.token_hex(8)
    ensure_guest(gid, name)
    update_avatar_key(gid, keys[i % len(keys)], chosen=True)
    accounts.link(gid, "google", "seed-" + secrets.token_hex(6), None)
    ids.append(gid)
for i, gid in enumerate(ids):
    for k in range(10 - i // 2):
        res = "W" if k < 9 - i else "L"
        record_game(gid, match_key="seed:" + secrets.token_hex(6), mode="1v1", category="online", opponents=["X"],
                    opponent_bots=[False], my_score=21, opp_score=14, result=res, feats={"chk": 1, "haya": 0},
                    ranked=True, opp_ids=["opp%d" % (k % 8) + gid[:6]])
print(json.dumps(ids))
'''


def shot(c, path):
    im = Image.open(io.BytesIO(base64.b64decode(c.call("Page.captureScreenshot")["data"]))).convert("RGB")
    im.save(path, "WEBP", quality=78, method=6)


def overflow(c):
    return c.js("document.documentElement.scrollWidth > innerWidth + 1")


def dismiss_moments(c):
    for _ in range(8):
        if not c.js("!!document.querySelector('.reward-moment')"):
            break
        c.js("document.querySelectorAll('.reward-moment').forEach(e => e.click())")
        time.sleep(0.6)


def main():
    os.makedirs(OUT, exist_ok=True)
    bad = 0
    srv = None
    try:
        for lang in LANGS:
            if srv:
                srv.stop()
            # One fresh server (and database) per language: the board starts empty each time.
            srv = H.Server(H.free_port(), extra_env={"CHKOBBA_TEST_HOOKS": "1", "CHKOBBA_RATE_LIMITS": "0"}).start()
            base = f"http://127.0.0.1:{srv.port}"
            c = H.browser(w=W, h=HH, mobile=True)
            c.call("Emulation.setDeviceMetricsOverride", width=W, height=HH, deviceScaleFactor=2, mobile=True)
            H.set_name(c, base, "Khalil")
            H.post(c, "/api/profile/locale", json.dumps({"locale": lang}))
            H.post(c, "/__test/account", json.dumps({"link": "google", "email": "k@example.com"}))
            H.post(c, "/api/first_visit/dismiss")

            def snap(name, path=None, js=None, wait=1.0):
                nonlocal bad
                if path:
                    H.go(c, base, path, 1.5)
                    dismiss_moments(c)
                if js:
                    c.js(js)
                time.sleep(wait)
                of = overflow(c)
                bad += bool(of)
                shot(c, os.path.join(OUT, f"{name}_{lang}.webp"))
                print(("FAIL " if of else "OK   ") + f"{name}_{lang} overflowX={of}", flush=True)

            if WHAT in ("goals", "all"):
                # Today: play3 (2 of 3 done), a reached Chkobba mission, a medium computer win still to do.
                H.post(c, "/__test/missions_week", json.dumps({"n": 5, "today": ["play3", "chkobba1", "win_bot"]}))
                H.post(c, "/__test/daily_days", json.dumps({"days": 6}))       # six days in a row: today is day 7
                for res in ("W", "L"):
                    H.post(c, "/__test/finish_game", json.dumps(dict(result=res, chk=1, category="bot", bot_level="easy")))
                snap("goals_missions", "/goals", "scrollTo(0,0)")
                snap("goals_chest", js="document.getElementById('chest').scrollIntoView({block:'start'}); scrollBy(0,-70)")
                snap("goals_daily", js="document.getElementById('daily').scrollIntoView({block:'start'}); scrollBy(0,-70)")
                snap("goals_first", js="var g=document.getElementById('first-goals'); if (g) { g.scrollIntoView({block:'start'}); scrollBy(0,-70); }")
                # Claim the daily reward (day 7): the full-screen reward moment, then the mint frame.
                H.go(c, base, "/goals", 1.2)
                c.js("document.querySelector('[data-daily-claim]') && document.querySelector('[data-daily-claim]').click()")
                time.sleep(1.3)
                snap("goals_daily_reward", wait=0.3)
                c.js("document.querySelectorAll('.reward-moment').forEach(e => e.click())")
                time.sleep(0.9)
                snap("goals_daily_frame", wait=0.3)
                c.js("document.querySelectorAll('.reward-moment').forEach(e => e.click())")
                time.sleep(0.6)
                snap("goals_daily_done", "/goals", "var d=document.getElementById('daily'); d.scrollIntoView({block:'start'}); scrollBy(0,-70)")
                # Claim the reached Chkobba mission: the full-screen reward moment.
                H.go(c, base, "/goals", 1.2)
                c.js("document.querySelector('[data-mission-claim]') && document.querySelector('[data-mission-claim]').click()")
                time.sleep(1.3)
                snap("goals_reward", wait=0.3)
            if WHAT in ("board", "all"):
                # Not yet ranked: an empty podium, the player's own 2 of 5 and the badges to win.
                for k in range(2):
                    H.post(c, "/__test/finish_game", json.dumps(dict(mode="1v1", category="online", opponents=["Sami"], bots=[False],
                           my=21, opp=12, result="W", ranked=True, opp_ids=["x%d" % k])))
                snap("board_empty", "/leaderboard", "scrollTo(0,0)")
                snap("board_rules", js="document.querySelector('[data-lb-rules]').click()", wait=0.8)
                c.js("document.getElementById('lb-rules').close()")
                # A full week: ten players, the podium and the list.
                env = dict(os.environ, CHKOBBA_DB_PATH=srv.db, PYTHONIOENCODING="utf-8")
                subprocess.check_output([sys.executable, "-c", SEED], cwd=ROOT, env=env)
                snap("board_podium", "/leaderboard", "scrollTo(0,0)")
                snap("board_list", js="document.querySelector('.lb-board').scrollIntoView({block:'start'}); scrollBy(0,-70)")
            c.proc.kill()
    finally:
        H.cleanup()
        if srv:
            srv.stop()
        sys.stdout.flush(); os._exit(1 if bad else 0)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        import traceback; traceback.print_exc(); sys.stdout.flush(); sys.stderr.flush(); os._exit(2)
