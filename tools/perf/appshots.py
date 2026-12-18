"""Screenshots for the "app feel" work (REPORT.md): the profile, settings and
full-history pages, the name sheet, and the game table (1v1 vs the computer,
online 1v1, 2v2) at phone sizes, with a few layout numbers.

usage: python appshots.py <out_dir> <what> [sizes] [langs] [tag]
  what:  pages | footer | table | name | felt   sizes: 390x844,375x667   langs: fr,ar-TN
  tag:   a word added to the table file names (e.g. before / after)
Writes <out_dir>/<name>.png and prints one JSON line per screenshot.
"""
import json, os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness as H  # noqa: E402

OUT = os.path.abspath(sys.argv[1]); os.makedirs(OUT, exist_ok=True)
WHAT = sys.argv[2] if len(sys.argv) > 2 else "pages"
SIZES = (sys.argv[3] if len(sys.argv) > 3 else "390x844").split(",")
LANGS = (sys.argv[4] if len(sys.argv) > 4 else "fr,ar-TN").split(",")
TAG = sys.argv[5] if len(sys.argv) > 5 else ""

GAMES = [
    dict(mode="1v1", category="online", opponents=["Yasmine"], bots=[False], my=11, opp=8, result="W", chk=1),
    dict(mode="solo", category="bot", opponents=["Sidi Daoued"], my=6, opp=11, result="L"),
    dict(mode="1v1", category="online", opponents=["Mehdi"], bots=[False], my=0, opp=0, result="W", forfeit=True),
    dict(mode="2v2", category="bot", opponents=["Salah", "Karim"], bots=[True, True], my=11, opp=4, result="W", haya=1),
    dict(mode="1v1", category="online", opponents=["Ines"], bots=[False], my=3, opp=5, result="L", left=True),
    dict(mode="solo", category="bot", opponents=["Khalti Aïcha"], my=11, opp=9, result="W"),
    dict(mode="1v1", category="online", opponents=["Sarra"], bots=[False], my=11, opp=10, result="W"),
]

PAGE = r"""(() => ({w: innerWidth, h: innerHeight, scrollW: document.documentElement.scrollWidth,
  pageH: document.documentElement.scrollHeight, dir: document.documentElement.dir,
  footer: (() => { const f = document.querySelector('.site-footer'); return !!f && f.getClientRects().length > 0; })()}))()"""

# The table: how big the cards are and whether anything overlaps.
TABLE = r"""(() => {
  const box = e => { if (!e || !e.getClientRects().length) return null; const r = e.getBoundingClientRect();
                     return r.width && r.height ? [Math.round(r.left), Math.round(r.top), Math.round(r.right), Math.round(r.bottom)] : null; };
  const q = s => box(document.querySelector(s));
  const all = s => [...document.querySelectorAll(s)].map(box).filter(Boolean);
  const hand = all('#hand-cards .hand-card'), table = all('#table-cards .table-card:not(.table-slot-empty)');
  const hdr = q('header.hud');
  const kids = [...document.querySelectorAll('header.hud > *, header.hud .hud-nav > *')]
    .filter(e => box(e) && getComputedStyle(e).visibility !== 'hidden' && e.tagName !== 'SCRIPT' && !e.classList.contains('hud-nav'))
    .map(e => (e.id || e.className || e.tagName).toString().slice(0, 28));
  const pairs = (a, b) => a.some(x => b.some(y => x[0] < y[2] && y[0] < x[2] && x[1] < y[3] && y[1] < x[3]));
  const opp = all('#bot-cards > *, .seat-cards > *'), bar = q('#side-panels .qc.dock') || q('#side-panels > *') || q('.team-bottom-bar');
  const overlaps = [];
  if (pairs(hand, table)) overlaps.push('hand/table');
  if (bar && pairs(hand, [bar])) overlaps.push('hand/bar');
  if (pairs(opp, table)) overlaps.push('opp/table');
  if (hdr && pairs(table.concat(opp), [hdr])) overlaps.push('cards/header');
  // The last-move line (Part 5): under the header, over no player and no card.
  const lastEl = document.querySelector('#last-move-top.has-moves .lm-line'), last = box(lastEl);
  if (last) {
    const people = all('.opp-zone .zone-identity, #bot-cap, #seat-2 .seat-head, #seat-2 .seat-cards, .team-side, .felt, #seat-1, #seat-3');
    if (hdr && pairs([last], [hdr])) overlaps.push('last/header');
    if (pairs([last], opp.concat(table, hand, people))) overlaps.push('last/player');
  }
  return {w: innerWidth, h: innerHeight, pageH: document.documentElement.scrollHeight,
    header_h: hdr ? hdr[3] - hdr[1] : null, header_items: kids, overlaps: overlaps,
    scores: q('#table-match-scores') || q('.team-scores'), felt: q('.felt'),
    hand_card: hand[0] ? [hand[0][2] - hand[0][0], hand[0][3] - hand[0][1]] : null,
    table_card: table[0] ? [table[0][2] - table[0][0], table[0][3] - table[0][1]] : null,
    hand: hand, table: table, bar: q('#side-panels') || q('.team-bottom-bar'),
    last: q('#last-move-top.has-moves .lm-line'), last_text: lastEl ? lastEl.textContent.trim() : null,
    opp_zone: q('.opp-zone') || q('#seat-2'), pzone: q('.zone.player-zone') || q('#seat-0'), barbox: bar};
})()"""

