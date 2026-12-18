"""Guest names, pictures, gender and nickname suggestions (Part 2), and the
first-visit flow (Part 3)."""
from __future__ import annotations

import random
import re
import unittest

from tests.test_web import Player, WebTestCase, app, web  # noqa: F401  (sets up the test DB)
from models.guests import ensure_guest, get_guest, sync_guest_identity
from services import nicknames
from services.avatars import (AVATAR_SET, DEFAULT_PLAYER_AVATAR_KEY, avatar_gender, avatar_for_name,
                              is_valid_player_avatar_key, list_player_avatar_keys, random_avatar_key)

SET_KEYS = [k for k, _ in AVATAR_SET]
from services.names import is_clean, random_guest_name

GUEST_NAME = re.compile(r"^#\d{4}$")


class NameTests(unittest.TestCase):
    def test_random_guest_names(self):
        names = [random_guest_name() for _ in range(300)]
        self.assertTrue(all(GUEST_NAME.match(n) for n in names), names[:5])
        self.assertGreater(len(set(names)), 200)                  # random, not a counter
        nums = [int(n[1:]) for n in names]
        self.assertFalse(all(b == a + 1 for a, b in zip(nums, nums[1:])))

    def test_existing_names_are_kept(self):
        ensure_guest("keep-1", "Yassine", profile_setup_done=0)
        ensure_guest("keep-2", "#0042", profile_setup_done=0)
        for gid, name in (("keep-1", "Yassine"), ("keep-2", "#0042")):
            self.assertEqual(sync_guest_identity(gid)["display_name"], name)


class AvatarTests(unittest.TestCase):
    def test_avatar_set(self):
        keys = list_player_avatar_keys()
        self.assertEqual(keys, SET_KEYS)                          # the 12 pictures, all present
        self.assertEqual(len(keys), 12)
        self.assertEqual(DEFAULT_PLAYER_AVATAR_KEY, keys[0])
        genders = [g for _, g in AVATAR_SET]
        self.assertEqual((genders.count("male"), genders.count("female")), (6, 6))
        for k in ("diamond", "tea", "male", "female"):            # first pictures: drawn, not offered
            self.assertTrue(is_valid_player_avatar_key(k))
            self.assertNotIn(k, keys)
        self.assertEqual(avatar_gender("leila"), "female")
        self.assertEqual(avatar_gender("mokhtar"), "male")
        self.assertEqual(avatar_gender("tea"), "neutral")
        self.assertEqual(avatar_gender("male"), "male")
        self.assertEqual(avatar_gender("female"), "female")
        self.assertEqual(avatar_gender(None), "neutral")


