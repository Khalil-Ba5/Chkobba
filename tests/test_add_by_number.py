"""Part 2 of social-basics: add a friend by player number. Exact numbers only,
no listing, rate limited per player and per IP; "Add" only for a number this
session found; the saved-account rule for friends still applies."""
from __future__ import annotations

import os
import unittest
from unittest import mock

from tests.test_web import Player, WebTestCase, app  # noqa: F401  (sets up the test DB)
from models.social import get_friend_relation
from services import player_numbers as N, rate_limit


def save(p):
    assert p.post("/api/account/recovery", action="create").status_code == 200
    return p


def number(p):
    return N.fmt(N.for_guest(p.guest_id))


def lookup(p, n):
    return p.post("/api/friends/lookup", number=n)


class LookupTests(WebTestCase):
    def test_found_shows_avatar_name_level_not_the_id(self):
        a, b = Player(), Player()
        b.post("/api/profile/name", name="Sonia Ben Ali")
        r = lookup(a, number(b))
        self.assertEqual(r.status_code, 200)
        p = r.get_json()["player"]
        self.assertEqual(p["display_name"], "Sonia Ben Ali")
        self.assertEqual(p["level"], 1)
        self.assertEqual(p["number"], number(b))
        self.assertEqual(p["friend_status"], "none")
        self.assertIn("avatar_color", p)
        self.assertNotIn("guest_id", p)
        self.assertNotIn(b.guest_id, r.get_data(as_text=True))

    def test_any_spacing_works(self):
        a, b = Player(), Player()
        for n in (number(b), number(b).replace(" ", ""), number(b).replace(" ", "-")):
            self.assertEqual(lookup(a, n).status_code, 200, n)

    def test_errors_and_no_partial_match(self):
        a, b = Player(), Player()
        full = number(b).replace(" ", "")
        for bad in ("", "abc", full[:7], full + "1", "%", "4821*907"):
            r = lookup(a, bad)
            self.assertEqual((r.status_code, r.get_json()["error"]), (400, "number_invalid"), bad)
        free = next(n for n in range(10_000_000, 10_100_000) if not N.lookup(n))
        r = lookup(a, str(free))
        self.assertEqual((r.status_code, r.get_json()["error"]), (404, "number_not_found"))
        r = lookup(a, number(a))
        self.assertEqual((r.status_code, r.get_json()["error"]), (400, "number_is_you"))

    def test_csrf(self):
        a, b = Player(), Player()
        r = a.http.post("/api/friends/lookup", json={"number": number(b)})
        self.assertEqual(r.status_code, 403)

    def test_deleted_player_is_not_found(self):
        from services import moderation
        a, b = Player(), Player()
        n = number(b)
        moderation.delete_account(b.guest_id, reason="asked by the player", admin="owner", ip="127.0.0.1")
        self.assertEqual(lookup(a, n).status_code, 404)


class RateLimitTests(WebTestCase):
    def setUp(self):
        super().setUp()
        p = mock.patch.dict(os.environ, {"CHKOBBA_RATE_LIMITS": "1"})
        p.start()
        self.addCleanup(p.stop)
        rate_limit.reset()
        self.addCleanup(rate_limit.reset)

    def test_per_player(self):
        a, b = Player(), Player()
        count = rate_limit.LIMITS["number_lookup"][0]
        for i in range(count):
            self.assertIn(lookup(a, str(20_000_000 + i)).status_code, (200, 404))
        r = lookup(a, number(b))
        self.assertEqual((r.status_code, r.get_json()["error"]), (429, "rate_limited"))
        self.assertGreater(r.get_json()["retry_after"], 0)
        self.assertEqual(lookup(b, number(a)).status_code, 200)        # another player: still fine

    def test_invalid_numbers_count_too(self):
        a = Player()
        for _ in range(rate_limit.LIMITS["number_lookup"][0]):
            lookup(a, "1234")
        self.assertEqual(lookup(a, "12345678").status_code, 429)

    def test_per_ip_new_guests_do_not_help(self):
        target = Player()
        per_ip = rate_limit.LIMITS["number_lookup_ip"][0]
        per_player = rate_limit.LIMITS["number_lookup"][0]
        done = 0
        while done < per_ip:
            p = Player()                                               # same IP (the test client)
            for _ in range(min(per_player, per_ip - done)):
                self.assertNotEqual(lookup(p, str(30_000_000 + done)).status_code, 429)
                done += 1
        r = lookup(Player(), number(target))
        self.assertEqual((r.status_code, r.get_json()["error"]), (429, "rate_limited"))


class AddByNumberTests(WebTestCase):
    def test_add_needs_a_lookup_first(self):
        a, b = save(Player()), Player()
        r = a.post("/api/friends/add", number=number(b))
        self.assertEqual((r.status_code, r.get_json()["error"]), (400, "number_lookup_first"))
        self.assertEqual(get_friend_relation(a.guest_id, b.guest_id)["status"], "none")

    def test_guest_must_save_first(self):
        a, b = Player(), Player()
        lookup(a, number(b))
        r = a.post("/api/friends/add", number=number(b))
        self.assertEqual((r.status_code, r.get_json()["error"]), (403, "account_required"))

    def test_saved_player_sends_the_request(self):
        a, b = save(Player()), Player()
        self.assertEqual(lookup(a, number(b)).status_code, 200)
        r = a.post("/api/friends/add", number=number(b).replace(" ", ""))
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(r.get_json()["friend_status"], "pending_sent")
        self.assertEqual(get_friend_relation(b.guest_id, a.guest_id)["status"], "pending_received")
        self.assertEqual(lookup(a, number(b)).get_json()["player"]["friend_status"], "pending_sent")

    def test_friends_window_has_the_field_and_my_number(self):
        a = Player()
        html = a.http.get("/friends").get_data(as_text=True)
        self.assertIn('id="fh-add-form"', html)
        self.assertIn('inputmode="numeric"', html)
        self.assertIn(f'<b dir="ltr">{number(a)}</b>', html)


if __name__ == "__main__":
    unittest.main()
