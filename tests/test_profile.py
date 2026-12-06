"""Guest names, pictures, gender and nickname suggestions (Part 2), and the
first-visit flow (Part 3)."""
from __future__ import annotations

import random
import re
import unittest

from tests.test_web import Player, WebTestCase, app, web  # noqa: F401  (sets up the test DB)
from models.guests import ensure_guest, get_guest, sync_guest_identity
from services import nicknames
from services.avatars import (DEFAULT_PLAYER_AVATAR_KEY, avatar_gender, list_player_avatar_keys)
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
        self.assertEqual(DEFAULT_PLAYER_AVATAR_KEY, "diamond")
        self.assertEqual(keys[0], DEFAULT_PLAYER_AVATAR_KEY)
        self.assertEqual(len(keys) % 4, 0)                        # full rows of 4
        self.assertIn("male", keys)
        self.assertIn("female", keys)
        for k in ("diamond", "jasmine", "tea", "door"):
            self.assertIn(k, keys)
            self.assertEqual(avatar_gender(k), "neutral")
        self.assertEqual(avatar_gender("male"), "male")
        self.assertEqual(avatar_gender("female"), "female")
        self.assertEqual(avatar_gender(None), "neutral")


class NewGuestTests(WebTestCase):
    def test_new_guest_defaults(self):
        p = Player()
        row = get_guest(p.guest_id)
        self.assertRegex(row["display_name"], GUEST_NAME)
        self.assertEqual(row["avatar_key"], "diamond")
        self.assertEqual(row["gender"], "neutral")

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
        for key, gender in (("female", "female"), ("tea", "neutral"), ("male", "male"), ("door", "neutral")):
            self.assertEqual(p.post("/api/profile/name", name="Rim", avatar_key=key).status_code, 200)
            self.assertEqual(get_guest(p.guest_id)["gender"], gender, key)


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


def popup_auto(html: str) -> bool:
    return "var postGame = true;" in html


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

    def test_once_after_the_first_finished_game_then_later(self):
        p = Player()
        finish_a_game(p.guest_id)
        self.assertTrue(p.http.get("/api/profile/prompt").get_json()["show"])
        html = p.http.get("/lobby").get_data(as_text=True)
        self.assertTrue(popup_auto(html))
        self.assertIn(get_guest(p.guest_id)["display_name"], html)   # prefilled #number
        self.assertEqual(html.count('class="nick-chip"'), 4)
        self.assertIn('id="nick-dice"', html)
        self.assertNotIn("name-modal-id-row", html)              # no Player ID box
        self.assertNotIn("name-modal-avatar-preview", html)      # no duplicate picture
        self.assertEqual(p.http.post("/api/profile/later", json={}).status_code, 403)
        self.assertEqual(p.post("/api/profile/later").status_code, 200)
        row = get_guest(p.guest_id)
        self.assertRegex(row["display_name"], GUEST_NAME)        # Later keeps the #number…
        self.assertEqual(row["avatar_key"], "diamond")           # …and the neutral picture
        finish_a_game(p.guest_id)
        self.assertFalse(p.http.get("/api/profile/prompt").get_json()["show"])
        self.assertFalse(popup_auto(p.http.get("/profile").get_data(as_text=True)))
        # Still there by hand ("Change name" on the profile).
        self.assertIn('id="open-name-modal"', p.http.get("/profile").get_data(as_text=True))

    def test_save_also_ends_it(self):
        p = Player()
        finish_a_game(p.guest_id)
        self.assertEqual(p.post("/api/profile/name", name="Djerba Dinari", avatar_key="jasmine").status_code, 200)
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