class AvatarSetTests(unittest.TestCase):
    def test_random_and_by_name(self):
        self.assertEqual({random_avatar_key() for _ in range(400)}, set(SET_KEYS))
        self.assertEqual(avatar_for_name("Lotfi"), avatar_for_name(" lotfi "))   # fixed per name
        self.assertIn(avatar_for_name("Lotfi"), SET_KEYS)

    def test_0025_moves_everyone_to_the_set(self):
        import sqlite3
        from models.migrations import _m0025_avatar_set
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE TABLE guests (guest_id TEXT PRIMARY KEY, avatar_key TEXT, gender TEXT, deleted_at TEXT)")
        conn.execute("CREATE TABLE player_photos (guest_id TEXT PRIMARY KEY, photo_id TEXT, prev_avatar_key TEXT)")
        rows = [("d", "diamond", "neutral", None), ("m", "male", "male", None), ("f", "female", "female", None),
                ("n", None, "neutral", None), ("p", "photo:abc", "female", None), ("s", "leila", "male", None),
                ("x", "diamond", "neutral", "2026-01-01")]
        rows += [(f"m{i}", "tea", "male", None) for i in range(30)]
        conn.executemany("INSERT INTO guests VALUES (?, ?, ?, ?)", rows)
        conn.execute("INSERT INTO player_photos VALUES ('p', 'abc', 'female')")
        _m0025_avatar_set(conn.cursor())
        _m0025_avatar_set(conn.cursor())                          # again: nothing changes
        got = dict(conn.execute("SELECT guest_id, avatar_key FROM guests").fetchall())
        for gid in ("d", "n", "m", "f"):
            self.assertIn(got[gid], SET_KEYS, gid)
        # Whole set, not matched to the stored gender (no player chose one).
        self.assertEqual({avatar_gender(got[f"m{i}"]) for i in range(30)}, {"male", "female"})
        self.assertGreater(len({got[f"m{i}"] for i in range(30)}), 1)   # random, not one for all
        self.assertEqual((got["p"], got["s"], got["x"]), ("photo:abc", "leila", "diamond"))
        prev = conn.execute("SELECT prev_avatar_key FROM player_photos").fetchone()[0]
        self.assertIn(prev, SET_KEYS)
        self.assertEqual(dict(conn.execute("SELECT guest_id, gender FROM guests").fetchall())["s"], "male")

    def test_0026_redraws_pictures_nobody_chose(self):
        import sqlite3
        from models.migrations import _m0026_avatar_chosen
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE TABLE guests (guest_id TEXT PRIMARY KEY, avatar_key TEXT, gender TEXT, deleted_at TEXT)")
        conn.execute("CREATE TABLE player_photos (guest_id TEXT PRIMARY KEY, photo_id TEXT, prev_avatar_key TEXT)")
        rows = [(f"f{i}", "leila", "female", None) for i in range(40)]      # 0025: matched to gender
        rows += [("n", None, "neutral", None), ("p", "photo:abc", "female", None),
                 ("x", "diamond", "female", "2026-01-01")]
        conn.executemany("INSERT INTO guests VALUES (?, ?, ?, ?)", rows)
        conn.execute("INSERT INTO player_photos VALUES ('p', 'abc', 'amira')")
        _m0026_avatar_chosen(conn.cursor())
        got = dict(conn.execute("SELECT guest_id, avatar_key FROM guests").fetchall())
        self.assertEqual({avatar_gender(got[f"f{i}"]) for i in range(40)}, {"male", "female"})   # whole set
        self.assertIn(got["n"], SET_KEYS)
        self.assertEqual((got["p"], got["x"]), ("photo:abc", "diamond"))     # photo and deleted kept
        self.assertIn(conn.execute("SELECT prev_avatar_key FROM player_photos").fetchone()[0], SET_KEYS)
        genders = dict(conn.execute("SELECT guest_id, gender FROM guests").fetchall())
        self.assertEqual(genders["f0"], "female")                            # gender itself kept
        self.assertEqual(conn.execute("SELECT SUM(avatar_chosen) FROM guests").fetchone()[0], 0)
        # A picture the player picks themselves is kept by a later run.
        conn.execute("UPDATE guests SET avatar_key = 'karim', avatar_chosen = 1 WHERE guest_id = 'n'")
        _m0026_avatar_chosen(conn.cursor())
        self.assertEqual(conn.execute("SELECT avatar_key FROM guests WHERE guest_id = 'n'").fetchone()[0], "karim")