TAP = r"""(()=>{const h=[...document.querySelectorAll('#hand-cards .hand-card.selectable')];if(!h.length)return null;
const t=[...document.querySelectorAll('#table-cards .table-card:not(.table-slot-empty)')].map(e=>(e.dataset.cardStr||'').slice(0,-1));
const x=h.find(e=>t.includes((e.dataset.cardStr||'').slice(0,-1)))||h[0]; x.click(); return x.dataset.cardStr;})()"""
PICK = r"""(()=>{const o=document.querySelector('.capture-option'); if(o&&o.offsetParent){o.click();return 1;} return 0;})()"""


def calm(c):
    """Close the reward moments (goals reached) that a seeded history brings."""
    for _ in range(8):
        if not c.js("(()=>{const m=document.querySelector('.reward-moment'); if(!m) return false; (m.querySelector('button')||m).click(); return true;})()"):
            return
        time.sleep(0.9)


def shot(c, name, probe=PAGE):
    calm(c)
    c.shot(os.path.join(OUT, name + ".png"))
    try:
        info = c.js(probe)
    except Exception as e:
        info = {"error": str(e)[:200]}
    print(json.dumps({"file": name, "info": info}, ensure_ascii=False), flush=True)
    return info


def player(base, w, h, lang, name="Khalil"):
    c = H.browser(w=w, h=h, mobile=True)
    if name:
        H.set_name(c, base, name)
    else:                                   # still "#1234": no name chosen
        H.go(c, base, "/", 1.0)
    H.post(c, "/api/profile/locale", json.dumps({"locale": lang}))
    H.post(c, "/api/first_visit/dismiss")
    return c


def pages(base, size, w, h, lang):
    c = player(base, w, h, lang)
    for g in GAMES:
        H.post(c, "/__test/finish_game", json.dumps(g))
    H.go(c, base, "/profile", 1.5)
    shot(c, f"profile_{lang}_{size}")
    c.js("window.scrollTo(0, document.documentElement.scrollHeight)"); time.sleep(0.4)
    shot(c, f"profile_{lang}_{size}_end")
    H.go(c, base, "/settings", 1.5)
    shot(c, f"settings_{lang}_{size}")
    for anchor in ("account", "about"):
        c.js(f"document.getElementById('{anchor}').scrollIntoView({{block:'start'}})"); time.sleep(0.4)
        if anchor == "about":
            c.js("document.getElementById('about-credits').open = true"); time.sleep(0.3)
        shot(c, f"settings_{lang}_{size}_{anchor}")
    H.go(c, base, "/history", 1.5)
    shot(c, f"history_{lang}_{size}")


