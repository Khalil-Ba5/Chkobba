"""Social basics screenshots (phones): the profile with the player number, add
a friend by number, the player card's Block confirmation (lobby), and the
blocked players in Profile → Settings.

usage: python socialshots.py <port> <outdir> [langs] [size]
  langs: fr,ar-TN (default)   size: 390x844 (default)
Prints one JSON line per screenshot with a few checks.
"""
import json, os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness as H  # noqa: E402

PORT = int(sys.argv[1]); OUT = os.path.abspath(sys.argv[2]); os.makedirs(OUT, exist_ok=True)
LANGS = (sys.argv[3] if len(sys.argv) > 3 else "fr,ar-TN").split(",")
W, HGT = (int(x) for x in (sys.argv[4] if len(sys.argv) > 4 else "390x844").split("x"))
BASE = f"http://127.0.0.1:{PORT}"
NAMES = {"fr": ("Khalil", "Yasmine Trabelsi", "Mehdi Ben Salah"),
         "ar-TN": ("خليل", "ياسمين الطرابلسي", "مهدي بن صالح")}

CHECKS = r"""(() => JSON.stringify({ overflowX: document.documentElement.scrollWidth > innerWidth + 1,
  number: (document.getElementById('pf-number-value') || {}).textContent || null,
  found: !!document.querySelector('.fh-found'), confirm: !!(document.getElementById('pp-block-confirm') || {}).offsetParent,
  blocked: document.querySelectorAll('#blocked-list li').length }))()"""


def person(name, lang):
    c = H.browser(w=W, h=HGT, mobile=True)
    H.set_name(c, BASE, name)
    H.post(c, "/api/profile/locale", json.dumps({"locale": lang}))
    H.post(c, "/api/first_visit/dismiss")
    return c


def shot(c, name):
    c.shot(os.path.join(OUT, name + ".png"))
    print(json.dumps({"file": name, "checks": json.loads(c.js(CHECKS))}, ensure_ascii=False), flush=True)


def main():
    srv = H.Server(PORT).start()
    try:
        for lang in LANGS:
            me_name, o1_name, o2_name = NAMES[lang]
            me, o1, o2 = person(me_name, lang), person(o1_name, lang), person(o2_name, lang)
            H.go(o1, BASE, "/profile", 0.8)
            o1_no = o1.js("document.getElementById('pf-number-value').textContent")
            for o in (o1, o2):
                H.go(o, BASE, "/lobby", 0.5)
                H.post(o, "/api/rooms/public")
            size = f"{W}x{HGT}"

            # 1. The profile: "Numéro de joueur : 48 213 907 📋".
            H.go(me, BASE, "/profile", 1.2)
            shot(me, f"{lang}_profile_number_{size}")

            # 2. Friends: add by number → the player, "Ajouter".
            H.go(me, BASE, "/friends", 1.2)
            me.js("var i=document.getElementById('fh-add-input'); i.value=%s; "
                  "document.getElementById('fh-add-form').dispatchEvent(new Event('submit',{cancelable:true}))" % json.dumps(o1_no))
            time.sleep(1.2)
            shot(me, f"{lang}_add_by_number_{size}")

            # 3. Lobby: the host's card → Block → the confirmation.
            H.go(me, BASE, "/lobby", 1.5)
            refs = {t["host_name"]: t["host_ref"] for t in
                    json.loads(me.js("fetch('/api/lobby/tables').then(r=>r.text())"))["tables"] if t.get("host_ref")}
            me.js("document.querySelector('.lobby-host-card[data-guest-id=%s]').click()" % json.dumps(refs[o1_name]))
            time.sleep(1.2)
            me.js("document.getElementById('pp-block-btn').click()")
            time.sleep(0.5)
            shot(me, f"{lang}_card_block_{size}")
            me.js("document.getElementById('pp-block-yes').click()")
            time.sleep(0.8)
            H.post(me, "/api/blocks", "{guest_id:%s}" % json.dumps(refs[o2_name]))

            # 4. Profile → Settings → Blocked players (and the app version).
            H.go(me, BASE, "/profile", 1.2)
            me.js("document.getElementById('set-blocked').scrollIntoView({block:'center'})")
            time.sleep(0.5)
            shot(me, f"{lang}_blocked_list_{size}")
            H.cleanup(); H.PROCS.clear()
    finally:
        H.cleanup(); srv.stop(); os._exit(0)


if __name__ == "__main__":
    main()