class NewGuestTests(WebTestCase):
    def test_new_guest_defaults(self):
        p = Player()
        row = get_guest(p.guest_id)
        self.assertRegex(row["display_name"], GUEST_NAME)
        self.assertIn(row["avatar_key"], SET_KEYS)                 # a random picture of the set
        self.assertEqual(row["gender"], "neutral")                 # not guessed from it

    def test_home_page_name_is_the_account_name(self):
        c = app.test_client()
        c.get("/")
        with c.session_transaction() as s:
            shown, tok = s["pending_name"], s["_csrf_token"]
        c.post("/start", data={"target_score": 11, "_csrf_token": tok})
        with c.session_transaction() as s:
            gid = s["guest_id"]
        self.assertEqual(get_guest(gid)["display_name"], shown)

    def test_picture_sets_gender(self):
        p = Player()
        for key, gender in (("leila", "female"), ("sami", "male"), ("amira", "female")):
            self.assertEqual(p.post("/api/profile/name", name="Rim", avatar_key=key).status_code, 200)
            self.assertEqual(get_guest(p.guest_id)["gender"], gender, key)

    def test_only_a_picked_picture_counts_as_chosen(self):
        p = Player()
        self.assertEqual(get_guest(p.guest_id)["avatar_chosen"], 0)        # given at random by the app
        self.assertEqual(p.post("/api/profile/name", name="Rim", avatar_key="karim").status_code, 200)
        self.assertEqual(get_guest(p.guest_id)["avatar_chosen"], 1)
        self.assertEqual(p.post("/api/profile/name", name="Rim", avatar_key="").status_code, 200)
        self.assertEqual(get_guest(p.guest_id)["avatar_chosen"], 0)        # cleared: back to the app's pick


GENDERED = {"king", "queen", "lion", "lioness", "prince", "princess", "boy", "girl", "man", "woman",
            "roi", "reine", "lionne", "garçon", "fille", "homme", "femme", "sultan", "bey", "lalla", "sidi"}


class NicknameTests(unittest.TestCase):
    def test_four_distinct_suggestions_in_each_language(self):
        for lang in ("en", "fr", "ar-TN", "xx"):
            for seed in range(30):
                names = nicknames.suggest(lang, 4, rng=random.Random(seed))
                self.assertEqual(len(names), 4, (lang, names))
                self.assertEqual(len(set(names)), 4, (lang, names))
                for n in names:
                    self.assertTrue(is_clean(n), n)
                    self.assertLessEqual(len(n), 30)
                    self.assertFalse(set(n.lower().split()) & GENDERED, n)

    def test_7aya_only_with_a_number(self):
        seen = 0
        for lang, word in (("en", "7aya"), ("fr", "7aya"), ("ar-TN", "حيّة")):
            places = nicknames.PLACES[lang]
            for seed in range(200):
                for n in nicknames.suggest(lang, 4, rng=random.Random(seed)):
                    if word in n:
                        seen += 1
                        self.assertRegex(n, r"^%s \d{1,2}$" % re.escape(word), n)
                        self.assertFalse(any(p in n for p in places), n)
        self.assertGreater(seen, 0)

    def test_enough_combinations(self):
        for lang in ("en", "fr", "ar-TN"):
            self.assertGreaterEqual(nicknames.combinations(lang), 40, lang)

    def test_suggestions_go_through_the_name_filter(self):
        from unittest import mock
        with mock.patch.object(nicknames, "is_clean", side_effect=lambda n: "Sfax" not in n):
            for seed in range(20):
                self.assertFalse(any("Sfax" in n for n in nicknames.suggest("en", 4, rng=random.Random(seed))))

    def test_endpoint(self):
        p = Player()
        names = p.http.get("/api/profile/suggestions").get_json()["names"]
        self.assertEqual(len(set(names)), 4)


if __name__ == "__main__":
    unittest.main()


# ── Part 3: first visit ───────────────────────────────────────────────────

def finish_a_game(guest_id, *, abandoned=False, key=None):
    """A finished game as the server records it at match end (no real play)."""
    import secrets
    from services.stats import record_game
    record_game(guest_id, match_key=key or "sim:" + secrets.token_hex(4), mode="solo", category="bot",
                opponents=["Sahbi"], my_score=11, opp_score=6, result="L" if abandoned else "W",
                abandoned=abandoned)


def popup_auto(html: str, reason: str = "game") -> bool:
    """The "Choose your name" sheet opens by itself on this page."""
    return f'var nameSheetAuto = "{reason}";' in html