def keep_cut(c):
    for _ in range(10):
        if c.js("(function(){var k=document.getElementById('cut-keep-btn'); if(k && k.offsetParent){k.click(); return 1;} return 0;})()"):
            return
        time.sleep(0.5)


def footer(base, size, w, h, lang):
    """The first visit (legal links in the card), the app pages (no footer on
    phones) and a legal page (footer kept)."""
    c = H.browser(w=w, h=h, mobile=True)
    H.set_name(c, base, "Khalil")
    H.post(c, "/api/profile/locale", json.dumps({"locale": lang}))
    H.go(c, base, "/", 1.5)
    shot(c, f"first_visit_{lang}_{size}")
    c.js("window.scrollTo(0, document.documentElement.scrollHeight)"); time.sleep(0.4)
    shot(c, f"first_visit_{lang}_{size}_end")
    H.post(c, "/api/first_visit/dismiss")
    for path in ("/", "/leaderboard", "/goals", "/profile", "/settings", "/privacy"):
        H.go(c, base, path, 1.2)
        c.js("window.scrollTo(0, document.documentElement.scrollHeight)"); time.sleep(0.4)
        shot(c, f"end_{path.strip('/') or 'home'}_{lang}_{size}")


def name_sheet(base, size, w, h, lang):
    """"Choose your name" after a first finished game: open, an idea tapped,
    saved; and on a second player, "Later"."""
    out = {}
    for case in ("save", "later"):
        c = player(base, w, h, lang, name=None)
        H.post(c, "/__test/finish_game", json.dumps(GAMES[1]))
        H.go(c, base, "/lobby", 2.6)
        calm(c)
        time.sleep(1.0)
        out[case + "_open"] = c.js("!!document.getElementById('name-sheet').open")
        if case == "save":
            shot(c, f"name_sheet_{lang}_{size}")
            c.js("document.querySelector('#name-sheet-chips .nick-chip').click()"); time.sleep(0.4)
            out["filled"] = c.js("document.getElementById('name-sheet-input').value")
            shot(c, f"name_sheet_{lang}_{size}_idea")
            c.js("document.getElementById('name-sheet-ok').click()"); time.sleep(1.2)
            out["closed_after_save"] = not c.js("document.getElementById('name-sheet').open")
            H.go(c, base, "/profile", 1.2)
            out["profile_name"] = c.js("document.querySelector('.landing-player-name').textContent.trim()")
        else:
            c.js("document.getElementById('name-sheet-later').click()"); time.sleep(0.8)
            out["closed_after_later"] = not c.js("document.getElementById('name-sheet').open")
            out["prompt_after_later"] = c.js("fetch('/api/profile/prompt').then(r=>r.json()).then(d=>d.show)")
        H.cleanup(); H.PROCS.clear()
    print(json.dumps({"name_sheet": f"{lang}_{size}", **out}, ensure_ascii=False), flush=True)


def play_moves(c, n=2):
    done, t0 = 0, time.time()
    while done < n and time.time() - t0 < 60:
        if c.js(TAP):
            time.sleep(0.4); c.js(PICK); done += 1; time.sleep(2.5)
        time.sleep(0.3)


