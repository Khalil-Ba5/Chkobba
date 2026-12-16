"""The phone tab bar and the Goals page (branch mobile-home)."""
from __future__ import annotations

import re
from pathlib import Path

from tests.test_web import Player, WebTestCase, app  # noqa: F401  (sets up the test DB)

ROOT = Path(__file__).resolve().parent.parent
TABS = (("play", "/"), ("leaderboard", "/leaderboard"), ("goals", "/goals"), ("profile", "/profile"))


class TabBarTests(WebTestCase):
    def client(self):
        c = app.test_client()
        c.post("/api/profile/name", json={"name": "Tabs"})
        c.post("/api/first_visit/dismiss", json={})
        return c

    def bar(self, html):
        m = re.search(r'<nav class="tabbar".*?</nav>', html, re.S)
        return m.group(0) if m else None

    def test_four_real_destinations_with_the_active_one(self):
        c = self.client()
        for key, path in TABS:
            bar = self.bar(c.get(path).get_data(as_text=True))
            self.assertIsNotNone(bar, path)
            self.assertEqual(re.findall(r'<a href="([^"]+)" class="tab"', bar), [p for _, p in TABS])
            self.assertIn(f'data-tab="{key}" aria-current="page"', bar)
            self.assertEqual(bar.count("aria-current"), 1)

    def test_hidden_on_the_first_visit_screen(self):
        c = app.test_client()
        html = c.get("/").get_data(as_text=True)
        self.assertIn('id="first-visit"', html)
        self.assertRegex(html, r'<nav class="tabbar" id="tabbar" aria-label="[^"]+" hidden>')

    def test_not_during_games(self):
        p = Player()
        room = p.post("/api/rooms/public").get_json()["room_id"]
        self.assertIsNone(self.bar(p.http.get(f"/play/{room}").get_data(as_text=True)))
        p.http.post("/start", data={"target_score": 11, "_csrf_token": p.csrf})
        html = p.http.get("/").get_data(as_text=True)
        self.assertIn("session-game", html)
        self.assertIsNone(self.bar(html))

    def test_phone_only_and_above_the_home_indicator(self):
        css = (ROOT / "ui" / "static" / "css" / "game-ui.css").read_text(encoding="utf-8")
        self.assertIn(".tabbar { display: none; }", css)
        rule = re.search(r"\.tabbar \{\s*display: grid;[^}]*\}", css).group(0)
        self.assertIn("env(safe-area-inset-bottom", rule)

    def test_goals_page_shows_the_real_goals(self):
        for lang, title in (("en", "Goals"), ("fr", "Objectifs"), ("ar-TN", "الأهداف")):
            html = app.test_client().get("/goals", headers={"Accept-Language": lang}).get_data(as_text=True)
            self.assertIn(f'<h1 class="simple-title">{title}</h1>', html)
            self.assertEqual(len(re.findall(r'data-goal="(?:win|chkobba|haya)"', html)), 3)
            self.assertNotIn("goal-done", html)      # a new player has reached none


class TabBarRetentionTests(WebTestCase):
    def test_goals_dot_only_while_the_daily_reward_can_be_claimed(self):
        p = Player()
        p.post("/api/first_visit/dismiss")
        for path in ("/", "/profile", "/leaderboard"):
            bar = re.search(r'<nav class="tabbar".*?</nav>', p.http.get(path).get_data(as_text=True), re.S).group(0)
            self.assertRegex(bar, r'(?s)data-tab="goals"[^>]*>.*?<i class="tab-dot">', path)
        p.post("/api/daily/claim")
        bar = re.search(r'<nav class="tabbar".*?</nav>', p.http.get("/").get_data(as_text=True), re.S).group(0)
        self.assertIn('<i class="tab-dot" hidden>', bar)

    def test_leaderboard_tab_and_tables_stay_on_play(self):
        p = Player()
        bar = re.search(r'<nav class="tabbar".*?</nav>', p.http.get("/lobby").get_data(as_text=True), re.S).group(0)
        self.assertIn('data-tab="play" aria-current="page"', bar)
        self.assertIn('href="/leaderboard" class="tab" data-tab="leaderboard"', bar)
        self.assertNotIn('data-tab="tables"', bar)

    def test_save_prompts_list_the_leaderboard(self):
        from pathlib import Path as _P
        html = (_P(__file__).resolve().parent.parent / "ui/templates/partials/account_benefits.html").read_text(encoding="utf-8")
        self.assertIn("account.benefits.leaderboard", html)
        self.assertNotIn("TODO", html)
