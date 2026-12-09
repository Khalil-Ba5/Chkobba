"""Save prompts, follow-up: the reward for saving (+100 XP and the "Founder"
frame, once per account, also after a merge), the results-screen card, the
loss reminder, the "not saved" dot, the button order and the numbers."""
from __future__ import annotations

from tests.test_web import Player, WebTestCase, app, web  # noqa: F401  (sets up the test DB)
from tests.oauth_helpers import fake_google, sign_in
from models.db import get_connection
from services import accounts, stats


def game(gid, n, result="L", feats=None):
    stats.record_game(gid, match_key=f"{gid}-s{n}", mode="solo", category="bot", opponents=["Brahim"],
                      my_score=11 if result == "W" else 4, opp_score=4 if result == "W" else 11,
                      result=result, feats=feats)


def founder_rows(gid) -> int:
    conn = get_connection()
    try:
        return int(conn.execute("SELECT COUNT(*) FROM player_goals WHERE guest_id = ? AND goal = 'founder'",
                                (gid,)).fetchone()[0])
    finally:
        conn.close()


class RewardTests(WebTestCase):
    def test_first_save_with_a_code_gives_100_xp_and_the_frame_once(self):
        p = Player()
        game(p.guest_id, 1)
        before = stats.summary(p.guest_id)
        self.assertFalse(before["founder"])
        d = p.post("/api/account/recovery", action="create").get_json()
        self.assertTrue(d["ok"])
        self.assertTrue(d["reward"])
        after = stats.summary(p.guest_id)
        self.assertEqual(after["xp"], before["xp"] + stats.REWARD_XP)
        self.assertTrue(after["founder"])
        self.assertIn("founder", after["badges"])
        # A new code, then a second method: no second reward.
        d = p.post("/api/account/recovery", action="renew", confirm=True).get_json()
        self.assertFalse(d["reward"])
        self.assertEqual(accounts.link(p.guest_id, "google", "g-reward-1", None), "linked")
        self.assertEqual(stats.summary(p.guest_id)["xp"], after["xp"])
        self.assertEqual(founder_rows(p.guest_id), 1)

    def test_first_save_with_google_and_the_message_on_the_next_page(self):
        p = Player()
        with fake_google() as fg:
            r = sign_in(p, fg)
        self.assertEqual(r.headers["Location"], "/profile?account=linked#account")
        self.assertTrue(stats.summary(p.guest_id)["founder"])
        html = p.http.get("/profile").get_data(as_text=True)
        self.assertIn('id="acct-reward-new"', html)                  # the toast, once
        self.assertIn("has-frame-founder", html)                     # top bar and profile
        self.assertNotIn('id="acct-reward-new"', p.http.get("/profile").get_data(as_text=True))

    def test_not_again_after_a_merge(self):
        a, b = Player(), Player()
        accounts.link(a.guest_id, "google", "g-merge-a", None)
        accounts.link(b.guest_id, "facebook", "fb-merge-b", None)
        game(a.guest_id, 1, "W")
        game(b.guest_id, 2, "W")
        accounts.merge(b.guest_id, a.guest_id)                       # both had the reward: one stays
        self.assertEqual(founder_rows(a.guest_id), 1)
        self.assertEqual(founder_rows(b.guest_id), 0)
        st = stats.summary(a.guest_id)
        self.assertEqual(st["xp"], 2 * 10 + 2 * 20 + stats.GOAL_XP + stats.REWARD_XP)   # 2 wins, first win, reward once

    def test_a_guest_merged_into_a_saved_account_brings_no_reward(self):
        saved, guest = Player(), Player()
        accounts.link(saved.guest_id, "google", "g-merge-c", None)
        game(guest.guest_id, 1)
        xp = stats.summary(saved.guest_id)["xp"]
        accounts.merge(guest.guest_id, saved.guest_id)
        self.assertEqual(stats.summary(saved.guest_id)["xp"], xp + 10)  # the guest's game only
        self.assertEqual(founder_rows(saved.guest_id), 1)

    def test_levels_for_counts_the_reward(self):
        p = Player()
        accounts.link(p.guest_id, "google", "g-level", None)          # 100 XP, no game yet
        self.assertEqual(stats.levels_for([p.guest_id])[p.guest_id], stats.level(0, 0, 0, True)["level"])
        self.assertEqual(stats.level(0, 0, 0, True)["level"], 3)       # 100 XP is Level 3

    def test_migration_gives_it_to_accounts_saved_before(self):
        from models.migrations import _m0021_founder
        p = Player()
        accounts.link(p.guest_id, "google", "g-old", None)
        conn = get_connection()
        try:
            conn.execute("DELETE FROM player_goals WHERE guest_id = ? AND goal = 'founder'", (p.guest_id,))
            conn.commit()
            _m0021_founder(conn.cursor())
            _m0021_founder(conn.cursor())                              # twice: still one
            conn.commit()
        finally:
            conn.close()
        self.assertEqual(founder_rows(p.guest_id), 1)
        guest = Player()
        self.assertEqual(founder_rows(guest.guest_id), 0)              # not saved: nothing

    def test_shown_in_the_save_prompts(self):
        p = Player()
        html = p.http.get("/profile").get_data(as_text=True)
        self.assertIn("Save your progress and get +100 XP and the Founder frame.", html)