def table(base, port, size, w, h, lang):
    tag = f"_{TAG}" if TAG else ""
    # 1v1 against the computer (index.html)
    c = player(base, w, h, lang)
    H.go(c, base, "/", 1.5)
    c.js("document.getElementById('solo-form').submit()"); time.sleep(4)
    keep_cut(c); time.sleep(5)
    shot(c, f"table_solo_{lang}_{size}{tag}_start", TABLE)
    play_moves(c, 2)
    shot(c, f"table_solo_{lang}_{size}{tag}", TABLE)
    H.cleanup(); H.PROCS.clear()
    # 2v2 with the computer (team.html)
    c = player(base, w, h, lang)
    H.go(c, base, "/team", 1.5)
    c.js("document.querySelector('form[action$=\"/team/start\"]').submit()"); time.sleep(6)
    play_moves(c, 1)
    shot(c, f"table_team_{lang}_{size}{tag}", TABLE)
    H.cleanup(); H.PROCS.clear()
    # Online 1v1 (play.html)
    a = player(base, w, h, lang)
    b = player(base, 390, 844, "fr", "Yasmine")
    room = json.loads(H.post(a, "/api/rooms/invite", "{target_score:11}"))["room_id"]
    H.go(a, base, "/play/" + room, 1.5)
    H.post(b, "/api/rooms/%s/join" % room)
    H.go(b, base, "/play/" + room, 1.0)
    time.sleep(6)
    for x in (a, b):
        x.js("(function(){var k=document.getElementById('cut-keep-btn'); if(k && k.offsetParent) k.click();})()")
    time.sleep(7)
    calm(a)
    for _ in range(2):
        for x in (a, b):
            if x.js(TAP):
                time.sleep(0.4); x.js(PICK); time.sleep(2.0)
    time.sleep(1.5)
    shot(a, f"table_online_{lang}_{size}{tag}", TABLE)


# The table without its cards, for the felt shots: the cards are hidden for
# the picture only (an empty table also happens in play, after a Chkobba).
BARE = "(()=>{const s=document.createElement('style');s.id='bare';s.textContent='#table-cards .table-card{visibility:hidden}';document.head.appendChild(s);})()"
FELT = r"""(() => { const f = document.querySelector('.felt'), cs = getComputedStyle(f), r = f.getBoundingClientRect();
  return {felt: [Math.round(r.width), Math.round(r.height)], bg_layers: cs.backgroundImage.split('url(').length - 1,
          emblem: cs.backgroundImage.includes('felt-emblem.svg'), dir: document.documentElement.dir}; })()"""


def felt(base, size, w, h, lang):
    tag = f"_{TAG}" if TAG else ""
    c = player(base, w, h, lang)
    H.go(c, base, "/", 1.5)
    c.js("document.getElementById('solo-form').submit()"); time.sleep(4)
    keep_cut(c); time.sleep(5)
    play_moves(c, 1)
    shot(c, f"felt_solo_{lang}_{size}{tag}_cards", FELT)
    c.js(BARE); time.sleep(0.3)
    shot(c, f"felt_solo_{lang}_{size}{tag}_empty", FELT)
    H.cleanup(); H.PROCS.clear()
    c = player(base, w, h, lang)
    H.go(c, base, "/team", 1.5)
    c.js("document.querySelector('form[action$=\"/team/start\"]').submit()"); time.sleep(6)
    play_moves(c, 1)
    shot(c, f"felt_team_{lang}_{size}{tag}_cards", FELT)
    c.js(BARE); time.sleep(0.3)
    shot(c, f"felt_team_{lang}_{size}{tag}_empty", FELT)


def main():
    port = H.free_port()
    base = f"http://127.0.0.1:{port}"
    srv = H.Server(port, extra_env={"CHKOBBA_TEST_HOOKS": "1"}).start()
    try:
        for lang in LANGS:
            for size in SIZES:
                w, h = (int(x) for x in size.split("x"))
                try:
                    if WHAT == "pages":
                        pages(base, size, w, h, lang)
                    elif WHAT == "name":
                        name_sheet(base, size, w, h, lang)
                    elif WHAT == "footer":
                        footer(base, size, w, h, lang)
                    elif WHAT == "felt":
                        felt(base, size, w, h, lang)
                    elif WHAT == "table":
                        table(base, port, size, w, h, lang)
                except Exception as e:
                    print(json.dumps({"error": f"{WHAT} {lang} {size}: {str(e)[:300]}"}), flush=True)
                finally:
                    H.cleanup(); H.PROCS.clear()
    finally:
        H.cleanup(); srv.stop(); os._exit(0)


if __name__ == "__main__":
    main()
