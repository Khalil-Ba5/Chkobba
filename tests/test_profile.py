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