def sheet_html(html: str) -> str:
    i = html.index('id="name-sheet"')
    return html[i:html.index("</dialog>", i)]


def _later_days_ago(guest_id: str, days: float) -> None:
    """Move the "ask again after" time, as if *days* had passed since Later."""
    from datetime import datetime, timedelta, timezone
    from models.db import get_connection
    conn = get_connection()
    try:
        when = (datetime.now(timezone.utc) + timedelta(days=3 - days)).isoformat()
        conn.execute("UPDATE guests SET name_ask_after = ? WHERE guest_id = ?", (when, guest_id))
        conn.commit()
    finally:
        conn.close()


class FirstVisitTests(WebTestCase):
    def test_banner_until_answered_and_no_profile_popup(self):
        c = app.test_client()
        html = c.get("/").get_data(as_text=True)
        self.assertIn('id="first-visit"', html)
        self.assertIn('id="rules-modal"', html)                  # "Show me the rules" opens the guide
        self.assertFalse(popup_auto(html))                       # no profile popup on a first visit
        with c.session_transaction() as s:
            tok = s["_csrf_token"]
        self.assertEqual(c.post("/api/first_visit/dismiss", json={}).status_code, 403)
        self.assertEqual(c.post("/api/first_visit/dismiss", json={"_csrf_token": tok}).status_code, 200)
        with c.session_transaction() as s:
            gid = s["guest_id"]
        self.assertEqual(get_guest(gid)["rules_banner_done"], 1)  # remembered on the server
        self.assertNotIn('id="first-visit"', c.get("/").get_data(as_text=True))
        # The same guest from another browser session: still dismissed.
        other = app.test_client()
        other.set_cookie("chk_id", c.get_cookie("chk_id").value)
        self.assertNotIn('id="first-visit"', other.get("/").get_data(as_text=True))

    def test_existing_players_do_not_get_the_banner(self):
        import sqlite3
        from models.migrations import _m0005_rules_banner
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE TABLE guests (guest_id TEXT PRIMARY KEY, display_name TEXT)")
        conn.execute("INSERT INTO guests VALUES ('a', 'Old')")
        _m0005_rules_banner(conn.cursor())
        conn.execute("INSERT INTO guests (guest_id, display_name) VALUES ('b', 'New')")
        rows = dict(conn.execute("SELECT guest_id, rules_banner_done FROM guests").fetchall())
        self.assertEqual(rows, {"a": 1, "b": 0})


