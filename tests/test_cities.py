"""The player's city (services/cities.py): the list, once-a-week changes,
the city ranking (top 10 players per city) and deletion with the account."""
from __future__ import annotations

from datetime import timedelta
from unittest import mock

from tests.test_leaderboard import game, saved_player
from tests.test_web import Player, WebTestCase, app  # noqa: F401  (sets up the test DB)
from models.db import get_connection
from services import cities, moderation, weeks


class CityListTests(WebTestCase):
    def test_24_governorates_and_the_diaspora(self):
        self.assertEqual(len(cities.CITIES), 25)
        self.assertEqual(len(set(cities.CITIES)), 25)
        self.assertEqual(cities.CITIES[-1], "diaspora")


class ChangeTests(WebTestCase):
    def post(self, p, city):
        return p.http.post("/api/profile/city", json={"_csrf_token": p.csrf, "city": city})

    def test_optional_first_choice_then_once_a_week(self):
        p = Player()
        self.assertIsNone(cities.get(p.guest_id)["city"])
        self.assertEqual(self.post(p, "sfax").status_code, 200)            # the first choice is free
        self.assertEqual(self.post(p, "sousse").status_code, 200)          # one change this week
        r = self.post(p, "tunis")
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.get_json()["error"], "city_wait")
        self.assertEqual(cities.get(p.guest_id)["city"], "sousse")
        self.assertFalse(cities.get(p.guest_id)["can_change"])
        self.assertEqual(self.post(p, "sousse").status_code, 200)          # no change: fine
        # Next week (Monday 00:00 Tunis) it can change again.
        with mock.patch.object(weeks, "now", return_value=weeks.week_bounds()[1] + timedelta(minutes=1)):
            self.assertTrue(cities.get(p.guest_id)["can_change"])
            self.assertEqual(self.post(p, "").status_code, 200)            # removing counts as a change
            self.assertEqual(self.post(p, "tunis").status_code, 409)
        self.assertIsNone(cities.get(p.guest_id)["city"])

    def test_bad_city_and_csrf(self):
        p = Player()
        self.assertEqual(self.post(p, "paris").status_code, 400)
        self.assertEqual(p.http.post("/api/profile/city", json={"city": "sfax"}).status_code, 403)

    def test_picker_on_profile_and_leaderboard(self):
        p = Player()
        self.post(p, "kef")
        for url in ("/settings", "/leaderboard"):
            html = p.http.get(url).get_data(as_text=True)
            self.assertIn("data-city-select", html, url)
            self.assertIn('<option value="kef" selected>', html, url)

    def test_deleted_with_the_account(self):
        p = Player()
        self.post(p, "gabes")
        moderation.delete_account(p.guest_id, reason="asked", admin="self", ip="")
        conn = get_connection()
        try:
            row = conn.execute("SELECT city, city_changed_at FROM guests WHERE guest_id = ?", (p.guest_id,)).fetchone()
        finally:
            conn.close()
        self.assertEqual((row[0], row[1]), (None, None))


class CityRankingTests(WebTestCase):
    def test_only_the_top_10_of_each_city_count(self):
        ranked = [{"guest_id": f"big{i}", "points": 10} for i in range(15)]
        ranked += [{"guest_id": f"small{i}", "points": 14} for i in range(8)]
        ranked.sort(key=lambda r: -r["points"])
        city_of = {**{f"big{i}": "tunis" for i in range(15)}, **{f"small{i}": "tozeur" for i in range(8)}}
        rows = cities.ranking(ranked, city_of)
        self.assertEqual([(r["city"], r["points"], r["players"], r["members"]) for r in rows],
                         [("tozeur", 112, 8, 8), ("tunis", 100, 10, 15)])
        self.assertEqual([r["rank"] for r in rows], [1, 2])

    def test_players_without_a_city_are_left_out(self):
        rows = cities.ranking([{"guest_id": "a", "points": 9}], {})
        self.assertEqual(rows, [])

    def test_cities_tab_with_the_players_city_highlighted(self):
        p = saved_player()
        p.http.post("/api/profile/city", json={"_csrf_token": p.csrf, "city": "monastir"})
        for _ in range(5):
            game(p.guest_id, Player().guest_id)
        html = p.http.get("/leaderboard").get_data(as_text=True)
        self.assertIn('data-lb-tab="cities"', html)
        self.assertRegex(html, r'class="lb-row lb-city-row is-me" aria-current="true">\s*<span class="lb-rank" dir="ltr">\d+</span>\s*'
                               r'<span class="lb-name"><bdi>Monastir</bdi>')
        self.assertIn("Level ", html)
