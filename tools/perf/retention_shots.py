"""Retention screenshots (REPORT.md "Retention"): home with the daily-reward
chip, the daily popup, the leaderboard (Players and Cities tabs) and the
profile's This week / All time tiles.

    venv/Scripts/python tools/perf/retention_shots.py <outdir> [sizes] [langs]

Sizes default to 390x844 (phone) and 1920x1080 (desktop); languages fr and
ar-TN. A local server with test hooks and its own database: 14 seeded saved
players with cities and ranked games this week, three of them also last
week (the podium), and the viewer "Khalil" (saved, Monastir, a 3-day
streak, ranked games). Prints per shot whether the page overflows sideways.
"""
import base64, io, json, os, subprocess, sys, time

sys.path.insert(0, os.path.dirname(__file__))
import harness as H  # noqa: E402
from PIL import Image  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
OUT = sys.argv[1]
SIZES = (sys.argv[2] if len(sys.argv) > 2 else "390x844,1920x1080").split(",")
LANGS = (sys.argv[3] if len(sys.argv) > 3 else "fr,ar-TN").split(",")

SEED = r'''
import json, random, secrets, sys
from datetime import timedelta
sys.path.insert(0, ".")
from models.db import get_connection
from models.guests import ensure_guest, update_avatar_key
from services import accounts, cities, weeks
from services.avatars import list_player_avatar_keys
from services.stats import record_game
random.seed(7)
keys = list_player_avatar_keys()
P = [("Yasmine", "sfax"), ("Mehdi", "tunis"), ("Amira", "sousse"), ("Sami", "sfax"), ("Hedi", "nabeul"),
     ("Rania", "tunis"), ("Walid", "diaspora"), ("Ines", "kairouan"), ("Karim", "bizerte"), ("Salma", "monastir"),
     ("Nour", "tunis"), ("Aziz", "gabes"), ("Fatma", "ariana"), ("Bilel", "sfax")]
ids = []
for i, (name, city) in enumerate(P):
    gid = "seed-" + secrets.token_hex(8)
    ensure_guest(gid, name)
    update_avatar_key(gid, keys[i % len(keys)], chosen=True)
    accounts.link(gid, "google", "seed-" + secrets.token_hex(6), None)
    cities.set_city(gid, city)
    ids.append(gid)
def play(gid, opp, res, days_ago=None):
    key = "seed:" + secrets.token_hex(6)
    record_game(gid, match_key=key, mode="1v1", category="online", opponents=["X"], opponent_bots=[False],
                my_score=21, opp_score=14, result=res, feats={"chk": random.randint(0, 3), "haya": random.randint(0, 1)},
                ranked=True, opp_ids=[opp])
    if days_ago:
        c = get_connection()
        c.execute("UPDATE player_matches SET ended_at = ? WHERE match_key = ?",
                  (weeks.iso(weeks.week_bounds()[0] - timedelta(days=days_ago)), key))
        c.commit(); c.close()
for i, gid in enumerate(ids):
    n = 14 - i // 2
    for k in range(n):
        res = "W" if random.random() < 0.75 - i * 0.03 else random.choice("LD")
        play(gid, ids[(i + 1 + k) % len(ids)], res)
for i, gid in enumerate(ids[3:6]):                       # last week's podium
    for k in range(9 - 2 * i):
        play(gid, ids[(k + 7) % len(ids)], "W", days_ago=2)
print(json.dumps(ids))
'''


def shot(c, path):
    im = Image.open(io.BytesIO(base64.b64decode(c.call("Page.captureScreenshot")["data"]))).convert("RGB")
    im.save(path, "WEBP", quality=74, method=6)


def overflow(c):
    return c.js("document.documentElement.scrollWidth > innerWidth + 1")


def main():
    os.makedirs(OUT, exist_ok=True)
    srv = H.Server(H.free_port(), extra_env={"CHKOBBA_TEST_HOOKS": "1", "CHKOBBA_RATE_LIMITS": "0"}).start()
    base = f"http://127.0.0.1:{srv.port}"
    bad = 0
    try:
        env = dict(os.environ, CHKOBBA_DB_PATH=srv.db, PYTHONIOENCODING="utf-8")
        ids = json.loads(subprocess.check_output([sys.executable, "-c", SEED], cwd=ROOT, env=env).decode().strip().splitlines()[-1])
        for lang in LANGS:
            for size in SIZES:
                w, h = (int(x) for x in size.split("x"))
                phone = w < 820
                c = H.browser(w=w, h=h, mobile=phone)
                c.call("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=2 if phone else 1, mobile=phone)
                H.set_name(c, base, "Khalil")
                H.post(c, "/api/profile/locale", json.dumps({"locale": lang}))
                H.post(c, "/__test/account", json.dumps({"link": "google", "email": "k@example.com"}))
                H.post(c, "/api/profile/city", json.dumps({"city": "monastir"}))
                H.post(c, "/__test/daily_days", json.dumps({"days": 3}))
                for k, res in enumerate("WWLWDWW"):
                    H.post(c, "/__test/finish_game", json.dumps(dict(mode="1v1", category="online", opponents=["Sami"], bots=[False],
                           my=21, opp=12, result=res, chk=k % 3, haya=k % 2, ranked=True, opp_ids=[ids[k]])))
                for k in range(6):                       # older games: All time differs from This week
                    H.post(c, "/__test/finish_game", json.dumps(dict(result="W" if k % 3 else "L", chk=2, haya=1, days_ago=12 + k)))
                H.post(c, "/api/first_visit/dismiss")
                tag = f"{lang}_{size}"

                def snap(name, path=None, js=None, wait=1.2):
                    nonlocal bad
                    if path:
                        H.go(c, base, path, 1.5)
                        for _ in range(8):                   # goal / level moments first
                            if not c.js("!!document.querySelector('.reward-moment')"):
                                break
                            c.js("document.querySelectorAll('.reward-moment').forEach(e => e.click())")
                            time.sleep(0.6)
                    if js:
                        c.js(js)
                    time.sleep(wait)
                    of = overflow(c)
                    bad += bool(of)
                    shot(c, os.path.join(OUT, f"{name}_{tag}.webp"))
                    print(("FAIL " if of else "OK   ") + f"{name}_{tag} overflowX={of}", flush=True)

                snap("daily_popup", "/")
                snap("home_chip", js="document.querySelector('[data-daily-later]') && document.querySelector('[data-daily-later]').click()")
                snap("leaderboard_players", "/leaderboard")
                snap("leaderboard_cities", js="document.querySelector('[data-lb-tab=cities]').click(); scrollTo(0,0)")
                snap("profile_week", "/profile", js="document.getElementById('profile-period').scrollIntoView({block:'start'}); scrollBy(0,-70)")
                snap("profile_alltime", js="document.querySelector('[data-period=all]').click()")
                c.proc.kill()
    finally:
        H.cleanup(); srv.stop(); sys.stdout.flush(); os._exit(1 if bad else 0)


if __name__ == "__main__":
    main()