class PostGamePopupTests(WebTestCase):
    def test_not_before_a_finished_game(self):
        p = Player()
        self.assertFalse(popup_auto(p.http.get("/lobby").get_data(as_text=True)))
        self.assertFalse(p.http.get("/api/profile/prompt").get_json()["show"])
        finish_a_game(p.guest_id, abandoned=True)                # leaving a game does not count
        self.assertFalse(p.http.get("/api/profile/prompt").get_json()["show"])

    def test_after_the_first_finished_game_then_later_three_times(self):
        p = Player()
        finish_a_game(p.guest_id)
        self.assertTrue(p.http.get("/api/profile/prompt").get_json()["show"])
        html = p.http.get("/lobby").get_data(as_text=True)
        self.assertTrue(popup_auto(html))
        sheet = sheet_html(html)
        self.assertIn("Choose your name", sheet)
        self.assertIn(f'placeholder="{get_guest(p.guest_id)["display_name"]}"', sheet)   # the #number, as a hint
        self.assertEqual(sheet.count('class="nick-chip"'), 3)                          # three ideas
        self.assertIn('id="name-sheet-later"', sheet)
        self.assertEqual(p.http.post("/api/profile/later", json={}).status_code, 403)
        for ask in (1, 2, 3):
            r = p.post("/api/profile/later")
            self.assertEqual(r.get_json(), {"ok": True, "asks": ask, "again": ask < 3})
            row = get_guest(p.guest_id)
            self.assertRegex(row["display_name"], GUEST_NAME)        # Later keeps the #number…
            self.assertIn(row["avatar_key"], SET_KEYS)               # …and its picture
            self.assertFalse(p.http.get("/api/profile/prompt").get_json()["show"])   # not for 3 days
            self.assertFalse(popup_auto(p.http.get("/profile").get_data(as_text=True)))
            _later_days_ago(p.guest_id, 2.9)
            self.assertFalse(p.http.get("/api/profile/prompt").get_json()["show"])
            _later_days_ago(p.guest_id, 3.01)
            self.assertEqual(p.http.get("/api/profile/prompt").get_json()["show"], ask < 3, ask)
        self.assertEqual(get_guest(p.guest_id)["profile_setup_done"], 1)          # three asks: done
        self.assertFalse(popup_auto(p.http.get("/lobby").get_data(as_text=True)))
        # Still there by hand ("Change name" on the profile).
        self.assertIn('id="open-name-modal"', p.http.get("/profile").get_data(as_text=True))

    def test_ideas_are_neutral_and_never_a_real_name(self):
        from services.names import RESERVED_BOT_NAMES, _name_key
        bots = {_name_key(n) for n in RESERVED_BOT_NAMES}
        for lang in ("en", "fr", "ar-TN"):
            for seed in range(40):
                for n in nicknames.suggest(lang, 3, rng=random.Random(seed)):
                    words = n.split()
                    self.assertTrue(all(w in nicknames.TERMS[lang] or w in nicknames.PLACES[lang] or w.isdigit()
                                        for w in words), n)       # only places, card / café words, numbers
                    self.assertNotIn(_name_key(n), bots, n)
        self.assertEqual(len(Player().http.get("/api/profile/suggestions?n=3").get_json()["names"]), 3)

    def test_the_save_flow_asks_while_still_a_number(self):
        p = Player()
        finish_a_game(p.guest_id)
        p.post("/api/profile/later")                                # said Later after the game
        with p.http.session_transaction() as sess:
            sess["reward_new"] = True                               # the page right after a save
        html = p.http.get("/settings").get_data(as_text=True)
        self.assertTrue(popup_auto(html, "save"))                   # whatever the 3-day wait
        self.assertIn("Your progress is saved", sheet_html(html))
        p.post("/api/profile/name", name="Djerba Kahwa")
        with p.http.session_transaction() as sess:
            sess["reward_new"] = True
        self.assertFalse(popup_auto(p.http.get("/settings").get_data(as_text=True), "save"))   # a name: never

    def test_save_also_ends_it(self):
        p = Player()
        finish_a_game(p.guest_id)
        self.assertEqual(p.post("/api/profile/name", name="Djerba Dinari", avatar_key="nour").status_code, 200)
        self.assertFalse(p.http.get("/api/profile/prompt").get_json()["show"])
        self.assertFalse(popup_auto(p.http.get("/lobby").get_data(as_text=True)))

    def test_never_over_a_game_in_play(self):
        p = Player()
        finish_a_game(p.guest_id)
        p.http.post("/start", data={"target_score": 11, "_csrf_token": p.csrf})
        html = p.http.get("/").get_data(as_text=True)
        self.assertIn("session-game", html)                      # the board is showing
        self.assertFalse(popup_auto(html))

    def test_shown_on_the_match_over_screen(self):
        p = Player()
        finish_a_game(p.guest_id)
        ctx = {"game_active": True, "match_over": True}
        with app.test_request_context("/"):
            from flask import session
            session["guest_id"] = p.guest_id
            web._apply_guest_profile(ctx)
        self.assertTrue(ctx["needs_profile_setup"])

    def test_team_page_asks_after_its_match(self):
        p = Player()
        html = p.http.get("/team").get_data(as_text=True)
        self.assertIn('id="name-modal"', html)
        self.assertIn("chk-match-over", html)
